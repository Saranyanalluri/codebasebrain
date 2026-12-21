from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.impact_analysis import ImpactIndex
from app.index_repository import update_index


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "sample"
        self.source.mkdir()
        self.first = self.root / "first"
        self.second = self.root / "second"

    def write(self, file, source):
        path = self.source / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return path

    def test_call_cycle_recursion_aliases_and_limits(self):
        self.write("a.py", "from b import second as alias\n\ndef first():\n    return first() or alias()\n")
        self.write("b.py", "import a as other\n\ndef second():\n    return other.first()\n")
        self.write("c.py", "from b import second\n\ndef third():\n    return second()\n")
        update_index(self.source, self.first)
        index = ImpactIndex(self.first)
        target = "a.py:3:first"
        shallow = index.analyze(symbol_id=target, depth=1, relation="callers")
        self.assertTrue(shallow["recursive"])
        self.assertTrue(shallow["truncated"])
        self.assertEqual([i["symbol"]["qualified_name"] for i in shallow["affected"]], ["second"])
        full = index.analyze(symbol_id=target, relation="callers")
        self.assertEqual([(i["symbol"]["qualified_name"], i["classification"]) for i in full["affected"]],
                         [("second", "direct_caller"), ("third", "transitive_caller")])
        path = full["affected"][1]["path"]
        self.assertEqual([(step["dependent"]["qualified_name"], step["dependency"]["qualified_name"]) for step in path],
                         [("third", "second"), ("second", "first")])
        self.assertTrue(index.analyze(symbol_id=target, limit=1, relation="callers")["truncated"])
        modules = index.analyze(symbol_id="module:a.py")
        self.assertEqual({item["symbol"]["file"] for item in modules["affected"]}, {"b.py", "c.py"})

    def test_inheritance_and_inferred_containment_are_separate(self):
        self.write("base.py", "class Base:\n    def act(self):\n        return 1\n")
        self.write("sub.py", "from base import Base as Parent\n\nclass Sub(Parent):\n    def act(self):\n        return super().act()\n")
        update_index(self.source, self.first)
        index = ImpactIndex(self.first)
        base = index.analyze(symbol_id="base.py:1:Base")
        self.assertTrue(any(i["symbol"]["qualified_name"] == "Sub" and i["path"][0]["relation"] == "INHERITS"
                            for i in base["affected"]))
        method = index.analyze(symbol_id="base.py:2:Base.act")
        effects = {i["symbol"]["symbol_id"]: i for i in method["affected"]}
        self.assertEqual(effects["sub.py:4:Sub.act"]["evidence"], "static")
        self.assertEqual(effects["base.py:1:Base"]["classification"], "potential_impact")
        self.assertEqual(effects["base.py:1:Base"]["path"][0]["relation"], "DEFINES")

    def test_routes_test_roles_and_dynamic_references(self):
        self.write("core.py", "def calculate():\n    return 1\n")
        self.write("routes.py", "from flask import Flask as MakeApp\nfrom core import calculate as calc\n"
                   "app = MakeApp(__name__)\n\n@app.get('/value')\ndef endpoint():\n    return calc()\n")
        self.write("test_routes.py", "from routes import endpoint\n\ndef test_endpoint():\n    return endpoint()\n")
        self.write("dynamic.py", "import unknown_module\n\ndef dynamic(obj):\n    return getattr(obj, 'value')()\n")
        update_index(self.source, self.first)
        index = ImpactIndex(self.first)
        answer = index.analyze(symbol_id="core.py:1:calculate", relation="callers")
        roles = [(item["roles"][0]["kind"], item["roles"][0]["label"]) for item in answer["affected"]]
        self.assertEqual(roles, [("endpoint", "GET /value"), ("test", "test_endpoint")])
        dynamic = index.analyze(symbol_id="dynamic.py:3:dynamic")
        self.assertTrue(any(site["kind"] == "dynamic_dispatch" for site in dynamic["unresolved"]))
        self.assertEqual(dynamic["affected"][-1]["symbol"]["symbol_id"], "module:dynamic.py")
        self.assertTrue(any(site["kind"] == "unresolved_import" for site in dynamic["unresolved"]))

    def test_git_changes_deletion_history_and_definition_rename(self):
        self.write("a.py", "def old():\n    return 9\n\ndef altered():\n    return 1\n\ndef removed():\n    return 0\n")
        self.write("callers.py", "from a import removed\n\ndef uses_removed():\n    return removed()\n")
        self.write("old_file.py", "def moved():\n    return 'moved'\n")
        update_index(self.source, self.first, revision="a" * 40)
        self.write("a.py", "\n\ndef new():\n    return 9\n\ndef altered():\n    return 2\n\ndef added():\n    return 10\n")
        (self.source / "old_file.py").rename(self.source / "new_file.py")
        update_index(self.source, self.second, previous=self.first, revision="b" * 40,
                     git_paths=("a.py", "old_file.py", "new_file.py"), git_diff_available=True)
        index = ImpactIndex(self.second)
        page = index.changes(0, 20)
        self.assertEqual(page["source"], "git_diff")
        self.assertEqual(page["base_revision"], "a" * 40)
        changes = {(row["after"] or row["before"])["qualified_name"]: row for row in page["items"]}
        for name, kind in (("added", "added"), ("altered", "modified"), ("new", "renamed"),
                           ("removed", "deleted"), ("moved", "renamed")):
            self.assertEqual(changes[name]["kind"], kind)
            self.assertEqual(changes[name]["evidence"], "git_diff")
        self.assertEqual(changes["new"]["pairing"], "matching_definition")
        self.assertFalse(changes["new"]["content_changed"])
        self.assertEqual(changes["moved"]["before"]["file"], "old_file.py")
        deleted = index.analyze(change_id=changes["removed"]["id"], relation="callers")
        self.assertEqual(deleted["affected"][0]["symbol"]["qualified_name"], "uses_removed")
        self.assertEqual(deleted["affected"][0]["snapshot"], "previous")
        self.assertEqual(deleted["affected"][0]["path"][0]["line"], 4)

    def test_line_shifts_and_duplicate_definitions_do_not_create_changes(self):
        text = "def repeated():\n    return 1\n\ndef repeated():\n    return 1\n"
        self.write("duplicates.py", text)
        update_index(self.source, self.first)
        self.write("duplicates.py", "\n\n" + text)
        update_index(self.source, self.second, previous=self.first)
        self.assertEqual(ImpactIndex(self.second).changes(0, 10)["total"], 0)
