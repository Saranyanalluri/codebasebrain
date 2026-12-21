"""Run the frozen Phase 10 judgments on fixed lexical and MiniLM configurations."""

import argparse
import ast
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import sys
import time
from textwrap import dedent
from types import SimpleNamespace

from app.api.engine import EngineIndex
from app.evidence import query_index
from app.index_repository import update_index
from app.query_expander import expand_query
from tests.benchmark_evidence import citation_matches
from tests.benchmark_incremental import peak_rss_mib
from tests.phase10_cases import SOURCES, cases


CANDIDATES = 20
MODELS = {"lexical": ("bm25", "symbol_aware", "light_rerank"), "semantic": ("semantic", "hybrid_rrf")}


def percentile(values, percent):
    return sorted(values)[(percent * len(values) - 1)//100]


def searches(engine, use_semantic):
    retriever = engine.retriever

    def bm25(query):
        return retriever.bm25.search(expand_query(query), top_k=CANDIDATES)

    def hits(results):
        return [{"document_id": result.document_id} for result in results[:12]]

    def semantic(query):
        return retriever.semantic.search(query, top_k=CANDIDATES)

    def fusion(query):
        totals = defaultdict(float)
        for results in (bm25(query), semantic(query)):
            for index, result in enumerate(results, 1):
                totals[result.document_id] += 1 / (60 + index)
        return [{"document_id": identity} for identity in sorted(totals, key=totals.get, reverse=True)[:12]]

    return ({"semantic": lambda query: hits(semantic(query)), "hybrid_rrf": fusion} if use_semantic else {
        "bm25": lambda query: hits(bm25(query)),
        "symbol_aware": lambda query: retriever.search(query, top_k=12, candidate_k=CANDIDATES, rerank=False),
        "light_rerank": lambda query: retriever.search(query, top_k=12, candidate_k=CANDIDATES, rerank=True),
    })


def source_supports(claim):
    citation, = claim["citations"]
    excerpt = dedent(citation["excerpt"])
    statement = claim["text"]
    if claim["kind"] == "definition":
        name = citation["module_qualified_name"] or citation["qualified_name"]
        return statement == f"Definition of {name}." and excerpt.startswith(("def ", "async def ", "class "))
    if statement.startswith("IF "):
        statement = "if " + statement[3:] + ":\n    pass"
        excerpt += "\n    pass"
    elif statement.startswith(("RETURN ", "RAISE ")):
        keyword, _, value = statement.partition(" ")
        statement = f"{keyword.lower()} {value}"
    try:
        return ast.dump(ast.parse(statement)) == ast.dump(ast.parse(excerpt))
    except SyntaxError:
        return False


def judgment(case, result, ranked, documents):
    positive = "file" in case
    rank = None
    if positive:
        rank = next((i for i, hit in enumerate(ranked[:5], 1)
                     if (documents[hit["document_id"]]["file"], documents[hit["document_id"]]["qualified_name"])
                     == (case["file"], case["definition"])), None)
    citations = list(result["citations"])
    supported = 0
    for claim in result["claims"]:
        evidence = claim["citations"]
        citations.extend(evidence)
        if not positive or not evidence or not all(cite["file"] == case["file"] and
                cite["qualified_name"] == case["definition"] and citation_matches(documents, cite) for cite in evidence):
            continue
        relation = claim["relationship"]
        if case["callee"]:
            supported += bool(relation and relation["relation"] == "CALLS" and relation["target"] == case["callee"])
        else:
            supported += relation is None and claim["kind"] in {"source", "definition"} and source_supports(claim)
    return {"id": case["id"], "category": case["category"], "positive": positive, "rank": rank,
            "status": result["evidence_status"], "supported": supported, "claims": len(result["claims"]),
            "valid_citations": sum(citation_matches(documents, citation) for citation in citations),
            "citations": len(citations), "false_acceptance": not positive and bool(result["claims"])}


def metrics(rows, times):
    positives = [row for row in rows if row["positive"]]
    negatives = [row for row in rows if not row["positive"]]
    return {"questions": len(rows), "relevant_targets": len(positives),
            "recall_at_5_hits": sum(row["rank"] is not None for row in positives),
            "mrr_at_5": round(sum(1 / row["rank"] for row in positives if row["rank"]) / len(positives), 4),
            "answer_coverage": sum(bool(row["supported"]) for row in positives),
            "supported_claims": sum(row["supported"] for row in rows), "claims": sum(row["claims"] for row in rows),
            "valid_citations": sum(row["valid_citations"] for row in rows), "citations": sum(row["citations"] for row in rows),
            "unsupported_questions": len(negatives), "false_acceptances": sum(row["false_acceptance"] for row in negatives),
            "correct_abstentions": sum(row["status"] == "abstained" for row in negatives),
            "warm_p50_ms": round(median(times), 3), "warm_p95_ms": round(percentile(times, 95), 3)}


def worker(repository, directory, split, group, repeat):
    started = time.perf_counter()
    engine = EngineIndex(directory)
    use_semantic = group == "semantic"
    if use_semantic:
        from app.semantic_retriever import SemanticRetriever

        engine.retriever.semantic = SemanticRetriever(directory / "code_documents.json", local_files_only=True)
    loaded = (time.perf_counter() - started) * 1000
    prompts = list(cases(repository, split))
    output = {}
    for mode, search in searches(engine, use_semantic).items():
        def ask(query):
            # Time each strategy even for direct dependency questions, which the
            # application normally answers via its graph without retrieval.
            ranked = search(query)
            adapter = SimpleNamespace(search=lambda _clause, **options: ranked)
            return query_index(adapter, engine.verifier, query, top_k=5), ranked

        started = time.perf_counter()
        ask(prompts[0]["question"])
        first_ms = (time.perf_counter() - started) * 1000
        times, rows = [], []
        for round_index in range(repeat):
            for case in prompts:
                started = time.perf_counter()
                result, ranked = ask(case["question"])
                times.append((time.perf_counter() - started) * 1000)
                if round_index == 0:
                    rows.append(judgment(case, result, ranked, engine.documents))
        output[mode] = {"rows": rows, "latency_ms": times, "first_query_ms": round(first_ms, 3)}
    return {"documents": len(engine.documents), "load_ms": round(loaded, 3), "peak_rss_mib": round(peak_rss_mib(), 2),
            "embedding_cache_reused": (engine.retriever.semantic.cache_hits if use_semantic else None), "modes": output}


def prepare(repository, original, workspace):
    paths = SOURCES[repository][1].split()
    initializers = sorted({(directory / "__init__.py").as_posix() for name in paths for directory in Path(name).parents
                           if (original / directory / "__init__.py").is_file()})
    paths = list(dict.fromkeys(paths + initializers))
    sources = workspace / "sources"
    target = sources / original.name
    output = workspace / "index"
    digest = hashlib.sha256()
    for filename in paths:
        digest.update(filename.encode())
        digest.update((original / filename).read_bytes())
    marker = workspace / "source.sha256"
    if output.exists():
        if marker.read_text(encoding="ascii") != digest.hexdigest():
            raise ValueError(f"Benchmark sources changed for {repository}; use a fresh work directory")
        return output, digest.hexdigest()
    for filename in paths:
        dest = target / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original / filename, dest)
    update_index(target, output)
    marker.write_text(digest.hexdigest(), encoding="ascii")
    return output, digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in SOURCES:
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--workspace", type=Path, default=Path(".local/phase10-retrieval"))
    parser.add_argument("--split", choices=("development", "heldout"), required=True)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--semantic", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", nargs=3)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    if args.worker:
        repository, directory, group = args.worker
        print(json.dumps(worker(repository, Path(directory), args.split, group, args.repeat)))
        return
    report = {"split": args.split, "repeat": args.repeat, "candidate_k": CANDIDATES, "repositories": {}}
    measurements = defaultdict(list)
    for repository in SOURCES:
        source = getattr(args, repository)
        if source is None:
            parser.error(f"--{repository} source is required")
        index, fingerprint = prepare(repository, source.resolve(), args.workspace.resolve() / repository)
        result = {"revision_label": SOURCES[repository][0], "source_sha256": fingerprint, "groups": {}}
        for group in (MODELS if args.semantic else ("lexical",)):
            env = {**os.environ, "PYTHONHASHSEED": "0", "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "4",
                   "MKL_NUM_THREADS": "4", "TOKENIZERS_PARALLELISM": "false"}
            command = [sys.executable, "-m", "tests.benchmark_retrieval_performance", "--split", args.split,
                       "--repeat", str(args.repeat), "--worker", repository, str(index), group]
            output = json.loads(subprocess.check_output(command, text=True, env=env))
            for mode, observation in output["modes"].items():
                measurements[mode].append(observation)
                row = metrics(observation["rows"], observation["latency_ms"])
                observation["metrics"] = row
                print(repository, mode, row["mrr_at_5"], flush=True, file=sys.stderr)
            result["groups"][group] = output
        report["repositories"][repository] = result
    report["aggregate"] = {mode: metrics([row for observation in observations for row in observation["rows"]],
                                        [sample for observation in observations for sample in observation["latency_ms"]])
                           for mode, observations in measurements.items()}
    serialized = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized)


if __name__ == "__main__":
    main()
