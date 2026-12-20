"""Build a complete set of JSON indexes from a Python source directory."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from app import code_document, symbol_table
from app.module_graph import ModuleGraph


def build_index(repository_path, index_dir):
    repository_path = Path(repository_path).resolve()
    index_dir = Path(index_dir).absolute()
    if not repository_path.is_dir():
        raise ValueError(f"Source directory does not exist: {repository_path}")
    if index_dir.exists():
        raise FileExistsError(f"Choose a new index directory: {index_dir}")

    symbols = symbol_table.discover_symbols(repository_path)
    if not symbols:
        raise ValueError(f"No Python classes or functions found in {repository_path}")

    graph = ModuleGraph(repository_path, symbols).build()
    nodes = {node["symbol_id"]: node for node in graph["nodes"]}
    name_counts = Counter(symbol["qualified_name"] for symbol in symbols)
    calls = []
    imports = []
    for edge in graph["edges"]:
        source = nodes[edge["source"]]
        target = nodes[edge["target"]]
        if edge["type"] == "CALLS":
            source_name = source["qualified_name"]
            target_name = target["qualified_name"]
            if name_counts[source_name] == name_counts[target_name] == 1:
                calls.append({
                    "source": source_name, "target": target_name,
                    "type": "CALLS", "line": edge["line"],
                })
        elif edge["type"] == "IMPORTS":
            imports.append({
                "source": source["file"], "target": target["file"],
                "type": "IMPORTS", "line": edge["line"],
            })
    documents = code_document.build_documents(symbols, repository_path, strict=True)

    artifacts = {
        "symbols.json": symbols,
        "resolved_calls.json": calls,
        "resolved_imports.json": imports,
        "code_graph.json": graph,
        "code_documents.json": documents,
    }
    index_dir.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=index_dir.parent) as temporary:
        staged = Path(temporary) / "index"
        staged.mkdir()
        for filename, data in artifacts.items():
            (staged / filename).write_text(
                json.dumps(data, indent=2) + "\n", encoding="utf-8"
            )
        staged.rename(index_dir)
    return len(documents), len(graph["edges"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("index_dir", type=Path, help="New directory for generated indexes.")
    args = parser.parse_args()
    try:
        documents, edges = build_index(args.source_dir, args.index_dir)
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f"CodebaseBrain indexing: {error}\n")
    print(f"Indexed {documents} code documents and {edges} graph edges in {args.index_dir}.")


if __name__ == "__main__":
    main()
