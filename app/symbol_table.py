import ast
import json
from pathlib import Path
from tokenize import open as open_python


REPOSITORY_PATH = Path(
    "data/repositories/flask/src/flask"
)

OUTPUT_PATH = Path(
    "data/indexes/symbols.json"
)


def discover_symbols(repository_path=REPOSITORY_PATH):

    symbols = []

    python_files = sorted(repository_path.rglob("*.py"))

    for file_path in python_files:

        if not file_path.resolve().is_relative_to(repository_path.resolve()):
            continue
        with open_python(file_path) as source_file:
            source_code = source_file.read()

        tree = ast.parse(source_code, filename=str(file_path))

        relative_path = file_path.relative_to(
            repository_path
        )

        for node in tree.body:

            # -------------------------
            # CLASS
            # -------------------------

            if isinstance(node, ast.ClassDef):

                class_record = {
                    "name": node.name,
                    "qualified_name": node.name,
                    "type": "class",
                    "file": str(relative_path),
                    "line": node.lineno,
                }

                symbols.append(class_record)

                # Methods
                for child in node.body:

                    if isinstance(
                        child,
                        (
                            ast.FunctionDef,
                            ast.AsyncFunctionDef,
                        ),
                    ):

                        method_record = {
                            "name": child.name,
                            "qualified_name": (
                                f"{node.name}.{child.name}"
                            ),
                            "type": "method",
                            "file": str(relative_path),
                            "line": child.lineno,
                        }

                        symbols.append(
                            method_record
                        )

            # -------------------------
            # TOP-LEVEL FUNCTION
            # -------------------------

            elif isinstance(
                node,
                (
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                ),
            ):

                function_record = {
                    "name": node.name,
                    "qualified_name": node.name,
                    "type": "function",
                    "file": str(relative_path),
                    "line": node.lineno,
                }

                symbols.append(
                    function_record
                )

    return symbols


def save_symbols(symbols):

    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with OUTPUT_PATH.open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            symbols,
            file,
            indent=2
        )


def main():

    print("Discovering symbols...")

    symbols = discover_symbols()

    print(
        f"Discovered {len(symbols)} symbols."
    )

    save_symbols(symbols)

    print(
        f"Saved symbol table to: {OUTPUT_PATH}"
    )


if __name__ == "__main__":
    main()
