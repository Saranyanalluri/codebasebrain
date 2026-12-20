import ast
import json
from functools import cache
from pathlib import Path
from tokenize import open as open_python


REPOSITORY_PATH = Path(
    "data/repositories/flask/src/flask"
)

SYMBOLS_PATH = Path(
    "data/indexes/symbols.json"
)

OUTPUT_PATH = Path(
    "data/indexes/code_documents.json"
)


def load_symbols():

    with SYMBOLS_PATH.open(
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


def get_ast_nodes(file_path):

    with open_python(file_path) as source_file:
        source = source_file.read()
    tree = ast.parse(source, filename=str(file_path))

    return source_nodes(source, tree)


def source_nodes(source, tree):
    nodes = {}

    for node in ast.walk(tree):

        if isinstance(
            node,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
            )
        ):

            nodes[node.lineno] = node

    return source.splitlines(), nodes


def read_symbol_source(symbol, repository_path=REPOSITORY_PATH, parse_file=get_ast_nodes):

    file_path = (
        repository_path
        / symbol["file"]
    )

    lines, nodes = parse_file(
        file_path
    )

    start_line = symbol["line"]

    node = nodes.get(start_line)

    if node is None:

        # Fallback if the symbol cannot
        # be matched to an AST node.
        start = start_line - 1

        end = min(
            start + 80,
            len(lines)
        )

        return "\n".join(
            lines[start:end]
        )

    start = node.lineno - 1

    # Python AST provides the exact
    # ending line of the node.
    end = node.end_lineno

    return "\n".join(
        lines[start:end]
    )


def build_documents(symbols=None, repository_path=REPOSITORY_PATH, *, strict=False, parse_file=None):
    if symbols is None:
        symbols = load_symbols()

    documents = []
    if parse_file is None:
        parse_file = cache(get_ast_nodes)

    for index, symbol in enumerate(
        symbols
    ):

        try:

            source = read_symbol_source(
                symbol, repository_path, parse_file
            )

        except (OSError, SyntaxError, UnicodeError) as error:
            if strict:
                raise

            print(
                f"Skipping "
                f"{symbol['qualified_name']}: "
                f"{error}"
            )

            continue

        document = {

            "id": index,

            "qualified_name":
                symbol["qualified_name"],

            "name":
                symbol["name"],

            "type":
                symbol["type"],

            "file":
                symbol["file"],

            "line":
                symbol["line"],

            "text":
                source,
        }

        for field in ("symbol_id", "module", "module_id", "module_qualified_name"):
            if field in symbol:
                document[field] = symbol[field]
        documents.append(
            document
        )

    return documents


def save_documents(documents):

    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with OUTPUT_PATH.open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            documents,
            file,
            indent=2
        )


def main():

    print(
        "Building code documents..."
    )

    documents = build_documents()

    print(
        f"Documents created: "
        f"{len(documents)}"
    )

    save_documents(
        documents
    )

    print(
        f"Saved documents to: "
        f"{OUTPUT_PATH}"
    )

    print(
        "\nFirst document:\n"
    )

    if documents:

        document = documents[0]

        print(
            f"ID: "
            f"{document['id']}"
        )

        print(
            f"Symbol: "
            f"{document['qualified_name']}"
        )

        print(
            f"File: "
            f"{document['file']}"
        )

        print(
            f"Line: "
            f"{document['line']}"
        )


if __name__ == "__main__":

    main()
