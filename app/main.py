import argparse
import sys
from pathlib import Path

from app.hybrid_retriever import HybridRetriever
from app.context_builder import ContextBuilder
from app.llm_answer_generator import LLMAnswerGenerator
from app.llm.factory import PROVIDERS


def run_pipeline(query, provider=None, *, use_semantic=True, index_dir=Path("data/indexes")):
    query = query.strip()
    if not query:
        raise ValueError("Please enter a question.")
    generator = LLMAnswerGenerator(provider)
    index_dir = Path(index_dir)
    print("=" * 70)
    print("CODEBASEBRAIN")
    print("=" * 70)

    print("\n[1] Searching repository...")

    retriever = HybridRetriever(use_semantic=use_semantic, index_dir=index_dir)

    results = retriever.search(
        query,
        top_k=5,
        candidate_k=20,
    )

    print(
        f"Retrieved {len(results)} relevant code components."
    )

    print("\n[2] Building code context...")

    context_builder = ContextBuilder(
        graph_path=index_dir / "code_graph.json",
        documents_path=index_dir / "code_documents.json",
        source_root=(
            "data/repositories/flask/src/flask"
            if index_dir.resolve() == Path("data/indexes").resolve()
            else None
        ),
    )

    context = context_builder.build(
        query,
        results,
        max_results=5,
    )

    print(
        f"Context contains "
        f"{len(context.get('results', []))} results."
    )

    print("\n[3] Generating grounded answer...")

    answer = generator.generate(
        query,
        context,
    )

    print("\n" + "=" * 70)
    print("CODEBASEBRAIN ANSWER")
    print("=" * 70)

    print("\n" + answer)

    print("\n" + "=" * 70)


def main():
    parser = argparse.ArgumentParser(description="Ask a question about indexed Python code.")
    parser.add_argument("provider", nargs="?", choices=PROVIDERS)
    parser.add_argument("--query", help="Question to ask. Omit for an interactive prompt.")
    parser.add_argument("--lexical", action="store_true", help="Use BM25 and the code graph without MiniLM.")
    parser.add_argument("--index-dir", type=Path, default=Path("data/indexes"))
    args = parser.parse_args()
    try:
        query = args.query if args.query is not None else input("\nAsk a question about the repository: ")
        run_pipeline(
            query,
            args.provider,
            use_semantic=not args.lexical,
            index_dir=args.index_dir,
        )
    except (EOFError, ImportError, OSError, ValueError) as error:
        print(f"CodebaseBrain: {error or 'No question was provided.'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
