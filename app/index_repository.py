"""Build or incrementally publish a complete set of Python indexes."""

import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import io
from itertools import islice
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from tokenize import detect_encoding

from app import code_document, symbol_table
from app.impact_facts import CHANGES_FILE, FACTS_FILE, IMPACT_VERSION, change_records, file_facts, read_impact_file
from app.module_graph import ModuleGraph, import_bindings, module_identity, module_sources, parse_module


MANIFEST = "index_manifest.json"
CACHE_VERSION = 1
CLASS_EDGES = {"DEFINES", "INHERITS"}


def read_manifest(index):
    if index is None:
        return None
    try:
        manifest = json.loads((index / MANIFEST).read_text(encoding="utf-8"))
        if (
            manifest["version"] == CACHE_VERSION and manifest["python"] == sys.version
            and isinstance(manifest["files"], dict)
            and (manifest["root_package"] is None or isinstance(manifest["root_package"], str))
            and all(isinstance(record["sha256"], str) and isinstance(record["imports"], list)
                    for record in manifest["files"].values())
        ):
            return manifest
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def file_changes(old, current, git_renames):
    added = current.keys() - old.keys()
    deleted = old.keys() - current.keys()
    modified = {file for file in current.keys() & old.keys()
                if current[file]["sha256"] != old[file]["sha256"]}
    renamed = {}
    for before, after in git_renames:
        if before in deleted and after in added:
            renamed[before] = after
            deleted.remove(before)
            added.remove(after)
    old_hashes, new_hashes = defaultdict(list), defaultdict(list)
    for file in deleted:
        old_hashes[old[file]["sha256"]].append(file)
    for file in added:
        new_hashes[current[file]["sha256"]].append(file)
    for digest in old_hashes.keys() & new_hashes.keys():
        if len(old_hashes[digest]) == len(new_hashes[digest]) == 1:
            renamed[old_hashes[digest][0]] = new_hashes[digest][0]
    return added - set(renamed.values()), modified, deleted - renamed.keys(), renamed


def imports_for(tree, package):
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for _, binding in import_bindings(node, package):
            names.add(binding.module)
            if binding.member and binding.member != "*":
                names.add(f"{binding.module}.{binding.member}")
    return sorted(names)


def affected_files(old, current, root_package, changed):
    # Use the union of both module namespaces and import sets, including previously
    # unresolved imports. Walk both directions because new overrides can change
    # calls resolved in an ancestor. Duplicate names can also change resolution.
    owners = defaultdict(set)
    for file in old.keys() | current.keys():
        owners[module_identity(file, root_package)[0]].add(file)
    neighbors = defaultdict(set)
    for files in (old, current):
        for file, record in files.items():
            names = [module_identity(file, root_package)[0], *record["imports"]]
            for name in names:
                for target in owners.get(name, ()):
                    neighbors[file].add(target)
                    neighbors[target].add(file)
    affected = set(changed)
    pending = list(changed)
    while pending:
        for file in neighbors[pending.pop()] - affected:
            affected.add(file)
            pending.append(file)
    return affected & current.keys()


def parse_source(path, raw):
    try:
        encoding, _ = detect_encoding(io.BytesIO(raw).readline)
    except SyntaxError as error:
        error.filename = str(path)
        raise
    source = raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    return source, ast.parse(source, filename=str(path))


def load_baseline(previous, manifest):
    if manifest is None:
        return None
    try:
        artifacts = []
        for filename in ("symbols.json", "code_documents.json", "code_graph.json"):
            artifacts.append(json.loads((previous / filename).read_text(encoding="utf-8")))
        symbols, documents, graph = artifacts
        symbols_by_file, docs_by_file = defaultdict(list), defaultdict(list)
        for symbol, document in zip(symbols, documents, strict=True):
            if symbol["symbol_id"] != document["symbol_id"]:
                return None
            symbols_by_file[symbol["file"]].append(symbol)
            docs_by_file[document["file"]].append(document)
        if {node["file"] for node in graph["nodes"] if node["type"] == "module"} != manifest["files"].keys():
            return None
        return symbols_by_file, docs_by_file, graph
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_artifact(path, data):
    # Preserve the existing JSON bytes while coalescing small encoder writes.
    chunks = json.JSONEncoder(indent=2).iterencode(data)
    with path.open("w", encoding="utf-8") as output:
        while block := "".join(islice(chunks, 512)):
            output.write(block)
        output.write("\n")


def update_index(repository_path, index_dir, *, previous=None, full=False, embeddings=False,
                 revision=None, git_renames=(), git_paths=(), git_diff_available=False, allow_empty=False):
    started = time.monotonic()
    repository_path = Path(repository_path).resolve()
    index_dir = Path(index_dir).absolute()
    previous = Path(previous) if previous is not None else None
    if not repository_path.is_dir():
        raise ValueError(f"Source directory does not exist: {repository_path}")
    if index_dir.exists():
        raise FileExistsError(f"Choose a new index directory: {index_dir}")

    paths = module_sources(repository_path)
    root_package = repository_path.name if "__init__.py" in paths else None
    manifest = read_manifest(previous)
    old = manifest["files"] if manifest else {}
    baseline = None
    if not full and manifest and manifest["root_package"] == root_package:
        baseline = load_baseline(previous, manifest)
    stats = {
        "mode": "incremental" if baseline is not None else "full",
        "fallback_reason": (
            "baseline_unavailable" if previous is not None and not full and baseline is None else None
        ),
        "source_revision": revision,
        "graph_files_rebuilt": 0, "reused_documents": 0,
        "embeddings_enabled": embeddings, "embedding_hits": 0, "embedding_misses": 0,
    }
    files, parsed = {}, {}
    for file, path in paths.items():
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if baseline is not None and file in old and old[file]["sha256"] == digest:
            files[file] = old[file]
            continue
        source, tree = parsed[file] = parse_source(path, raw)
        _, package = module_identity(file, root_package)
        files[file] = {"sha256": digest, "imports": imports_for(tree, package)}
    added, modified, deleted, renamed = file_changes(old, files, git_renames)
    changed = added | modified | deleted | renamed.keys() | set(renamed.values())
    affected = affected_files(old, files, root_package, changed) if baseline is not None else set(files)
    previous_impact = read_impact_file(previous, FACTS_FILE)
    previous_files = previous_impact["files"] if previous_impact else {}
    affected |= paths.keys() - previous_files.keys()
    stats.update(added_files=len(added), modified_files=len(modified), deleted_files=len(deleted),
                 renamed_files=len(renamed), unchanged_files=len((files.keys() & old.keys()) - modified),
                 graph_files_rebuilt=len(affected))

    symbols_by_file, docs_by_file, prior_graph = baseline or (defaultdict(list), defaultdict(list), None)
    nodes_by_file, edges_by_file = {}, defaultdict(list)
    reusable = paths.keys() - affected
    if prior_graph is not None and reusable:
        nodes_by_file.update((node["file"], node) for node in prior_graph["nodes"]
                             if node["type"] == "module" and node["file"] in reusable)
        for edge in prior_graph["edges"]:
            if edge["file"] in reusable:
                edges_by_file[edge["type"] in CLASS_EDGES, edge["file"]].append(edge)
    modules, graph_symbols = [], []
    for file in paths:
        if file not in affected:
            continue
        path = paths[file]
        source, tree = parsed[file] if file in parsed else parse_source(path, path.read_bytes())
        modules.append(parse_module(path, file, root_package, source, tree))
        if file in parsed:
            symbols_by_file[file] = symbol_table.symbols_in_tree(tree, file)
        graph_symbols.extend(symbols_by_file[file])
    resolver = ModuleGraph(modules, graph_symbols)
    changed_graph = resolver.build()
    for edge in changed_graph["edges"]:
        edges_by_file[edge["type"] in CLASS_EDGES, edge["file"]].append(edge)
    nodes_by_file.update((module.file, module.graph_node()) for module in modules)
    symbols = [symbol for file in paths for symbol in symbols_by_file[file]]
    if not symbols and not (allow_empty or previous is not None):
        raise ValueError(f"No Python classes or functions found in {repository_path}")
    graph = {"schema_version": 2, "nodes": [*symbols, *(nodes_by_file[file] for file in paths)],
             "edges": [edge for phase in (True, False) for file in paths for edge in edges_by_file[phase, file]]}
    impact_files = {file: previous_files[file] for file in paths if file not in affected}
    for module in modules:
        file = module.file
        facts = previous_files[file]["symbols"] if file not in parsed and file in previous_files else file_facts(
            file, module.tree, symbols_by_file[file],
        )
        impact_files[file] = {"symbols": facts, "unresolved": resolver.unresolved.get(file, {"sites": [], "count": 0})}
    comparison = {
        "version": IMPACT_VERSION, "baseline_available": previous_impact is not None,
        "base_revision": previous_impact.get("revision") if previous_impact else None,
        "revision": revision, "source": "git_diff" if git_diff_available else "snapshot",
        "changes": [],
    }
    if previous_impact is not None and (changed or baseline is None):
        if prior_graph is None:
            prior_graph = json.loads((previous / "code_graph.json").read_text(encoding="utf-8"))
        comparison["changes"] = change_records(previous_files, impact_files, prior_graph, graph, renamed, git_paths)
        if comparison["changes"]:
            comparison["previous_graph"] = prior_graph
            comparison["previous_files"] = previous_files
    documents = []
    for file in paths:
        if file in parsed:
            lines_and_nodes = code_document.source_nodes(*parsed[file])
            docs_by_file[file] = code_document.build_documents(
                symbols_by_file[file], repository_path, strict=True, parse_file=lambda _: lines_and_nodes,
            )
        else:
            stats["reused_documents"] += len(docs_by_file[file])
        for document in docs_by_file[file]:
            document["id"] = len(documents)
            documents.append(document)
    del resolver, modules, parsed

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
    artifacts = {
        "symbols.json": symbols,
        "resolved_calls.json": calls,
        "resolved_imports.json": imports,
        "code_graph.json": graph,
        "code_documents.json": documents,
        MANIFEST: {"version": CACHE_VERSION, "python": sys.version, "root_package": root_package,
                   "revision": revision, "files": files},
        FACTS_FILE: {"version": IMPACT_VERSION, "revision": revision,
                     "files": {file: impact_files[file] for file in paths}},
        CHANGES_FILE: comparison,
    }
    index_dir.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=index_dir.parent) as temporary:
        staged = Path(temporary) / "index"
        staged.mkdir()
        for filename, data in artifacts.items():
            write_artifact(staged / filename, data)
        if embeddings and documents:
            from app.semantic_retriever import SemanticRetriever

            cache = SemanticRetriever(
                staged / "code_documents.json", previous_index=previous if baseline is not None else None,
                local_files_only=True,
            )
            stats.update(embedding_hits=cache.cache_hits, embedding_misses=cache.cache_misses)
        staged.rename(index_dir)
    stats["duration_seconds"] = round(time.monotonic() - started, 3)
    return len(documents), len(graph["edges"]), stats


def build_index(repository_path, index_dir):
    documents, edges, _ = update_index(repository_path, index_dir)
    return documents, edges


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("index_dir", type=Path, help="New directory for generated indexes.")
    parser.add_argument("--previous-index", type=Path, help="Reuse an existing index as a baseline.")
    parser.add_argument("--full", action="store_true", help="Build from scratch even with a baseline.")
    parser.add_argument("--embeddings", action="store_true", help="Generate optional local MiniLM vectors.")
    args = parser.parse_args()
    try:
        documents, edges, stats = update_index(
            args.source_dir, args.index_dir, previous=args.previous_index,
            full=args.full, embeddings=args.embeddings,
        )
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f"CodebaseBrain indexing: {error}\n")
    if args.previous_index or args.embeddings:
        print(json.dumps(stats, sort_keys=True))
    print(f"Indexed {documents} code documents and {edges} graph edges in {args.index_dir}.")


if __name__ == "__main__":
    main()
