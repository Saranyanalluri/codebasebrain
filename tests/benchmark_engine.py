"""Compare legacy and module-aware lexical retrieval on local source snapshots."""

import argparse
from importlib.metadata import version
from importlib.util import find_spec
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from app import call_resolver, code_document, graph_builder, import_analyzer, symbol_table
from app.context_builder import ContextBuilder
from app.hybrid_retriever import HybridRetriever
from app.index_repository import build_index
from app.llm_answer_generator import LLMAnswerGenerator


# Each answer must cite the expected symbol and source file and include both facts.
CASES = {
    "flask": [
        ("How does Flask dispatch an incoming HTTP request?", "app.py",
         "Flask.full_dispatch_request", ("preprocess_request", "finalize_request")),
        ("How does Flask register URL rules?", "sansio/app.py",
         "App.add_url_rule", ("url_rule_class", "self.url_map.add")),
        ("How does Flask send a static file?", "app.py",
         "Flask.send_static_file", ("has_static_folder", "send_from_directory")),
    ],
    "click": [
        ("How does click.core.Context.forward pass along options?", "core.py",
         "Context.forward", ("kwargs[param] = self.params[param]", "self.invoke")),
        ("How does Click create a context and parse the command's arguments?", "core.py",
         "Command.make_context", ("self.context_class", "self.parse_args")),
        ("How does click.core.Group.add_command register a subcommand?", "core.py",
         "Group.add_command", ("name or cmd.name", "self.commands[name] = cmd")),
    ],
    "jinja2": [
        ("How does jinja2.environment.Environment.from_string compile a template?", "environment.py",
         "Environment.from_string", ("self.compile(source)", "cls.from_code")),
        ("How does Jinja render a template?", "environment.py",
         "Template.render", ("self.new_context", "self.root_render_func")),
        ("How does Jinja load a named template from an environment?", "environment.py",
         "Environment.get_template", ("self.join_path", "self._load_template")),
    ],
}


def build_legacy_index(source, destination):
    """Reproduce the previous index construction with the retained analyzers."""
    symbols = symbol_table.discover_symbols(source)
    graph = graph_builder.build_graph(symbols, source)
    graph["edges"].extend(call_resolver.resolve_calls(
        call_resolver.analyze_repository(source),
        call_resolver.build_method_lookup(symbols),
        call_resolver.build_inheritance_lookup(graph),
    ))
    graph["edges"].extend(import_analyzer.analyze_repository(source))
    documents = code_document.build_documents(symbols, source, strict=True)
    destination.mkdir()
    for name, value in (("code_documents", documents), ("code_graph", graph)):
        (destination / f"{name}.json").write_text(json.dumps(value), encoding="utf-8")


def normalized(value):
    return value.replace("\\", "/").casefold()


def evaluate(directory, cases):
    retriever = HybridRetriever(index_dir=directory, use_semantic=False)
    builder = ContextBuilder(
        directory / "code_graph.json", directory / "code_documents.json", source_root=None,
    )
    generator = LLMAnswerGenerator()
    outcomes = []
    for question, file, symbol, facts in cases:
        results = retriever.search(question, top_k=5, candidate_k=20)
        rank = next(
            (rank for rank, result in enumerate(results, 1)
             if result["qualified_name"] == symbol and normalized(result["file"]) == file),
            None,
        )
        context = builder.build(question, results)
        answer = normalized(generator.generate(question, context))
        passed = all(normalized(value) in answer for value in (symbol, f"{file}:", *facts))
        outcomes.append((rank, passed))
    return outcomes


def metrics(outcomes):
    reciprocal_ranks = [1 / rank if rank else 0 for rank, _ in outcomes]
    return (
        sum(rank is not None for rank, _ in outcomes),
        mean(reciprocal_ranks),
        sum(passed for _, passed in outcomes),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flask", type=Path, default=Path("data/repositories/flask/src/flask"))
    parser.add_argument("--click", type=Path)
    parser.add_argument("--jinja2", type=Path)
    args = parser.parse_args()
    sources = vars(args)
    for name in ("click", "jinja2"):
        if sources[name] is None:
            spec = find_spec(name)
            if spec is None or not spec.submodule_search_locations:
                parser.error(f"Provide --{name} with a local source directory.")
            sources[name] = Path(next(iter(spec.submodule_search_locations)))
            print(f"{name} installed distribution {version(name)}")

    total_legacy = []
    total_current = []
    with TemporaryDirectory() as workspace:
        for project, cases in CASES.items():
            source = sources[project].resolve()
            if not source.is_dir():
                parser.error(f"Source directory does not exist: {source}")
            legacy = Path(workspace) / f"{project}-legacy"
            current = Path(workspace) / f"{project}-current"
            build_legacy_index(source, legacy)
            build_index(source, current)
            before = evaluate(legacy, cases)
            after = evaluate(current, cases)
            total_legacy.extend(before)
            total_current.extend(after)
            for (_, _, symbol, _), old, new in zip(cases, before, after):
                print(f"{project} {symbol}: legacy rank/pass {old}, module-aware rank/pass {new}")

    for label, outcomes in (("Legacy", total_legacy), ("Module-aware", total_current)):
        hits, mrr, answers = metrics(outcomes)
        print(f"{label}: Recall@5 {hits}/{len(outcomes)}, MRR@5 {mrr:.3f}, answers {answers}/{len(outcomes)}")


if __name__ == "__main__":
    main()
