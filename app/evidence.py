"""Deterministic answers restricted to source statements and indexed graph edges."""

import ast
from collections import defaultdict
from itertools import islice
import re
from textwrap import dedent
from functools import lru_cache


CODE_NAME = r"[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)*"
DIRECT_RELATION = re.compile(rf"(?:does|do)\s+`?({CODE_NAME})`?\s+"
                             rf"(call|import|inherit from|override)\s+`?({CODE_NAME})`?", re.I)
QUALIFIED = re.compile(rf"`([^`]+)`|\b({CODE_NAME}\.[A-Za-z_][\w]*)\b")
CLAUSES = re.compile(r"[?;]+\s*(?:and\s+)?|\s+and\s+(?=(?:how|what|does|do|is|are|can|why|where|which|explain)\b)", re.I)
DESCRIPTIVE = re.compile(r"(?:explain|describe|how (?:does|do|is|are)|what (?:does|do|is|are))\b", re.I)
SHORT_DESCRIPTION = re.compile(rf"(?:explain|describe|what is|what does)\s+({CODE_NAME})(?:\s+do)?", re.I)
STOP = set("a an the how what does do is are explain describe me tell please about and of from in into on to with by for as its it this that their they you can could would should work works perform use uses using handle handles incoming locally code repository implementation http".split())
WORD_FORMS = {"named": "name", "names": "name", "loading": "load", "loaded": "load", "loads": "load",
              "rules": "rule", "dispatches": "dispatch", "jinja": "jinja2", "returns": "return", "raises": "raise"}
RELATIONS = {"call": "CALLS", "import": "IMPORTS", "inherit from": "INHERITS", "override": "INHERITS_METHOD"}
CLAIM_LIMIT = 6


def words(text):
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    result = set()
    for word in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
        word = word.casefold()
        if word not in STOP:
            result.add(WORD_FORMS.get(word, word))
    return result


def label(document):
    return document.get("module_qualified_name") or document["qualified_name"]


def normalized_file(file):
    return file.replace("\\", "/")


def named_lookup(description):
    return re.search(r"\bby (?:its )?name\b", description, flags=re.I) is not None


def definition(text, name):
    try:
        tree = ast.parse(dedent(text))
    except (SyntaxError, ValueError, RecursionError):
        return None
    return next((node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and node.name == name), None)


def statement_facts(node, questions):
    def visit(body):
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            child_bodies = [getattr(stmt, field, []) for field in ("body", "orelse", "finalbody")]
            child_bodies += [handler.body for handler in getattr(stmt, "handlers", [])]
            if isinstance(stmt, ast.Return):
                yield stmt, "RETURN " + (ast.unparse(stmt.value) if stmt.value else "None"), "return", stmt.end_lineno
            elif isinstance(stmt, ast.Raise) and stmt.exc is not None:
                yield stmt, "RAISE " + ast.unparse(stmt.exc), "raise", stmt.end_lineno
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.Expr)) and isinstance(stmt.value, ast.Call):
                yield stmt, ast.unparse(stmt), "statement", stmt.end_lineno
            elif isinstance(stmt, ast.If):
                yield stmt, "IF " + ast.unparse(stmt.test), "statement", stmt.test.end_lineno
            for children in child_bodies:
                yield from visit(children)
    if isinstance(node, ast.ClassDef):
        return []
    requested = {item for item in ("return", "raise") if item in questions}
    facts = [fact for fact in visit(node.body) if not requested or fact[2] in requested]
    # Keep return statements visible when the implementation has many branches.
    if not requested and len(facts) > CLAIM_LIMIT:
        leading = facts[:CLAIM_LIMIT - 2]
        trailing = [fact for fact in facts[CLAIM_LIMIT - 2:] if fact[2] == "return"][-2:]
        return leading + (trailing or facts[CLAIM_LIMIT - 2:CLAIM_LIMIT])
    return facts[:CLAIM_LIMIT]


class EvidenceVerifier:
    def __init__(self, documents, nodes, edges, graph_version=2):
        self.documents = documents
        self.nodes = nodes
        self.graph_version = graph_version
        self.definition = lru_cache(maxsize=64)(definition)
        self.by_symbol = {}
        self.aliases = defaultdict(set)
        self.names = defaultdict(set)
        self.repository_words = set()
        for doc in documents.values():
            identity = doc.get("symbol_id") or doc["qualified_name"]
            self.by_symbol[identity] = doc["id"]
            module = doc.get("module")
            if module:
                self.repository_words.update(words(module.split(".", 1)[0]))
            for alias in (doc.get("name"), doc["qualified_name"], label(doc)):
                if alias:
                    self.names[alias.casefold()].add(doc["id"])
                    self.aliases[alias.casefold()].add(identity)
        for identity, node in nodes.items():
            for alias in (identity, label(node), node["qualified_name"]):
                self.aliases[alias.casefold()].add(identity)
        self.edges = defaultdict(list)
        for edge in edges:
            self.edges[edge["source"], edge["target"], edge["type"]].append(edge)

    def citation(self, document_id, start=None, end=None):
        document = self.documents[document_id]
        lines = document["text"].splitlines()
        first = document["line"]
        if start is None:
            available = "\n".join(lines[:40])
            excerpt = available[:4000].rstrip("\n")
            start, end = first, first + excerpt.count("\n")
            truncated = len(lines) > 40 or len(available) > 4000
        else:
            if not first <= start <= end < first + len(lines) or end - start >= 40:
                raise ValueError("citation_range")
            excerpt = "\n".join(lines[start - first:end - first + 1])
            if len(excerpt) > 4000:
                raise ValueError("citation_range")
            truncated = False
        return {"document_id": document_id, "symbol_id": document.get("symbol_id"),
                "qualified_name": document["qualified_name"], "module_qualified_name": document.get("module_qualified_name"),
                "type": document["type"], "file": normalized_file(document["file"]), "line": start,
                "end_line": end, "excerpt": excerpt, "truncated": truncated}

    def validate(self, citation):
        identity = citation["document_id"]
        if identity not in self.documents:
            return "document_not_found"
        canonical = self.citation(identity)
        if citation["file"] != canonical["file"]:
            return "file_mismatch"
        if any(citation[key] != canonical[key] for key in ("symbol_id", "qualified_name", "module_qualified_name", "type")):
            return "symbol_mismatch"
        if canonical["symbol_id"]:
            node = self.nodes.get(canonical["symbol_id"])
            if node is None or any(node.get(key) != canonical[key] for key in ("file", "line", "qualified_name", "type")):
                return "symbol_mismatch"
        if citation == canonical:
            return "valid"
        try:
            exact = self.citation(identity, citation["line"], citation["end_line"])
        except ValueError:
            return "citation_range"
        return "valid" if citation == exact else "excerpt_mismatch"

    def resolve(self, name, kinds):
        identities = [identity for identity in self.aliases.get(name.casefold(), ())
                      if identity in self.nodes and self.nodes[identity]["type"] in kinds]
        return identities[0] if len(identities) == 1 else None

    def dependency(self, query, relation):
        start, verb, end = relation.groups()
        if self.graph_version != 2:
            return [], "dependency_unverified"
        kind = RELATIONS[verb.casefold()]
        types = {"IMPORTS": {"module"}, "INHERITS": {"class"}, "INHERITS_METHOD": {"method"}}
        source = self.resolve(start, types.get(kind, {"method", "function"}))
        target = self.resolve(end, types.get(kind, {"method", "function", "class"}))
        if source is None or target is None:
            return [], "ambiguous_or_unknown_symbol"
        for edge in self.edges.get((source, target, kind), ()):
            line, file = edge.get("line"), edge.get("file")
            origin = self.nodes[source]
            if not isinstance(line, int) or line < origin["line"] or file != origin["file"]:
                continue
            citations = []
            if source in self.by_symbol:
                try:
                    citations.append(self.citation(self.by_symbol[source], line, line))
                except ValueError:
                    continue
            proof = {"relation": kind, "source": label(origin), "target": label(self.nodes[target]),
                     "source_id": source, "target_id": target, "file": file, "line": line,
                     "resolution": edge.get("resolution") or edge.get("member")}
            text = f"The static graph records {label(origin)} {kind.lower().replace('_', ' ')} {label(self.nodes[target])}."
            return [{"question": query, "kind": "dependency", "text": text, "citations": citations,
                     "relationship": proof}], None
        return [], "dependency_unverified"

    def resolve_description(self, query, results):
        explicit = [left or right for left, right in QUALIFIED.findall(query)]
        short = SHORT_DESCRIPTION.fullmatch(query)
        if not explicit and short:
            explicit = [short[1]]
        if not explicit and re.fullmatch(CODE_NAME, query):
            explicit = [query]
        choices = [self.names.get(name.casefold(), set()) for name in explicit]
        if choices and any(len(group) != 1 for group in choices):
            return None, set(), "ambiguous_or_unknown_symbol"
        terms = words(query)
        if choices:
            ids = set.union(*choices)
            if len(ids) != 1:
                return None, terms, "ambiguous_or_unknown_symbol"
            identity = ids.pop()
            doc = self.documents[identity]
            terms -= words(label(doc))
            return identity, terms, None
        if not DESCRIPTIVE.match(query) and not re.fullmatch(CODE_NAME, query):
            return None, terms, "unsupported_question"
        ranked = []
        for result in results:
            doc = self.documents[result["document_id"]]
            node = self.definition(doc["text"], doc["qualified_name"].split(".")[-1])
            if node is None:
                continue
            name = words(doc["qualified_name"])
            description = (ast.get_docstring(node) or "").split("\n", 1)[0]
            summary = words(description)
            relevant = terms - self.repository_words
            if not relevant or not relevant <= name | summary | {"return", "raise"}:
                continue
            if not relevant & (name | summary):
                continue
            # A first-line description can cover an intent expressed with words
            # absent from the implementation name, such as loading by name.
            rank = ("name" in relevant and named_lookup(description), len(relevant & summary), len(relevant & name))
            ranked.append((rank, doc["id"]))
        ranked.sort(reverse=True)
        if not ranked:
            return None, terms, "insufficient_source_evidence"
        if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
            return None, terms, "ambiguous_or_unknown_symbol"
        return ranked[0][1], set(), None

    def describe(self, query, results):
        identity, extra, reason = self.resolve_description(query, results)
        if reason:
            return [], reason
        doc = self.documents[identity]
        node = self.definition(doc["text"], doc["qualified_name"].split(".")[-1])
        if node is None:
            return [], "insufficient_source_evidence"
        terms = words(query)
        if extra - self.repository_words - {"return", "raise"}:
            return [], "unsupported_question"
        if not DESCRIPTIVE.match(query) and not re.fullmatch(rf"`?{CODE_NAME}`?", query):
            return [], "unsupported_question"
        claims = []
        try:
            facts = statement_facts(node, terms & {"return", "raise"})
        except (ValueError, RecursionError):
            return [], "insufficient_source_evidence"
        for stmt, value, _, end_line in facts:
            try:
                if len(value) > 300:
                    continue
                cite = self.citation(identity, doc["line"] + stmt.lineno - 1, doc["line"] + end_line - 1)
            except ValueError:
                continue
            claims.append({"question": query, "kind": "source", "text": value, "citations": [cite], "relationship": None})
        asks_for_definition = re.match(r"what (?:is|are)\b", query, re.I) or re.fullmatch(rf"`?{CODE_NAME}`?", query)
        if not claims and asks_for_definition:
            cite = self.citation(identity, doc["line"], doc["line"])
            if not cite["excerpt"].strip():
                return [], "insufficient_source_evidence"
            claims.append({"question": query, "kind": "definition", "text": f"Definition of {label(doc)}.",
                           "citations": [cite], "relationship": None})
        return (claims, None) if claims else ([], "insufficient_source_evidence")

    def answer(self, query, search):
        claims, unsupported = [], []
        results = {}
        parts = [part.strip(" .") for part in CLAUSES.split(query) if part.strip(" .")]
        for part in islice(parts, 0, 5):
            relation = DIRECT_RELATION.fullmatch(part)
            if relation:
                proven, reason = self.dependency(part, relation)
            else:
                hits = search(part)
                for hit in hits:
                    results.setdefault(hit["document_id"], hit)
                proven, reason = self.describe(part, hits)
            validated = [claim for claim in proven if all(self.validate(cite) == "valid" for cite in claim["citations"])]
            if len(validated) != len(proven):
                reason = "insufficient_source_evidence"
            if reason:
                unsupported.append({"question": part, "reason": reason})
            claims.extend(validated)
        if len(parts) > 5:
            unsupported.append({"question": "Remaining clauses", "reason": "clause_limit"})
        if not claims and not unsupported:
            unsupported.append({"question": query, "reason": "insufficient_source_evidence"})
        status = "partial" if claims and unsupported else "answered" if claims else "abstained"
        return status, claims, unsupported, list(results.values())


def query_index(retriever, verifier, question, top_k=5):
    def search(clause):
        return retriever.search(clause, top_k=12, candidate_k=20)

    status, claims, unsupported, results = verifier.answer(question, search)
    cited_ids = dict.fromkeys(cite["document_id"] for claim in claims for cite in claim["citations"])
    lines = []
    seen = set()
    for claim in claims:
        if claim["citations"]:
            doc_id = claim["citations"][0]["document_id"]
            if doc_id not in seen:
                source = verifier.citation(doc_id)
                lines.append(f"{label(verifier.documents[doc_id])} ({source['file']}:{source['line']})")
                seen.add(doc_id)
        lines.append(claim["text"])
    if unsupported:
        message = "The indexed evidence could not support all parts of the question." if claims else (
            "I could not verify an answer from the indexed source or static dependency graph."
        )
        lines.append(message)
    answer = "\n".join(lines)
    return {
        "question": question,
        "answer": answer[:16000],
        "answer_truncated": len(answer) > 16000,
        "primary_citation_document_id": next(iter(cited_ids), None),
        "results": results[:top_k],
        "citations": [verifier.citation(document_id) for document_id in cited_ids],
        "evidence_status": status, "claims": claims, "unsupported": unsupported,
    }
