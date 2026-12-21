import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.index_repository import MANIFEST, parse_source, update_index
from app.impact_facts import CHANGES_FILE, FACTS_FILE


class IncrementalIndexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "sample"
        self.source.mkdir()
        self.old = self.root / "old"
        self.new = self.root / "new"

    def write(self, file, text):
        path = self.source / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def assert_full_parity(self, *, allow_empty=False):
        full = self.root / "full"
        update_index(self.source, full, allow_empty=allow_empty)
        for path in full.glob("*.json"):
            if path.name == FACTS_FILE:
                actual = json.loads((self.new / path.name).read_text(encoding="utf-8"))
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["files"], actual["files"])
            elif path.name not in {MANIFEST, CHANGES_FILE}:
                self.assertEqual(path.read_bytes(), (self.new / path.name).read_bytes(), path.name)

    def test_changes_unresolved_import_reexport_and_deleted_edges(self):
        self.write("pkg/__init__.py", "from .provider import implementation\n")
        self.write("pkg/use.py", "from pkg import implementation\n\ndef caller():\n    return implementation()\n")
        self.write("pkg/stale.py", "def stale():\n    return 1\n")
        self.write("loose.py", "def moved():\n    return 2\n")
        self.write("untouched.py", "def untouched():\n    return 3\n")
        update_index(self.source, self.old)
        self.write("pkg/provider.py", "def implementation():\n    return 4\n")
        self.write("pkg/use.py", "from pkg import implementation\n\n\ndef caller():\n    return implementation()\n")
        (self.source / "pkg/stale.py").unlink()
        (self.source / "loose.py").rename(self.source / "moved.py")

        with patch("app.index_repository.parse_source", wraps=parse_source) as parse:
            _, _, stats = update_index(self.source, self.new, previous=self.old)
        self.assertEqual([stats[field] for field in ("added_files", "modified_files", "deleted_files", "renamed_files")], [1, 1, 1, 1])
        self.assertEqual(stats["reused_documents"], 1)
        self.assertNotIn("untouched.py", [call.args[0].name for call in parse.call_args_list])
        graph = json.loads((self.new / "code_graph.json").read_text(encoding="utf-8"))
        self.assertNotIn("pkg/stale.py", {node["file"] for node in graph["nodes"]})
        self.assertNotIn("loose.py", {node["file"] for node in graph["nodes"]})
        self.assertIn(("pkg/use.py:4:caller", "pkg/provider.py:1:implementation"),
                      {(edge["source"], edge["target"]) for edge in graph["edges"] if edge["type"] == "CALLS"})
        self.assert_full_parity()

    def test_new_override_changes_existing_receiver_edges(self):
        self.write("base.py", "class Base:\n    def act(self):\n        return 1\n    def run(self):\n        return self.act()\n")
        self.write("side.py", "def independent():\n    return 2\n")
        update_index(self.source, self.old)
        self.assertIn('"type": "CALLS"', (self.old / "code_graph.json").read_text(encoding="utf-8"))
        self.write("override.py", "from base import Base\n\nclass Derived(Base):\n    def act(self):\n        return 3\n")
        _, _, stats = update_index(self.source, self.new, previous=self.old)
        self.assertNotIn('"type": "CALLS"', (self.new / "code_graph.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["graph_files_rebuilt"], 2)
        self.assert_full_parity()

    def test_no_op_and_legacy_fallback(self):
        self.write("only.py", "def only():\n    return 1\n")
        update_index(self.source, self.old)
        with patch("app.index_repository.parse_source", side_effect=AssertionError("unexpected parsing")):
            _, _, stats = update_index(self.source, self.new, previous=self.old)
        self.assertEqual((stats["mode"], stats["reused_documents"], stats["graph_files_rebuilt"]), ("incremental", 1, 0))
        self.assert_full_parity()
        (self.old / MANIFEST).unlink()
        _, _, stats = update_index(self.source, self.root / "fallback", previous=self.old)
        self.assertEqual((stats["mode"], stats["fallback_reason"]), ("full", "baseline_unavailable"))

    def test_git_hint_recognizes_rename_with_modified_content(self):
        old_path = self.write("old.py", "def old():\n    return 1\n")
        update_index(self.source, self.old, revision="a" * 40)
        old_path.unlink()
        self.write("new.py", "def new():\n    return 2\n")
        _, _, stats = update_index(self.source, self.new, previous=self.old,
                                   git_renames=[("old.py", "new.py")], revision="b" * 40)
        self.assertEqual([stats[field] for field in ("added_files", "deleted_files", "renamed_files")], [0, 0, 1])
        self.assertEqual(stats["source_revision"], "b" * 40)
        self.assert_full_parity()

    def test_last_python_file_can_be_deleted(self):
        path = self.write("only.py", "def only():\n    return 1\n")
        update_index(self.source, self.old)
        path.unlink()
        documents, edges, stats = update_index(self.source, self.new, previous=self.old)
        self.assertEqual((documents, edges, stats["deleted_files"]), (0, 0, 1))
        self.assert_full_parity(allow_empty=True)

    def test_embeddings_reuse_unchanged_text_in_edited_file(self):
        import numpy as np

        class LocalEncoder:
            def __init__(self, *args, **options):
                if not options["local_files_only"]:
                    raise AssertionError("Indexing requested an online model")

            def get_embedding_dimension(self):
                return 2

            def encode(self, texts, **options):
                return np.array([[len(text), sum(map(ord, text))] for text in texts], dtype=np.float32)

        self.write("module.py", "def skip():\n    return 1\n\ndef edit():\n    return 2\n")
        self.write("old_name.py", "def move():\n    return 3\n")
        with patch.dict(sys.modules, {"sentence_transformers": SimpleNamespace(SentenceTransformer=LocalEncoder)}):
            _, _, initial = update_index(self.source, self.old, embeddings=True)
            self.assertEqual(initial["embedding_misses"], 3)
            self.write("module.py", "\n\ndef skip():\n    return 1\n\ndef edit():\n    return 4\n")
            (self.source / "old_name.py").rename(self.source / "new_name.py")
            _, _, stats = update_index(self.source, self.new, previous=self.old, embeddings=True)
            full = self.root / "full"
            update_index(self.source, full, embeddings=True)
            filename = "code_documents.embeddings.npz"
            with np.load(self.new / filename) as inc, np.load(full / filename) as clean:
                np.testing.assert_array_equal(inc["embeddings"], clean["embeddings"])
        self.assertEqual((stats["embedding_hits"], stats["embedding_misses"]), (1, 2))
