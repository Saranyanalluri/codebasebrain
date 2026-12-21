"""Resolve static Python relationships within one indexed source tree."""

import ast
from collections import defaultdict
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import Path
import symtable


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (ast.ClassDef, *FUNCTIONS)


@dataclass
class Module:
    name: str
    file: str
    package: str
    tree: ast.Module
    scope: symtable.SymbolTable

    @property
    def id(self):
        return f"module:{self.file}"

    def graph_node(self):
        return {
            "symbol_id": self.id, "qualified_name": self.name, "module": self.name,
            "type": "module", "file": self.file, "line": 1,
        }


def module_identity(file, root_package):
    parts = Path(file).with_suffix("").parts
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    if root_package:
        parts = (root_package, *parts)
    name = ".".join(parts)
    return name, name if is_package else name.rpartition(".")[0]


def module_sources(repository_path):
    return {
        path.relative_to(repository_path).as_posix(): path
        for path in sorted(repository_path.rglob("*.py"))
        if path.resolve().is_relative_to(repository_path)
    }


def parse_module(path, file, root_package, source, tree):
    name, package = module_identity(file, root_package)
    return Module(name, file, package, tree, symtable.symtable(source, str(path), "exec"))


@dataclass(frozen=True)
class ImportBinding:
    module: str
    member: str = ""
    unaliased: bool = False


class LocalSyntax(ast.NodeVisitor):
    """Visit syntax in one lexical scope, leaving its nested scopes alone."""

    def __init__(self):
        self.calls = []
        self.names = set()
        self.attributes = set()

    def visit_Call(self, node):
        self.calls.append(node)
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            parts = expression_parts(node)
            if parts:
                self.attributes.add(parts)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Import(self, node):
        for alias in node.names:
            self.names.add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node):
        for alias in node.names:
            self.names.add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.names.add(node.rest)
        self.generic_visit(node)

    def visit_Lambda(self, node):
        pass

    visit_ListComp = visit_Lambda
    visit_SetComp = visit_Lambda
    visit_DictComp = visit_Lambda
    visit_GeneratorExp = visit_Lambda


def import_bindings(node, package):
    if isinstance(node, ast.Import):
        for alias in node.names:
            name = alias.asname or alias.name.split(".")[0]
            yield name, ImportBinding(alias.name, unaliased=alias.asname is None)
    elif isinstance(node, ast.ImportFrom):
        try:
            module = resolve_name("." * node.level + (node.module or ""), package)
        except ImportError:
            return
        for alias in node.names:
            yield alias.asname or alias.name, ImportBinding(module, alias.name)


def expression_parts(node):
    if isinstance(node, ast.Name):
        return (node.id,)
    if isinstance(node, ast.Attribute):
        base = expression_parts(node.value)
        if base:
            return (*base, node.attr)
    return ()


def child_scope(parent, node):
    return next(
        (scope for scope in parent.get_children()
         if scope.get_name() == node.name and scope.get_lineno() == node.lineno),
        None,
    )


def global_writes(scope):
    writes = {
        symbol.get_name() for symbol in scope.get_symbols()
        if symbol.is_declared_global() and (symbol.is_assigned() or symbol.is_imported())
    }
    for child in scope.get_children():
        writes.update(global_writes(child))
    return writes


class ModuleGraph:
    def __init__(self, modules, symbols):
        self.modules = {}
        self.names = defaultdict(list)
        self.symbols = {}
        self.locations = {}
        self.bindings = {}
        self.bound_names = {}
        self.methods = {}
        self.instance_writes = defaultdict(set)
        self.callable_methods = set()
        self.bases = {}
        self.children = defaultdict(set)
        self.edges = []
        self.method_syntax = {}
        self.unresolved = defaultdict(lambda: {"sites": [], "count": 0})

        for module in modules:
            self.modules[module.file] = module
            self.names[module.name].append(module)

        for symbol in symbols:
            file = Path(symbol["file"]).as_posix()
            module = self.modules.get(file)
            if module is None:
                continue
            symbol_id = f"{file}:{symbol['line']}:{symbol['qualified_name']}"
            symbol.update({
                "symbol_id": symbol_id,
                "file": module.file,
                "module": module.name,
                "module_id": module.id,
                "module_qualified_name": f"{module.name}.{symbol['qualified_name']}",
            })
            self.symbols[symbol_id] = symbol
            self.locations[(file, symbol["line"])] = symbol_id

    def build(self):
        for module in self.modules.values():
            self.collect_bindings(module)
        for module in self.modules.values():
            for node in module.tree.body:
                if isinstance(node, ast.ClassDef):
                    self.collect_class(module, node)
        for module in self.modules.values():
            self.collect_imports(module)
            for node in module.tree.body:
                if isinstance(node, ast.ClassDef):
                    self.collect_methods(module, node)
                elif isinstance(node, FUNCTIONS):
                    self.collect_calls(module, node, child_scope(module.scope, node))

        nodes = [module.graph_node() for module in self.modules.values()]
        return {"schema_version": 2, "nodes": [*self.symbols.values(), *nodes], "edges": self.edges}

    def unique_module(self, name):
        modules = self.names.get(name, [])
        return modules[0] if len(modules) == 1 else None

    def collect_bindings(self, module):
        bindings = defaultdict(list)
        other = LocalSyntax()
        for node in module.tree.body:
            if isinstance(node, DEFINITIONS):
                bindings[node.name].append(self.locations[(module.file, node.lineno)])
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for name, binding in import_bindings(node, module.package):
                    bindings[name].append(binding)
            else:
                other.visit(node)
        other.names.update(global_writes(module.scope))
        other.names.update(parts[0] for parts in other.attributes)
        self.bound_names[module.id] = set(bindings) | other.names
        if "*" in bindings or "*" in other.names:
            self.bindings[module.id] = {}
        else:
            self.bindings[module.id] = {}
            for name, choices in bindings.items():
                if name in other.names:
                    continue
                if len(choices) == 1:
                    self.bindings[module.id][name] = choices[0]
                elif all(
                    isinstance(choice, ImportBinding) and choice.unaliased
                    for choice in choices
                ):
                    self.bindings[module.id][name] = tuple(set(choices))

    def resolve(self, module, parts, visited=frozenset()):
        if not parts or (module.id, parts[0]) in visited:
            return None
        name, *tail = parts
        visited = visited | {(module.id, name)}
        binding = self.bindings[module.id].get(name)
        if isinstance(binding, tuple):
            matching = [
                choice for choice in binding
                if tail[:len(choice.module.split(".")) - 1] == choice.module.split(".")[1:]
            ]
            binding = max(matching, key=lambda choice: len(choice.module), default=None)
        if isinstance(binding, str):
            if not tail:
                return binding
            if len(tail) == 1 and self.symbols[binding]["type"] == "class":
                return self.lookup_method(binding, tail[0])
        elif isinstance(binding, ImportBinding):
            imported = self.unique_module(binding.module)
            if binding.member:
                if imported and binding.member in self.bound_names[imported.id]:
                    return self.resolve(imported, (binding.member, *tail), visited)
                submodule = self.imported_submodule(imported, binding.member)
                if submodule:
                    return self.resolve(submodule, tail, visited)
            elif imported:
                prefix = binding.module.split(".")[1:] if binding.unaliased else []
                if tail[:len(prefix)] == prefix:
                    return self.resolve(imported, tail[len(prefix):], visited)
        return None

    def imported_submodule(self, module, member):
        if (
            module and module.file.endswith("__init__.py") and member != "*"
            and not {member, "*", "__getattr__"} & self.bound_names[module.id]
        ):
            return self.unique_module(f"{module.name}.{member}")
        return None

    def edge(self, source, target, kind, module, node, **metadata):
        self.edges.append({
            "source": source,
            "target": target,
            "type": kind,
            "file": module.file,
            "line": node.lineno,
            **metadata,
        })

    def unresolved_site(self, module, owner, node, kind, expression):
        group = self.unresolved[module.file]
        group["count"] += 1
        if len(group["sites"]) < 100:
            group["sites"].append({
                "owner": owner, "line": node.lineno, "kind": kind, "expression": expression[:160],
            })

    def collect_class(self, module, node):
        class_id = self.locations[(module.file, node.lineno)]
        candidates = defaultdict(list)
        other = LocalSyntax()
        for child in node.body:
            if isinstance(child, FUNCTIONS):
                method_id = self.locations[(module.file, child.lineno)]
                candidates[child.name].append(method_id)
                self.edge(class_id, method_id, "DEFINES", module, child)
                if all(
                    expression_parts(decorator) in {("staticmethod",), ("classmethod",)}
                    for decorator in child.decorator_list
                ):
                    self.callable_methods.add(method_id)
                positional = child.args.posonlyargs + child.args.args
                if positional:
                    syntax = self.function_syntax(child)
                    self.method_syntax[method_id] = syntax
                    self.instance_writes[class_id].update(
                        parts[1] for parts in syntax.attributes
                        if len(parts) == 2 and parts[0] == positional[0].arg
                    )
            else:
                other.visit(child)
        # Block lookup through a class member that has an ambiguous binding.
        self.methods[class_id] = {
            name: choices[0] if len(choices) == 1 and name not in other.names else None
            for name, choices in candidates.items()
        }
        self.methods[class_id].update(dict.fromkeys(other.names))

        resolved_bases = []
        for base in node.bases:
            target = self.resolve(module, expression_parts(base))
            if target and self.symbols[target]["type"] == "class":
                self.edge(class_id, target, "INHERITS", module, node)
                self.children[target].add(class_id)
            else:
                self.unresolved_site(module, class_id, base, "unresolved_base",
                                     ".".join(expression_parts(base)) or type(base).__name__)
                target = None
            resolved_bases.append(target)
        self.bases[class_id] = resolved_bases

    def lookup_method(self, class_id, name, *, receiver=False):
        visited = set()
        while class_id and class_id not in visited:
            visited.add(class_id)
            if receiver and name in self.instance_writes[class_id]:
                return None
            if name in self.methods.get(class_id, {}):
                return self.methods[class_id][name]
            parents = self.bases.get(class_id, [])
            class_id = parents[0] if len(parents) == 1 else None
        return None

    def collect_methods(self, module, node):
        class_id = self.locations[(module.file, node.lineno)]
        scope = child_scope(module.scope, node)
        parents = self.bases[class_id]
        for method in node.body:
            if not isinstance(method, FUNCTIONS):
                continue
            method_id = self.locations[(module.file, method.lineno)]
            if len(parents) == 1 and self.methods[class_id].get(method.name) == method_id:
                inherited = self.lookup_method(parents[0], method.name)
                if inherited:
                    self.edge(method_id, inherited, "INHERITS_METHOD", module, method)
            if scope:
                self.collect_calls(module, method, child_scope(scope, method), class_id)

    def collect_imports(self, module):
        for node in ast.walk(module.tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for _, binding in import_bindings(node, module.package):
                imported = self.unique_module(binding.module)
                if binding.member:
                    imported = self.imported_submodule(imported, binding.member) or imported
                if imported and imported.id != module.id:
                    self.edge(module.id, imported.id, "IMPORTS", module, node, member=binding.member)
                elif not imported:
                    self.unresolved_site(module, module.id, node, "unresolved_import",
                                         ".".join(filter(None, (binding.module, binding.member))))

    def collect_calls(self, module, node, scope, class_id=None):
        if scope is None:
            return
        source = self.locations[(module.file, node.lineno)]
        syntax = self.method_syntax.pop(source, None) or self.function_syntax(node)

        positional = node.args.posonlyargs + node.args.args
        decorators = {expression_parts(decorator) for decorator in node.decorator_list}
        receiver = None
        if class_id and positional and decorators <= {
            ("classmethod",), ("property",),
        } and positional[0].arg not in syntax.names:
            receiver = positional[0].arg

        for call in syntax.calls:
            target, resolution = self.resolve_call(module, call.func, scope, class_id, receiver)
            if target and (
                self.symbols[target]["type"] != "method" or target in self.callable_methods
            ):
                self.edge(source, target, "CALLS", module, call, resolution=resolution)
            else:
                parts = expression_parts(call.func)
                kind = "dynamic_dispatch" if not parts or len(parts) > 1 else "unresolved_call"
                self.unresolved_site(module, source, call, kind, ".".join(parts) or type(call.func).__name__)

    @staticmethod
    def function_syntax(node):
        syntax = LocalSyntax()
        for statement in node.body:
            syntax.visit(statement)
        return syntax

    def resolve_call(self, module, function, scope, class_id, receiver):
        parts = expression_parts(function)
        if receiver and len(parts) == 2 and parts[0] == receiver:
            target = self.lookup_method(class_id, parts[1], receiver=True)
            descendants = list(self.children[class_id])
            seen = {class_id}
            while descendants:
                descendant = descendants.pop()
                if descendant in seen:
                    continue
                seen.add(descendant)
                if self.lookup_method(descendant, parts[1], receiver=True) != target:
                    return None, None
                descendants.extend(self.children[descendant])
            return target, "declared_receiver"

        if (
            receiver and isinstance(function, ast.Attribute) and isinstance(function.value, ast.Call)
            and expression_parts(function.value.func) == ("super",)
            and not function.value.args and not function.value.keywords
            and "super" not in self.bound_names[module.id]
            and self.global_name(scope, "super")
        ):
            parents = self.bases[class_id]
            if len(parents) == 1:
                return self.lookup_method(parents[0], function.attr), "declared_base"

        if parts and self.global_name(scope, parts[0]):
            return self.resolve(module, parts), "module_binding"
        return None, None

    @staticmethod
    def global_name(scope, name):
        try:
            symbol = scope.lookup(name)
            return symbol.is_global() and not (symbol.is_assigned() or symbol.is_imported())
        except KeyError:
            return True
