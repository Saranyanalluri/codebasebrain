"""Index static impact evidence alongside the existing retrieval artifacts."""

import ast
from collections import defaultdict
from copy import copy
import hashlib
import json
from pathlib import PurePosixPath

from app.module_graph import DEFINITIONS, FUNCTIONS, expression_parts, import_bindings


FACTS_FILE = "impact_facts.json"
CHANGES_FILE = "impact_changes.json"
IMPACT_VERSION = 1
WEB_FACTORIES = {
    "flask.Flask", "flask.Blueprint", "flask.app.Flask", "flask.blueprints.Blueprint",
    "fastapi.FastAPI", "fastapi.APIRouter", "fastapi.routing.APIRouter",
}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "options", "head", "trace"}


def read_impact_file(directory, name):
    if directory is not None:
        try:
            record = json.loads((directory / name).read_text(encoding="utf-8"))
            if record.get("version") == IMPACT_VERSION:
                return record
        except (OSError, ValueError, AttributeError):
            pass
    return None


def fingerprint(node):
    return hashlib.sha256(ast.dump(node).encode("utf-8")).hexdigest()


def endpoint_bindings(tree):
    imports, assignments = defaultdict(list), defaultdict(list)
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.level:
                continue
            for name, binding in import_bindings(node, ""):
                imports[name].append(binding)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    assignments[target.id].append(node.value if not isinstance(node, ast.AugAssign) else None)
        elif isinstance(node, DEFINITIONS):
            assignments[node.name].append(None)
    apps = set()
    for name, values in assignments.items():
        if len(values) != 1 or not isinstance(values[0], ast.Call) or name in imports:
            continue
        parts = expression_parts(values[0].func)
        bindings = imports.get(parts[0], ()) if parts else ()
        if len(bindings) != 1 or parts[0] in assignments:
            continue
        binding = bindings[0]
        target = ".".join(filter(None, (binding.module, binding.member, *parts[1:])))
        if target in WEB_FACTORIES:
            apps.add(name)
    return apps


def literal_string(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def roles_for(file, symbol, node, apps):
    filename = PurePosixPath(file)
    test_file = "tests" in filename.parts[:-1] or filename.stem.startswith("test_") or filename.stem.endswith("_test")
    name = symbol["name"]
    roles = []
    if test_file and (name.startswith("test_") or (symbol["type"] == "class" and name.startswith("Test"))):
        roles.append({"kind": "test", "line": node.lineno, "label": symbol["qualified_name"][:200]})
    for decorator in node.decorator_list:
        if not isinstance(decorator, ast.Call):
            continue
        parts = expression_parts(decorator.func)
        if len(parts) != 2 or parts[0] not in apps or parts[1] not in HTTP_VERBS | {"route", "api_route"}:
            continue
        options = {keyword.arg: keyword.value for keyword in decorator.keywords}
        path = literal_string(decorator.args[0] if decorator.args else options.get("path", options.get("rule")))
        if path is None:
            continue
        methods = options.get("methods")
        if parts[1] in HTTP_VERBS:
            verbs = parts[1].upper()
        elif isinstance(methods, (ast.List, ast.Tuple, ast.Set)) and methods.elts:
            verbs = ", ".join(literal_string(item) or "?" for item in methods.elts)
        else:
            verbs = "HTTP" if methods is None else "Unknown method"
        roles.append({"kind": "endpoint", "line": decorator.lineno, "label": f"{verbs} {path}"[:200]})
    return roles


def file_facts(file, tree, symbols):
    nodes = {}
    for node in tree.body:
        if isinstance(node, DEFINITIONS):
            nodes[node.lineno] = node
        if isinstance(node, ast.ClassDef):
            nodes.update((method.lineno, method) for method in node.body if isinstance(method, FUNCTIONS))
    root = ast.Module(body=[node for node in tree.body if not isinstance(node, DEFINITIONS)], type_ignores=[])
    facts = {f"module:{file}": {"digest": fingerprint(root)}}
    apps = endpoint_bindings(tree)
    for symbol in symbols:
        node = nodes[symbol["line"]]
        shape = copy(node)
        if isinstance(node, ast.ClassDef):
            shape.body = [member for member in node.body if not isinstance(member, FUNCTIONS)]
        dumped = ast.dump(shape)
        prefix = f"{type(shape).__name__}(name="
        named = prefix + repr(shape.name)
        if dumped.startswith(named):
            unnamed = prefix + "''" + dumped[len(named):]
        else:
            # Keep the previous digest if a future Python changes AST formatting.
            shape.name = ""
            unnamed = ast.dump(shape)
        record = {"digest": hashlib.sha256(dumped.encode()).hexdigest(),
                  "rename_digest": hashlib.sha256(unnamed.encode()).hexdigest()}
        roles = roles_for(file, symbol, node, apps)
        if roles:
            record["roles"] = roles
        facts[symbol["symbol_id"]] = record
    return facts


def change_records(before, after, old_graph, new_graph, renames, git_paths):
    old_nodes = {node["symbol_id"]: node for node in old_graph["nodes"]}
    new_nodes = {node["symbol_id"]: node for node in new_graph["nodes"]}
    old_facts = {key: value for file in before.values() for key, value in file["symbols"].items()}
    new_facts = {key: value for file in after.values() for key, value in file["symbols"].items()}
    prior, current = set(old_facts), set(new_facts)
    changes = []
    git_paths = set(git_paths)

    def add(kind, old=None, new=None, pairing=None):
        previous = old_nodes[old] if old else None
        latest = new_nodes[new] if new else None
        evidence = "git_diff" if any(node and node["file"] in git_paths for node in (previous, latest)) else "snapshot"
        edited = bool(old and new and pairing != "matching_definition" and
                      old_facts[old]["digest"] != new_facts[new]["digest"])
        changes.append({"kind": kind, "before": previous, "after": latest, "evidence": evidence,
                        "pairing": pairing, "content_changed": edited})

    def group(ids, nodes, key):
        groups = defaultdict(list)
        for identity in ids:
            groups[key(nodes[identity], identity)].append(identity)
        return groups

    def pair(old, new, renamed, evidence):
        prior.remove(old)
        current.remove(new)
        if renamed:
            add("renamed", old, new, evidence)
        elif old_facts[old]["digest"] != new_facts[new]["digest"]:
            add("modified", old, new)

    def logical(node, old):
        name = "" if node["type"] == "module" else node["qualified_name"]
        return (renames.get(node["file"], node["file"]) if old else node["file"], node["type"], name)

    for match_content in (True, False):
        left = group(prior, old_nodes, lambda n, i: (logical(n, True), old_facts[i]["digest"] if match_content else None))
        right = group(current, new_nodes, lambda n, i: (logical(n, False), new_facts[i]["digest"] if match_content else None))
        for key in left.keys() & right.keys():
            if len(left[key]) == len(right[key]) and (match_content or len(left[key]) == 1):
                old_order = sorted(left[key], key=lambda identity: old_nodes[identity]["line"])
                new_order = sorted(right[key], key=lambda identity: new_nodes[identity]["line"])
                for old, new in zip(old_order, new_order, strict=True):
                    pair(old, new, old_nodes[old]["file"] != new_nodes[new]["file"], "file_rename")

    def shape(node, record, old):
        return (*logical(node, old)[:2], record["rename_digest"])

    left = group((i for i in prior if "rename_digest" in old_facts[i]), old_nodes,
                 lambda n, i: shape(n, old_facts[i], True))
    right = group((i for i in current if "rename_digest" in new_facts[i]), new_nodes,
                  lambda n, i: shape(n, new_facts[i], False))
    for key in left.keys() & right.keys():
        if len(left[key]) == len(right[key]) == 1:
            pair(left[key][0], right[key][0], True, "matching_definition")
    for old in prior:
        add("deleted", old=old)
    for new in current:
        add("added", new=new)
    changes.sort(key=lambda change: ((change["after"] or change["before"])["file"],
                                     (change["after"] or change["before"])["line"], change["kind"]))
    return [{"id": index, **change} for index, change in enumerate(changes)]
