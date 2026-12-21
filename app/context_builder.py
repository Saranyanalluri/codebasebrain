"""
CodebaseBrain Context Builder

Builds repository-grounded context from:
    - Hybrid retrieval results
    - Code documents
    - Code graph relationships
    - Implementation paths
    - Structured AST control flow

The goal is to preserve enough structure for the answer generator
to explain how a piece of code actually works without inventing
relationships that are not present in the repository.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from textwrap import dedent
from typing import Any, Dict, List, Optional

from app.evidence import definition


class ContextBuilder:
    """
    Builds structured context for repository-grounded answers.

    Inputs:
        query:
            User's natural-language repository question.

        results:
            Retrieval results produced by HybridRetriever.

    Outputs:
        Structured dictionary containing:
            - retrieval results
            - source documents
            - graph relationships
            - implementation paths
            - execution flows
            - LLM-ready context
    """

    def __init__(
        self,
        graph_path: str = "data/indexes/code_graph.json",
        documents_path: str = "data/indexes/code_documents.json",
        *,
        code_documents_path: Optional[str] = None,
        source_root: Optional[str] = "data/repositories/flask/src/flask",
    ):
        self.graph_path = graph_path
        self.documents_path = code_documents_path or documents_path
        self.source_root = Path(source_root).resolve() if source_root is not None else None

        self.graph: Dict[str, Any] = self._load_json(graph_path)
        self.documents_index: Dict[str, Any] = self._load_json(
            self.documents_path
        )

        self.documents = self._normalise_documents(
            self.documents_index
        )

        self.graph_nodes = self._build_graph_nodes()
        self.graph_labels = {
            node["symbol_id"]: node.get("module_qualified_name", node.get("qualified_name"))
            for node in self.graph.get("nodes", [])
            if isinstance(node, dict) and "symbol_id" in node
        }
        self.outgoing_edges = self._build_outgoing_edges()
        self.incoming_edges = self._build_incoming_edges()

        self._source_cache: Dict[str, str] = {}

    # ================================================================
    # FILE / INDEX LOADING
    # ================================================================

    def _load_json(self, path: str) -> Dict[str, Any]:
        if not os.path.exists(path):
            return {}

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)

            if isinstance(data, dict):
                return data

            return {"items": data}

        except (OSError, json.JSONDecodeError):
            return {}

    def _normalise_documents(
        self,
        data: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        Convert different possible document-index formats into:

        [
            {
                "qualified_name": ...,
                "name": ...,
                "file": ...,
                "text": ...,
                ...
            }
        ]
        """

        if isinstance(data, list):
            raw_documents = data

        elif isinstance(data, dict):
            if isinstance(data.get("documents"), list):
                raw_documents = data["documents"]

            elif isinstance(data.get("items"), list):
                raw_documents = data["items"]

            else:
                raw_documents = []

                for key, value in data.items():
                    if isinstance(value, dict):
                        item = dict(value)

                        if "qualified_name" not in item:
                            item["qualified_name"] = key

                        raw_documents.append(item)

        else:
            raw_documents = []

        documents = []

        for document in raw_documents:
            if not isinstance(document, dict):
                continue

            documents.append(document)

        return documents

    # ================================================================
    # GRAPH CONSTRUCTION
    # ================================================================

    def _build_graph_nodes(self) -> set:
        nodes = set()

        raw_nodes = self.graph.get("nodes", [])

        if isinstance(raw_nodes, dict):
            nodes.update(raw_nodes.keys())

        elif isinstance(raw_nodes, list):
            for node in raw_nodes:
                if isinstance(node, str):
                    nodes.add(node)

                elif isinstance(node, dict):
                    name = (
                        node.get("id")
                        or node.get("name")
                        or node.get("qualified_name")
                    )

                    if name:
                        nodes.add(name)

        for edge in self._get_edges():
            source = edge.get("source")
            target = edge.get("target")

            if source:
                nodes.add(source)

            if target:
                nodes.add(target)

        return nodes

    def _get_edges(self) -> List[Dict[str, Any]]:
        """
        Return graph edges regardless of whether the graph index
        stores them under 'edges' or another common structure.
        """

        edges = self.graph.get("edges", [])

        if isinstance(edges, list):
            return [
                edge
                for edge in edges
                if isinstance(edge, dict)
            ]

        return []

    def _build_outgoing_edges(
        self,
    ) -> Dict[str, List[Dict[str, Any]]]:

        outgoing: Dict[str, List[Dict[str, Any]]] = {}

        for edge in self._get_edges():
            source = edge.get("source")

            if not source:
                continue

            outgoing.setdefault(source, []).append(edge)

        for source in outgoing:
            outgoing[source].sort(
                key=lambda edge: (
                    edge.get("line")
                    if edge.get("line") is not None
                    else float("inf")
                )
            )

        return outgoing

    def _build_incoming_edges(
        self,
    ) -> Dict[str, List[Dict[str, Any]]]:

        incoming: Dict[str, List[Dict[str, Any]]] = {}

        for edge in self._get_edges():
            target = edge.get("target")

            if not target:
                continue

            incoming.setdefault(target, []).append(edge)

        for target in incoming:
            incoming[target].sort(
                key=lambda edge: (
                    edge.get("line")
                    if edge.get("line") is not None
                    else float("inf")
                )
            )

        return incoming

    # ================================================================
    # DOCUMENT LOOKUP
    # ================================================================

    def _document_name(
        self,
        document: Dict[str, Any],
    ) -> str:

        return (
            document.get("qualified_name")
            or document.get("name")
            or document.get("symbol")
            or "unknown"
        )

    def _document_text(
        self,
        document: Dict[str, Any],
    ) -> str:

        return (
            document.get("text")
            or document.get("code")
            or document.get("content")
            or ""
        )

    def _build_document_map(
        self,
    ) -> Dict[str, Dict[str, Any]]:

        mapping = {}

        for document in self.documents:
            name = self._document_name(document)

            if name:
                mapping[name] = document

        return mapping

    # ================================================================
    # RETRIEVED DOCUMENT RESOLUTION
    # ================================================================

    def _resolve_result_name(
        self,
        result: Dict[str, Any],
    ) -> Optional[str]:

        if not isinstance(result, dict):
            return None

        return (
            result.get("qualified_name")
            or result.get("name")
            or result.get("symbol")
            or result.get("id")
        )

    # ================================================================
    # GRAPH RELATIONSHIP HELPERS
    # ================================================================

    def _get_outgoing_relationships(
        self,
        qualified_name: str,
    ) -> List[Dict[str, Any]]:

        return list(
            self.outgoing_edges.get(
                qualified_name,
                [],
            )
        )

    def _get_incoming_relationships(
        self,
        qualified_name: str,
    ) -> List[Dict[str, Any]]:

        return list(
            self.incoming_edges.get(
                qualified_name,
                [],
            )
        )

    def _describe_edge(self, edge):
        relationship = dict(edge)
        for field in ("source", "target"):
            identity = edge.get(field)
            if identity in self.graph_labels:
                relationship[field] = self.graph_labels[identity]
                relationship[f"{field}_id"] = identity
        return relationship

    def _relationship_summary(self, symbol_id):
        return [
            {**self._describe_edge(edge), "direction": direction}
            for direction, edges in (
                ("outgoing", self._get_outgoing_relationships(symbol_id)),
                ("incoming", self._get_incoming_relationships(symbol_id)),
            )
            for edge in edges
        ]

    # ================================================================
    # SOURCE CODE
    # ================================================================

    def _find_document(
        self,
        qualified_name: str,
    ) -> Optional[Dict[str, Any]]:

        for document in self.documents:
            if self._document_name(document) == qualified_name:
                return document

        return None

    def _read_source_file(
        self,
        file_path: str,
    ) -> str:

        if not file_path or self.source_root is None:
            return ""

        if file_path in self._source_cache:
            return self._source_cache[file_path]

        try:
            candidate = (self.source_root / file_path.replace("\\", "/")).resolve()
            if not candidate.is_relative_to(self.source_root):
                return ""
            source = candidate.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            return ""

        self._source_cache[file_path] = source
        return source

    def _get_document_source(
        self,
        document: Dict[str, Any],
    ) -> str:

        text = self._document_text(document)

        if text:
            return text

        file_path = document.get("file")

        if file_path:
            return self._read_source_file(file_path)

        return ""

    # ================================================================
    # AST HELPERS
    # ================================================================

    def _parse_document(
        self,
        document: Dict[str, Any],
    ) -> Optional[ast.AST]:

        source = self._get_document_source(document)

        if not source:
            return None

        try:
            return ast.parse(source)

        except SyntaxError:
            return None

    def _ast_call_name(
        self,
        node: ast.Call,
    ) -> str:
        """
        Convert an AST Call node into a readable name.

        Examples:

            self.dispatch_request(ctx)
                -> self.dispatch_request

            request_started.send(...)
                -> request_started.send

            warnings.warn(...)
                -> warnings.warn
        """

        function = node.func

        if isinstance(function, ast.Name):
            return function.id

        if isinstance(function, ast.Attribute):
            parts = []

            current = function

            while isinstance(current, ast.Attribute):
                parts.append(current.attr)
                current = current.value

            if isinstance(current, ast.Name):
                parts.append(current.id)

            return ".".join(reversed(parts))

        try:
            return ast.unparse(function)

        except Exception:
            return "<call>"

    def _direct_calls_in_statement(
        self,
        statement: ast.stmt,
    ) -> List[Dict[str, Any]]:
        """
        Extract calls from a simple statement.

        IMPORTANT:

        This method is only used for simple statements.
        Nested control-flow structures are handled by
        _extract_control_flow recursively.

        This prevents nested if/try calls from being flattened.
        """

        expression = None

        if isinstance(statement, ast.Assign):
            expression = statement.value

        elif isinstance(statement, ast.AnnAssign):
            expression = statement.value

        elif isinstance(statement, ast.AugAssign):
            expression = statement.value

        elif isinstance(statement, ast.Expr):
            expression = statement.value

        elif isinstance(statement, ast.Return):
            expression = statement.value

        elif isinstance(statement, ast.Raise):
            expression = statement.exc

        elif isinstance(statement, ast.Assert):
            expression = statement.test

        if expression is None:
            return []

        calls = []

        for item in ast.walk(expression):

            if not isinstance(item, ast.Call):
                continue

            calls.append(
                {
                    "name": self._ast_call_name(item),
                    "line": getattr(
                        item,
                        "lineno",
                        None,
                    ),
                }
            )

        return calls

    # ================================================================
    # STRUCTURED AST CONTROL FLOW
    # ================================================================

    def _extract_control_flow(
        self,
        node: ast.AST,
    ) -> List[Dict[str, Any]]:
        """
        Recursively extract structured control flow.

        Preserves:

            normal calls
            if / else
            nested if
            try / except / else / finally
            with
            for
            while
            match
            return

        Example:

            try:
                rv = self.preprocess_request(ctx)

                if rv is None:
                    rv = self.dispatch_request(ctx)

            except Exception:
                rv = self.handle_user_exception(ctx)

            return self.finalize_request(ctx, rv)

        becomes structurally:

            TRY
              preprocess_request
              IF rv is None
                dispatch_request
              EXCEPT Exception
                handle_user_exception
            RETURN
              finalize_request

        instead of flattening everything into one list.
        """

        def walk_statements(
            statements: List[ast.stmt],
        ) -> List[Dict[str, Any]]:

            flow = []

            for statement in statements:

                # ----------------------------------------------------
                # IF
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    ast.If,
                ):
                    try:
                        condition = ast.unparse(
                            statement.test
                        )
                    except Exception:
                        condition = "<condition>"

                    flow.append(
                        {
                            "type": "if",
                            "condition": condition,
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                            "body": walk_statements(
                                statement.body
                            ),
                            "orelse": walk_statements(
                                statement.orelse
                            ),
                        }
                    )

                    continue

                # ----------------------------------------------------
                # TRY
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    ast.Try,
                ):

                    try_block = {
                        "type": "try",
                        "line": getattr(
                            statement,
                            "lineno",
                            None,
                        ),
                        "body": walk_statements(
                            statement.body
                        ),
                        "handlers": [],
                        "orelse": walk_statements(
                            statement.orelse
                        ),
                        "finalbody": walk_statements(
                            statement.finalbody
                        ),
                    }

                    for handler in statement.handlers:

                        exception_name = None

                        if handler.type is not None:
                            try:
                                exception_name = ast.unparse(
                                    handler.type
                                )
                            except Exception:
                                exception_name = "<exception>"

                        try_block[
                            "handlers"
                        ].append(
                            {
                                "type": "except",
                                "exception": exception_name,
                                "line": getattr(
                                    handler,
                                    "lineno",
                                    None,
                                ),
                                "body": walk_statements(
                                    handler.body
                                ),
                            }
                        )

                    flow.append(try_block)

                    continue

                # ----------------------------------------------------
                # WITH
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    (
                        ast.With,
                        ast.AsyncWith,
                    ),
                ):

                    flow.append(
                        {
                            "type": "with",
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                            "body": walk_statements(
                                statement.body
                            ),
                        }
                    )

                    continue

                # ----------------------------------------------------
                # FOR
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    (
                        ast.For,
                        ast.AsyncFor,
                    ),
                ):

                    try:
                        target = ast.unparse(
                            statement.target
                        )
                    except Exception:
                        target = "<target>"

                    flow.append(
                        {
                            "type": "for",
                            "target": target,
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                            "body": walk_statements(
                                statement.body
                            ),
                            "orelse": walk_statements(
                                statement.orelse
                            ),
                        }
                    )

                    continue

                # ----------------------------------------------------
                # WHILE
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    ast.While,
                ):

                    try:
                        condition = ast.unparse(
                            statement.test
                        )
                    except Exception:
                        condition = "<condition>"

                    flow.append(
                        {
                            "type": "while",
                            "condition": condition,
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                            "body": walk_statements(
                                statement.body
                            ),
                            "orelse": walk_statements(
                                statement.orelse
                            ),
                        }
                    )

                    continue

                # ----------------------------------------------------
                # MATCH
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    ast.Match,
                ):

                    cases = []

                    try:
                        subject = ast.unparse(
                            statement.subject
                        )
                    except Exception:
                        subject = "<subject>"

                    for case in statement.cases:

                        try:
                            pattern = ast.unparse(
                                case.pattern
                            )
                        except Exception:
                            pattern = "<pattern>"

                        guard = None

                        if case.guard is not None:
                            try:
                                guard = ast.unparse(
                                    case.guard
                                )
                            except Exception:
                                guard = "<guard>"

                        cases.append(
                            {
                                "pattern": pattern,
                                "guard": guard,
                                "body": walk_statements(
                                    case.body
                                ),
                            }
                        )

                    flow.append(
                        {
                            "type": "match",
                            "subject": subject,
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                            "cases": cases,
                        }
                    )

                    continue

                # ----------------------------------------------------
                # SIMPLE STATEMENT
                # ----------------------------------------------------

                calls = self._direct_calls_in_statement(
                    statement
                )

                if calls:
                    flow.append(
                        {
                            "type": "calls",
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                            "calls": calls,
                        }
                    )

                # ----------------------------------------------------
                # RETURN
                # ----------------------------------------------------

                if isinstance(
                    statement,
                    ast.Return,
                ):

                    flow.append(
                        {
                            "type": "return",
                            "value": ast.unparse(statement.value) if statement.value else None,
                            "line": getattr(
                                statement,
                                "lineno",
                                None,
                            ),
                        }
                    )

                elif isinstance(statement, ast.Raise):
                    flow.append({
                        "type": "raise",
                        "value": ast.unparse(statement.exc) if statement.exc else None,
                        "line": statement.lineno,
                    })
                elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    flow.append({
                        "type": "assignment",
                        "value": ast.unparse(statement),
                        "line": statement.lineno,
                    })

            return flow

        if isinstance(node, ast.FunctionDef):
            return walk_statements(node.body)

        if isinstance(node, ast.AsyncFunctionDef):
            return walk_statements(node.body)

        if isinstance(node, ast.Module):
            return walk_statements(node.body)

        body = getattr(node, "body", [])

        if isinstance(body, list):
            return walk_statements(body)

        return []

    # ================================================================
    # FIND FUNCTION AST NODE
    # ================================================================

    def _extract_document_control_flow(
        self,
        document: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if document.get("type") == "class":
            return []

        qualified_name = self._document_name(document)
        owner, _, name = qualified_name.rpartition(".")
        function_types = (ast.FunctionDef, ast.AsyncFunctionDef)
        snippet = self._document_text(document)
        line = document.get("line")

        if snippet:
            try:
                tree = ast.parse(dedent(snippet))
            except SyntaxError:
                pass
            else:
                function = next(
                    (node for node in tree.body
                     if isinstance(node, function_types) and node.name == name),
                    None,
                )
                if function is not None:
                    if isinstance(line, int):
                        ast.increment_lineno(function, line - function.lineno)
                    return self._extract_control_flow(function)

        file_path = document.get("file") or document.get("path") or document.get("filepath")
        if not file_path:
            return []

        try:
            tree = ast.parse(self._read_source_file(file_path))
        except SyntaxError:
            return []

        candidates = tree.body
        if owner:
            candidates = [
                member
                for node in tree.body
                if isinstance(node, ast.ClassDef) and node.name == owner
                for member in node.body
            ]

        for node in candidates:
            if isinstance(node, function_types) and node.name == name:
                if line is None or node.lineno == line:
                    return self._extract_control_flow(node)
        return []

    # ================================================================
    # IMPLEMENTATION PATH
    # ================================================================

    def _build_implementation_path(
        self,
        root: str,
        max_depth: int = 3,
    ) -> List[str]:

        path = [root]
        visited = {root}
        current = root

        for _ in range(max_depth):

            candidates = []

            for edge in self._get_outgoing_relationships(
                current
            ):

                edge_type = edge.get("type")

                if edge_type not in {
                    "CALLS",
                    "INHERITS_METHOD",
                }:
                    continue

                target = edge.get("target")

                if not target:
                    continue

                if target in visited:
                    continue

                candidates.append(
                    (
                        edge.get("line")
                        if edge.get("line") is not None
                        else float("inf"),
                        target,
                        edge_type,
                    )
                )

            if not candidates:
                break

            candidates.sort(
                key=lambda item: item[0]
            )

            _, target, _ = candidates[0]

            path.append(target)
            visited.add(target)
            current = target

        return path

    def _build_implementation_paths(self, documents):
        paths = []
        roots = dict.fromkeys(
            document.get("symbol_id", document["qualified_name"]) for document in documents
        )
        for root in roots:
            identities = self._build_implementation_path(root)
            path = [self.graph_labels.get(identity, identity) for identity in identities]
            item = {"root": path[0], "path": path}
            if root in self.graph_labels:
                item["symbol_ids"] = identities
            paths.append(item)
        return paths

    # ================================================================
    # RELEVANT DOCUMENTS
    # ================================================================

    def _build_relevant_documents(
        self,
        results: List[Dict[str, Any]],
        max_results: int,
    ) -> List[Dict[str, Any]]:

        document_map = self._build_document_map()
        documents_by_id = {
            document["id"]: document for document in self.documents if "id" in document
        }

        documents_by_symbol = {
            document["symbol_id"]: document for document in self.documents if "symbol_id" in document
        }
        by_name = {}
        for document in documents_by_symbol.values():
            for name in (document["qualified_name"], document["module_qualified_name"]):
                by_name[name] = document if name not in by_name else None

        documents = []

        for result in results[:max_results]:

            name = self._resolve_result_name(
                result
            )

            if not name:
                continue

            symbol_id = result.get("symbol_id")
            if symbol_id:
                document = documents_by_symbol.get(symbol_id)
            else:
                document = documents_by_id.get(result.get("document_id"))
                if document is None or self._document_name(document) != name:
                    document = by_name.get(name) if by_name else document_map.get(name)

            if document is None:
                document = dict(result)

            source = self._get_document_source(
                document
            )

            item = dict(document)

            item["qualified_name"] = (
                self._document_name(document)
            )

            item["text"] = source

            item["relationships"] = (
                self._relationship_summary(document.get("symbol_id", name))
            )
            if document.get("module_id"):
                item["module_dependencies"] = self._relationship_summary(document["module_id"])

            item["control_flow"] = (
                self._extract_document_control_flow(
                    document
                )
            )
            node = definition(source, item["qualified_name"].split(".")[-1]) if source else None
            item["definition_description"] = (ast.get_docstring(node) or "").split("\n", 1)[0] if node else ""

            documents.append(item)

        return documents

    # ================================================================
    # PUBLIC BUILD METHOD
    # ================================================================

    def build(
        self,
        query: str,
        results: List[Dict[str, Any]],
        max_results: Optional[int] = 5,
    ) -> Dict[str, Any]:
        """Build answer evidence in retrieval order from a bounded result set."""
        results = (results or [])[:max_results]
        documents = self._build_relevant_documents(results, len(results))
        execution_flows = [
            {
                "root": document["qualified_name"],
                "document_id": document.get("id"),
                "module_qualified_name": document.get("module_qualified_name"),
                "file": document.get("file"),
                "line": document.get("line"),
                "control_flow": document["control_flow"],
                "definition_description": document["definition_description"],
                "formatted_control_flow": self._format_control_flow(document["control_flow"]),
                "calls": [
                    self._describe_edge(edge)
                    for edge in self._get_outgoing_relationships(
                        document.get("symbol_id", document["qualified_name"])
                    )
                    if edge.get("type") == "CALLS"
                ],
            }
            for document in documents
            if document["control_flow"]
        ]
        implementation_paths = self._build_implementation_paths(documents)
        path_results = []
        for item in implementation_paths:
            path = item.get("symbol_ids", item["path"])
            steps = []
            for source, target in zip(path, path[1:]):
                edge = next(
                    edge for edge in self._get_outgoing_relationships(source)
                    if edge.get("target") == target
                    and edge.get("type") in {"CALLS", "INHERITS_METHOD"}
                )
                steps.append({
                    "source": self.graph_labels.get(source, source),
                    "target": self.graph_labels.get(target, target),
                    "type": edge["type"],
                    "relationship": self._describe_edge(edge),
                })
            path_results.append({**item, "steps": steps})

        context = {
            "query": query,
            "results": results,
            "documents": documents,
            "implementation_paths": implementation_paths,
            "path_results": path_results,
            "execution_flows": execution_flows,
        }
        if documents:
            context["llm_context"] = self.build_llm_context(context)
        return context

    # ================================================================
    # LLM CONTEXT
    # ================================================================

    def _format_control_flow(
        self,
        flow: List[Dict[str, Any]],
        indent: int = 0,
    ) -> List[str]:

        lines = []

        prefix = " " * indent

        for item in flow:

            item_type = item.get("type")

            # --------------------------------------------------------
            # CALLS
            # --------------------------------------------------------

            if item_type == "calls":

                for call in item.get(
                    "calls",
                    [],
                ):

                    name = call.get(
                        "name",
                        "<call>",
                    )

                    line = call.get(
                        "line"
                    )

                    if line is not None:
                        lines.append(
                            f"{prefix}CALL {name} "
                            f"(line {line})"
                        )
                    else:
                        lines.append(
                            f"{prefix}CALL {name}"
                        )

                continue

            # --------------------------------------------------------
            # IF
            # --------------------------------------------------------

            if item_type == "if":

                condition = item.get(
                    "condition",
                    "<condition>",
                )

                lines.append(
                    f"{prefix}IF {condition}"
                )

                lines.extend(
                    self._format_control_flow(
                        item.get(
                            "body",
                            [],
                        ),
                        indent + 4,
                    )
                )

                orelse = item.get(
                    "orelse",
                    [],
                )

                if orelse:
                    lines.append(
                        f"{prefix}ELSE"
                    )

                    lines.extend(
                        self._format_control_flow(
                            orelse,
                            indent + 4,
                        )
                    )

                continue

            # --------------------------------------------------------
            # TRY
            # --------------------------------------------------------

            if item_type == "try":

                lines.append(
                    f"{prefix}TRY"
                )

                lines.extend(
                    self._format_control_flow(
                        item.get(
                            "body",
                            [],
                        ),
                        indent + 4,
                    )
                )

                for handler in item.get(
                    "handlers",
                    [],
                ):

                    exception = handler.get(
                        "exception"
                    )

                    if exception:
                        lines.append(
                            f"{prefix}EXCEPT {exception}"
                        )
                    else:
                        lines.append(
                            f"{prefix}EXCEPT"
                        )

                    lines.extend(
                        self._format_control_flow(
                            handler.get(
                                "body",
                                [],
                            ),
                            indent + 4,
                        )
                    )

                if item.get("orelse"):
                    lines.append(
                        f"{prefix}TRY ELSE"
                    )

                    lines.extend(
                        self._format_control_flow(
                            item.get(
                                "orelse",
                                [],
                            ),
                            indent + 4,
                        )
                    )

                if item.get("finalbody"):
                    lines.append(
                        f"{prefix}FINALLY"
                    )

                    lines.extend(
                        self._format_control_flow(
                            item.get(
                                "finalbody",
                                [],
                            ),
                            indent + 4,
                        )
                    )

                continue

            # --------------------------------------------------------
            # WITH
            # --------------------------------------------------------

            if item_type == "with":

                lines.append(
                    f"{prefix}WITH"
                )

                lines.extend(
                    self._format_control_flow(
                        item.get(
                            "body",
                            [],
                        ),
                        indent + 4,
                    )
                )

                continue

            # --------------------------------------------------------
            # FOR
            # --------------------------------------------------------

            if item_type == "for":

                target = item.get(
                    "target",
                    "<target>",
                )

                lines.append(
                    f"{prefix}FOR {target}"
                )

                lines.extend(
                    self._format_control_flow(
                        item.get(
                            "body",
                            [],
                        ),
                        indent + 4,
                    )
                )

                continue

            # --------------------------------------------------------
            # WHILE
            # --------------------------------------------------------

            if item_type == "while":

                condition = item.get(
                    "condition",
                    "<condition>",
                )

                lines.append(
                    f"{prefix}WHILE {condition}"
                )

                lines.extend(
                    self._format_control_flow(
                        item.get(
                            "body",
                            [],
                        ),
                        indent + 4,
                    )
                )

                continue

            # --------------------------------------------------------
            # MATCH
            # --------------------------------------------------------

            if item_type == "match":

                subject = item.get(
                    "subject",
                    "<subject>",
                )

                lines.append(
                    f"{prefix}MATCH {subject}"
                )

                for case in item.get(
                    "cases",
                    [],
                ):

                    pattern = case.get(
                        "pattern",
                        "<pattern>",
                    )

                    lines.append(
                        f"{prefix}CASE {pattern}"
                    )

                    lines.extend(
                        self._format_control_flow(
                            case.get(
                                "body",
                                [],
                            ),
                            indent + 4,
                        )
                    )

                continue

            # --------------------------------------------------------
            # RETURN
            # --------------------------------------------------------

            if item_type in {"return", "raise"}:
                value = item.get("value")
                instruction = f"{prefix}{item_type.upper()}"
                lines.append(f"{instruction} {value}" if value else instruction)
            elif item_type == "assignment":
                lines.append(f"{prefix}{item['value']}")

        return lines

    def build_llm_context(
        self,
        context: Dict[str, Any],
        max_source_chars: int = 12000,
    ) -> str:
        """
        Convert structured context into readable evidence for
        an optional LLM provider.
        """

        parts = []

        query = context.get(
            "query",
            "",
        )

        if query:
            parts.append(
                f"USER QUERY:\n{query}"
            )

        # ------------------------------------------------------------
        # RETRIEVAL RESULTS
        # ------------------------------------------------------------

        results = context.get(
            "results",
            [],
        )

        if results:

            lines = [
                "RETRIEVED COMPONENTS:"
            ]

            for index, result in enumerate(
                results,
                start=1,
            ):

                name = (
                    result.get(
                        "qualified_name"
                    )
                    or result.get(
                        "name"
                    )
                    or result.get(
                        "symbol"
                    )
                    or "unknown"
                )

                score = result.get("final_score", result.get("score"))

                if score is not None:
                    lines.append(
                        f"{index}. {name} "
                        f"(score={score:.4f})"
                    )
                else:
                    lines.append(
                        f"{index}. {name}"
                    )

            parts.append(
                "\n".join(lines)
            )

        # ------------------------------------------------------------
        # EXECUTION FLOWS
        # ------------------------------------------------------------

        execution_flows = context.get(
            "execution_flows",
            [],
        )

        if execution_flows:

            flow_parts = [
                "STRUCTURED EXECUTION FLOWS:"
            ]

            for flow in execution_flows:

                root = flow.get(
                    "root"
                )

                if not root:
                    continue

                flow_parts.append(
                    f"\nROOT: {root}"
                )

                control_flow = flow.get(
                    "control_flow",
                    [],
                )

                if control_flow:

                    formatted = (
                        self._format_control_flow(
                            control_flow
                        )
                    )

                    if formatted:
                        flow_parts.extend(
                            formatted
                        )

                calls = flow.get(
                    "calls",
                    [],
                )

                if calls:

                    flow_parts.append(
                        "STATIC GRAPH CALL RELATIONSHIPS:"
                    )

                    for call in calls:

                        target = call.get(
                            "target"
                        )

                        line = call.get(
                            "line"
                        )

                        resolution = call.get("resolution")
                        basis = f" [{resolution.replace('_', ' ')}]" if resolution else ""
                        if line is not None:
                            flow_parts.append(
                                f"  CALLS {target} "
                                f"(line {line}){basis}"
                            )
                        else:
                            flow_parts.append(
                                f"  CALLS {target}{basis}"
                            )

            parts.append(
                "\n".join(flow_parts)
            )

        # ------------------------------------------------------------
        # IMPLEMENTATION PATHS
        # ------------------------------------------------------------

        paths = context.get(
            "implementation_paths",
            [],
        )

        if paths:

            path_lines = [
                "IMPLEMENTATION PATHS:"
            ]

            for item in paths:

                root = item.get(
                    "root"
                )

                path = item.get(
                    "path",
                    [],
                )

                if not root:
                    continue

                path_lines.append(
                    f"{root}: "
                    + " -> ".join(path)
                )

            parts.append(
                "\n".join(path_lines)
            )

        # ------------------------------------------------------------
        # SOURCE DOCUMENTS
        # ------------------------------------------------------------

        documents = context.get(
            "documents",
            [],
        )

        if documents:

            source_parts = [
                "SOURCE CODE:"
            ]

            used_chars = 0

            for document in documents:

                name = self._document_name(
                    document
                )

                source = self._document_text(
                    document
                )

                if not source:
                    continue

                remaining = (
                    max_source_chars
                    - used_chars
                )

                if remaining <= 0:
                    break

                source = source[
                    :remaining
                ]

                source_parts.append(
                    f"\n--- {name} ({document.get('file', '?')}:{document.get('line', '?')}) ---\n"
                    f"{source}"
                )

                used_chars += len(
                    source
                )

            parts.append(
                "\n".join(source_parts)
            )

        return "\n\n".join(parts)

    # ================================================================
    # DEBUGGING
    # ================================================================

    def print_context(
        self,
        context: Dict[str, Any],
    ) -> None:

        print()
        print("=" * 70)
        print("CODEBASEBRAIN CONTEXT")
        print("=" * 70)

        print(
            "\nQuery:",
            context.get(
                "query",
                "",
            ),
        )

        print(
            "\nRetrieved Results:"
        )

        for result in context.get(
            "results",
            [],
        ):

            name = self._resolve_result_name(
                result
            )

            print(
                "  -",
                name,
            )

        print(
            "\nExecution Flows:"
        )

        for flow in context.get(
            "execution_flows",
            [],
        ):

            root = flow.get(
                "root"
            )

            print(
                f"\n  ROOT: {root}"
            )

            control_flow = flow.get(
                "control_flow",
                [],
            )

            if control_flow:

                formatted = (
                    self._format_control_flow(
                        control_flow,
                        indent=4,
                    )
                )

                for line in formatted:
                    print(line)

            calls = flow.get(
                "calls",
                [],
            )

            for call in calls:

                print(
                    "    graph CALLS:",
                    call.get(
                        "target"
                    ),
                    "line=",
                    call.get(
                        "line"
                    ),
                )

        print(
            "\nImplementation Paths:"
        )

        for item in context.get(
            "implementation_paths",
            [],
        ):

            print(
                "  -",
                " -> ".join(
                    item.get(
                        "path",
                        [],
                    )
                ),
            )

        print()
        print("=" * 70)

    # ================================================================
    # STANDALONE TEST
    # ================================================================


if __name__ == "__main__":

    print(
        "Testing ContextBuilder..."
    )

    builder = ContextBuilder()

    print(
        f"Loaded {len(builder.documents)} documents."
    )

    print(
        f"Loaded {len(builder.graph_nodes)} graph nodes."
    )

    print(
        f"Loaded {len(builder._get_edges())} graph edges."
    )
