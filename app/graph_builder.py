import ast
import json
from pathlib import Path


RESOLVED_IMPORTS_PATH = Path(
    "data/indexes/resolved_imports.json"
)


def load_resolved_imports():

    with RESOLVED_IMPORTS_PATH.open(
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


RESOLVED_CALLS_PATH = Path(
    "data/indexes/resolved_calls.json"
)


def load_resolved_calls():

    with RESOLVED_CALLS_PATH.open(
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


REPOSITORY_PATH = Path(
    "data/repositories/flask/src/flask"
)


SYMBOLS_PATH = Path(
    "data/indexes/symbols.json"
)


GRAPH_PATH = Path(
    "data/indexes/code_graph.json"
)


def load_symbols():

    with SYMBOLS_PATH.open(
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


def build_symbol_lookup(symbols):

    lookup = {}

    for symbol in symbols:

        lookup[
            symbol["qualified_name"]
        ] = symbol

    return lookup


def build_graph(symbols, repository_path=REPOSITORY_PATH):

    nodes = symbols.copy()

    edges = []

    lookup = build_symbol_lookup(
        symbols
    )

    python_files = sorted(repository_path.rglob("*.py"))

    for file_path in python_files:

        source_code = file_path.read_text(
            encoding="utf-8"
        )

        tree = ast.parse(
            source_code
        )

        relative_path = file_path.relative_to(
            repository_path
        )

        for node in tree.body:

            if not isinstance(
                node,
                ast.ClassDef
            ):
                continue

            class_name = node.name

            # ==================================================
            # DEFINES RELATIONSHIPS
            # ==================================================

            for child in node.body:

                if not isinstance(
                    child,
                    (
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                    ),
                ):
                    continue

                method_name = (
                    f"{class_name}.{child.name}"
                )

                if method_name in lookup:

                    edges.append(
                        {
                            "source": class_name,
                            "target": method_name,
                            "type": "DEFINES",
                            "file": str(
                                relative_path
                            ),
                            "line": child.lineno,
                        }
                    )

            # ==================================================
            # CLASS INHERITANCE RELATIONSHIPS
            # ==================================================

            for base in node.bases:

                base_name = ast.unparse(
                    base
                )

                # ----------------------------------------------
                # Class-level inheritance
                # ----------------------------------------------

                edges.append(
                    {
                        "source": class_name,
                        "target": base_name,
                        "type": "INHERITS",
                        "file": str(
                            relative_path
                        ),
                        "line": node.lineno,
                    }
                )

                # ----------------------------------------------
                # Method-level inheritance
                # ----------------------------------------------

                for child in node.body:

                    if not isinstance(
                        child,
                        (
                            ast.FunctionDef,
                            ast.AsyncFunctionDef,
                        ),
                    ):
                        continue

                    method_name = child.name

                    current_method = (
                        f"{class_name}.{method_name}"
                    )

                    inherited_method = (
                        f"{base_name}.{method_name}"
                    )

                    # Only create the relationship when
                    # both methods exist in our symbol table.
                    if (
                        current_method in lookup
                        and inherited_method in lookup
                    ):

                        edges.append(
                            {
                                "source":
                                    current_method,

                                "target":
                                    inherited_method,

                                "type":
                                    "INHERITS_METHOD",

                                "file":
                                    str(relative_path),

                                "line":
                                    child.lineno,
                            }
                        )

    return {
        "nodes": nodes,
        "edges": edges,
    }


def save_graph(graph):

    GRAPH_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with GRAPH_PATH.open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            graph,
            file,
            indent=2
        )


def main():

    print(
        "Loading symbol table..."
    )

    symbols = load_symbols()

    print(
        f"Loaded {len(symbols)} symbols."
    )

    print(
        "Building graph..."
    )

    graph = build_graph(
        symbols
    )

    # ==================================================
    # ADD RESOLVED CALL RELATIONSHIPS
    # ==================================================

    resolved_calls = (
        load_resolved_calls()
    )

    graph["edges"].extend(
        resolved_calls
    )

    # ==================================================
    # ADD RESOLVED IMPORT RELATIONSHIPS
    # ==================================================

    resolved_imports = (
        load_resolved_imports()
    )

    graph["edges"].extend(
        resolved_imports
    )

    print(
        f"Nodes: {len(graph['nodes'])}"
    )

    print(
        f"Edges: {len(graph['edges'])}"
    )

    # Count method inheritance edges
    method_inheritance_count = sum(
        1
        for edge in graph["edges"]
        if edge["type"] == "INHERITS_METHOD"
    )

    print(
        "Method inheritance edges: "
        f"{method_inheritance_count}"
    )

    save_graph(
        graph
    )

    print(
        f"Saved graph to: {GRAPH_PATH}"
    )


if __name__ == "__main__":

    main()
