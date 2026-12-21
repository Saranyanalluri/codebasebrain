"""Adapter between API operations and the existing Python engine."""

import argparse
import json
import os
from pathlib import Path
import sys

from app.api.errors import ApiProblem
from app.api.schemas import Citation, GraphEdge, GraphNode, GraphResponse, Page, Symbol
from app.context_builder import ContextBuilder
from app.hybrid_retriever import HybridRetriever
from app.index_repository import update_index
from app.llm_answer_generator import LLMAnswerGenerator


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def index_snapshot(source, budget):
    report = budget.workspace / "index-report.json"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    env["PYTHONNOUSERSITE"] = "1"
    command = [
        sys.executable, "-P", "-m", "app.api.engine", str(source),
        str(budget.workspace / "index"), str(report),
    ]
    if budget.previous_index is not None:
        command.extend(("--previous", str(budget.previous_index)))
    if budget.full_rebuild:
        command.append("--full")
    if budget.settings.index_embeddings:
        command.append("--embeddings")
    status = budget.run(command, env=env)
    if not report.is_file():
        raise ApiProblem(422, "index_failed", "The Python indexer could not complete the snapshot.")
    result = json.loads(report.read_text(encoding="utf-8"))
    if status:
        if result.get("file"):
            budget.python.reject("failed", result["code"], result["file"])
        raise ApiProblem(422, result["code"], result["message"])
    return result["documents"], result["edges"], result["stats"]


class EngineIndex:
    def __init__(self, directory):
        self.retriever = HybridRetriever(use_semantic=False, index_dir=directory)
        self.builder = ContextBuilder(
            directory / "code_graph.json", directory / "code_documents.json", source_root=None,
        )
        self.documents = self.retriever.document_by_id
        graph = self.builder.graph
        self.graph_version = graph.get("schema_version", 1)
        self.nodes = {
            node.get("symbol_id", node["qualified_name"]): node for node in graph["nodes"]
        }
        self.edges = [
            edge for edge in graph["edges"]
            if edge["source"] in self.nodes and edge["target"] in self.nodes
        ]

    @staticmethod
    def symbol(document):
        return Symbol(
            document_id=document["id"],
            symbol_id=document.get("symbol_id"),
            qualified_name=document["qualified_name"],
            module_qualified_name=document.get("module_qualified_name"),
            type=document["type"],
            file=document["file"].replace("\\", "/"),
            line=document["line"],
        )

    def citation(self, document_id):
        document = self.documents.get(document_id)
        if document is None:
            raise ApiProblem(404, "symbol_not_found", "Symbol was not found in the active index.")
        lines = document["text"].splitlines()
        available = "\n".join(lines[:40])
        excerpt = available[:4000].rstrip("\n")
        start_line = document["line"]
        return Citation(
            **self.symbol(document).model_dump(),
            end_line=start_line + excerpt.count("\n"),
            excerpt=excerpt,
            truncated=len(lines) > 40 or len(available) > 4000,
        )

    def query(self, request):
        results = self.retriever.search(
            request.question, top_k=request.top_k, candidate_k=max(20, request.top_k),
        )
        context = self.builder.build(request.question, results, max_results=request.top_k)
        answer, primary = LLMAnswerGenerator().generate_local(request.question, context)
        cited_ids = [result["document_id"] for result in results]
        if primary is not None:
            cited_ids.remove(primary)
            cited_ids.insert(0, primary)
        return {
            "question": request.question,
            "answer": answer[:16000],
            "answer_truncated": len(answer) > 16000,
            "primary_citation_document_id": primary,
            "results": results,
            "citations": [self.citation(document_id) for document_id in cited_ids],
        }

    def symbols(self, query, offset, limit):
        term = query.casefold()
        matches = [
            document for document in self.documents.values()
            if term in (document.get("module_qualified_name") or document["qualified_name"]).casefold()
            or term in document["file"].casefold()
        ]
        return Page[Symbol](
            items=[self.symbol(document) for document in matches[offset:offset + limit]],
            total=len(matches), offset=offset, limit=limit,
        )

    def graph(self, job_id, symbol_id, offset, limit):
        if symbol_id is not None and symbol_id not in self.nodes:
            raise ApiProblem(404, "symbol_not_found", "Graph node was not found in the active index.")
        edges = self.edges if symbol_id is None else [
            edge for edge in self.edges if symbol_id in (edge["source"], edge["target"])
        ]
        page = edges[offset:offset + limit]
        node_ids = dict.fromkeys(identity for edge in page for identity in (edge["source"], edge["target"]))
        if symbol_id is not None:
            node_ids.setdefault(symbol_id)
        elif not edges:
            node_ids = dict.fromkeys(list(self.nodes)[offset:offset + limit])
        return GraphResponse(
            index_job_id=job_id,
            schema_version=self.graph_version,
            nodes=[
                GraphNode(**{**self.nodes[identity], "symbol_id": identity})
                for identity in node_ids
            ],
            edges=[GraphEdge(**edge) for edge in page],
            total_edges=len(edges), offset=offset, limit=limit,
        )


def worker_main(source: Path, index: Path, report: Path, previous=None, full=False, embeddings=False):
    try:
        metadata = report.with_name("git-metadata.json")
        git = json.loads(metadata.read_text(encoding="utf-8")) if metadata.is_file() else {}
        documents, edges, stats = update_index(
            source, index, previous=previous, full=full, embeddings=embeddings,
            revision=git.get("revision"), git_renames=git.get("renames", ()),
            git_paths=git.get("changed_paths", ()), git_diff_available=git.get("diff_available", False),
        )
        outcome = {"documents": documents, "edges": edges, "stats": stats}
    except SyntaxError as error:
        file = Path(error.filename or "")
        location = file.relative_to(source).as_posix() if file.is_relative_to(source) else "Python source"
        outcome = {
            "code": "invalid_python_source",
            "message": f"Python could not parse {location} at line {error.lineno or 1}.",
            "file": location if file.is_relative_to(source) else None,
        }
    except ImportError:
        outcome = {"code": "embeddings_unavailable", "message": "Install the optional local model dependencies."}
    except (OSError, ValueError, RecursionError):
        outcome = {
            "code": "index_failed",
            "message": "The snapshot could not be indexed. Check that it has supported Python definitions.",
        }
    report.write_text(json.dumps(outcome), encoding="utf-8")
    return int("code" in outcome)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for argument in ("source", "index", "report"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--embeddings", action="store_true")
    raise SystemExit(worker_main(**vars(parser.parse_args())))
