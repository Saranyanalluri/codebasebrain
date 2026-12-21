"""Explain reverse dependencies using indexed static evidence."""

from collections import defaultdict, deque
import json

from app.impact_facts import CHANGES_FILE, FACTS_FILE, read_impact_file


DEPENDENCIES = {"CALLS", "IMPORTS", "INHERITS", "INHERITS_METHOD", "DEFINES"}
INFERRED = {"DEFINES", "CONTAINS"}
WALK_LIMIT = 10_000
SITE_LIMIT = 100


class ImpactGraph:
    def __init__(self, graph, files=None):
        self.nodes = {node["symbol_id"]: node for node in graph["nodes"]}
        self.files = files
        self.reverse = defaultdict(list)
        self.roles = {}
        if files is not None:
            self.roles = {identity: symbol["roles"] for file in files.values()
                          for identity, symbol in file["symbols"].items() if symbol.get("roles")}
        for edge in graph["edges"]:
            if edge["type"] in DEPENDENCIES and edge["source"] in self.nodes and edge["target"] in self.nodes:
                self.reverse[edge["target"]].append(edge)
        for identity, node in self.nodes.items():
            parent = "module:" + node["file"]
            if node["type"] in ("class", "function") and parent in self.nodes:
                self.reverse[identity].append({
                    "source": parent, "target": identity, "type": "CONTAINS", "file": node["file"], "line": node["line"],
                })

    def walk(self, seed, depth, *, calls_only=False, inferred=False):
        queue = deque([(seed, ())])
        visited = {seed}
        dependents = {}
        recursive = False
        truncated = False
        while queue:
            target, path = queue.popleft()
            for edge in self.reverse.get(target, ()):
                relation = edge["type"]
                source = edge["source"]
                if (calls_only and relation != "CALLS") or (not inferred and relation in INFERRED):
                    continue
                if source == seed and relation == "CALLS" and all(step["type"] == "CALLS" for step in path):
                    recursive = True
                if source in visited:
                    continue
                if len(path) >= depth or len(visited) >= WALK_LIMIT:
                    truncated = True
                    continue
                visited.add(source)
                next_path = (*path, edge)
                dependents[source] = next_path
                queue.append((source, next_path))
        return dependents, recursive, truncated

    def paths(self, seed, depth, relation):
        callers, recursive, caller_limit = self.walk(seed, depth, calls_only=True)
        if relation == "callers":
            return callers, recursive, caller_limit
        static, _, static_limit = self.walk(seed, depth)
        potential, _, potential_limit = self.walk(seed, depth, inferred=True)
        for node, path in static.items():
            callers.setdefault(node, path)
        for node, path in potential.items():
            callers.setdefault(node, path)
        return callers, recursive, caller_limit or static_limit or potential_limit

    def describe(self, identity, path, snapshot):
        inferred = any(edge["type"] in INFERRED for edge in path)
        if inferred:
            classification = "potential_impact"
        elif all(edge["type"] == "CALLS" for edge in path):
            classification = "direct_caller" if len(path) == 1 else "transitive_caller"
        else:
            classification = "static_dependency"
        return {
            "symbol": self.nodes[identity], "classification": classification,
            "evidence": "inferred" if inferred else "static", "snapshot": snapshot,
            "roles": self.roles.get(identity, []),
            "path": [{
                "dependent": self.nodes[edge["source"]], "dependency": self.nodes[edge["target"]],
                "relation": edge["type"], "file": edge.get("file"), "line": edge.get("line"),
                "resolution": edge.get("resolution") or edge.get("member"),
                "evidence": "inferred" if edge["type"] in INFERRED else "static",
            } for edge in reversed(path)],
        }

    def unresolved(self, owners, snapshot):
        sites, incomplete = [], False
        if self.files is None:
            return sites, True
        owners_by_file = defaultdict(set)
        for owner in owners:
            owners_by_file[self.nodes[owner]["file"]].add(owner)
        for file, identities in sorted(owners_by_file.items()):
            group = self.files[file]["unresolved"]
            incomplete |= group["count"] > len(group["sites"])
            sites.extend({**site, "file": file, "snapshot": snapshot}
                         for site in group["sites"] if site["owner"] in identities)
        return sites, incomplete


def logical_symbol(node):
    return node["file"], node["type"], node["qualified_name"]


class ImpactIndex:
    def __init__(self, directory):
        graph = json.loads((directory / "code_graph.json").read_text(encoding="utf-8"))
        facts = read_impact_file(directory, FACTS_FILE)
        self.current = ImpactGraph(graph, facts["files"] if facts else None)
        self.comparison = read_impact_file(directory, CHANGES_FILE)
        self.previous = None
        if self.comparison and "previous_graph" in self.comparison:
            self.previous = ImpactGraph(self.comparison["previous_graph"], self.comparison["previous_files"])

    def changes(self, offset, limit):
        if not self.comparison:
            return {"baseline_available": False, "base_revision": None, "revision": None,
                    "source": "snapshot", "items": [], "total": 0, "offset": offset, "limit": limit}
        fields = ("baseline_available", "base_revision", "revision", "source")
        changes = self.comparison["changes"]
        return {**{key: self.comparison[key] for key in fields}, "items": changes[offset:offset + limit],
                "total": len(changes), "offset": offset, "limit": limit}

    def analyze(self, *, symbol_id=None, change_id=None, depth=4, limit=30, relation="all"):
        change = None
        targets = []
        if change_id is not None:
            changes = self.comparison["changes"] if self.comparison else []
            if not 0 <= change_id < len(changes):
                raise KeyError(change_id)
            change = changes[change_id]
            if change["after"]:
                targets.append((self.current, change["after"]["symbol_id"], "current"))
            if change["before"]:
                targets.append((self.previous, change["before"]["symbol_id"], "previous"))
        else:
            targets.append((self.current, symbol_id, "current"))

        matches = []
        seen = set()
        recursive = truncated = incomplete = False
        target_info = []
        for graph, seed, snapshot in targets:
            node = graph.nodes[seed]
            target_info.append({"symbol": node, "snapshot": snapshot, "roles": graph.roles.get(seed, [])})
            paths, recursion, depth_limit = graph.paths(seed, depth, relation)
            recursive |= recursion
            truncated |= depth_limit
            for identity, path in paths.items():
                key = logical_symbol(graph.nodes[identity])
                # Distinct definitions may share a name in one snapshot. Merge
                # only an unambiguous counterpart across snapshots.
                matches.append((graph, identity, path, snapshot, key))
        names = defaultdict(set)
        for graph, identity, _, snapshot, key in matches:
            names[key, snapshot].add(identity)
        affected, owners = [], defaultdict(set)
        for graph, seed, snapshot in targets:
            owners[graph, snapshot].add(seed)
        for graph, identity, path, snapshot, key in matches:
            if snapshot == "previous" and key in seen and len(names[key, "previous"]) == len(names[key, "current"]) == 1:
                continue
            if len(affected) == limit:
                truncated = True
                break
            affected.append(graph.describe(identity, path, snapshot))
            owners[graph, snapshot].add(identity)
            if snapshot == "current":
                seen.add(key)
        sites = []
        for (graph, snapshot), identities in owners.items():
            unresolved, partial = graph.unresolved(identities, snapshot)
            sites.extend(unresolved)
            incomplete |= partial
        return {"change": change, "targets": target_info, "affected": affected, "recursive": recursive,
                "truncated": truncated, "unresolved": sites[:SITE_LIMIT],
                "unresolved_incomplete": incomplete or truncated or len(sites) > SITE_LIMIT}
