from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.api.engine import EngineIndex
from app.api.schemas import QueryRequest
from app.index_repository import build_index


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "environment"
        self.index = self.root / "index"
        self.source.mkdir()

    def write(self, file, source):
        (self.source / file).write_text(source, encoding="utf-8")

    def run_query(self, engine, question):
        return engine.query(QueryRequest(question=question))

    def test_named_lookup_uses_definition_contract_across_libraries(self):
        self.write("lookup.py", '''class Catalog:
    def load_candidates(self, names):
        """Like lookup but tries loading multiple record names."""
        return self.lookup(names[0])

    def lookup(self, name):
        """Load a record by name."""
        resolved = self.normalize(name)
        return self.read(resolved)
''')
        build_index(self.source, self.index)
        result = self.run_query(EngineIndex(self.index), "How does the catalog load a named record?")
        self.assertEqual(result["evidence_status"], "answered")
        self.assertEqual([claim["text"] for claim in result["claims"]],
                         ["resolved = self.normalize(name)", "RETURN self.read(resolved)"])
        self.assertTrue(all(claim["citations"][0]["qualified_name"] == "Catalog.lookup" for claim in result["claims"]))

    def test_valid_citation_does_not_accept_an_unrelated_claim(self):
        self.write("test_helpers.py", "def parse_value():\n    return 42\n")
        self.write("duplicate.py", "def parse_value():\n    return 12\n")
        build_index(self.source, self.index)
        engine = EngineIndex(self.index)
        direct = self.run_query(engine, "What does test_helpers.parse_value return?")
        self.assertEqual(direct["claims"][0]["text"], "RETURN 42")
        self.assertEqual(engine.verifier.validate(direct["claims"][0]["citations"][0]), "valid")
        for question in ("Explain parse_value", "How does test_helpers.parse_value predict weather?"):
            with self.subTest(question=question):
                answer = self.run_query(engine, question)
                self.assertEqual(answer["evidence_status"], "abstained")
                self.assertEqual(answer["citations"], [])

    def test_static_import_and_inheritance_use_graph_evidence(self):
        self.write("core.py", "class Base:\n    def resolve(self):\n        return 1\n")
        self.write("worker.py", "from core import Base\n\nclass Worker(Base):\n    pass\n")
        build_index(self.source, self.index)
        engine = EngineIndex(self.index)
        imported = self.run_query(engine, "Does worker import core?")
        self.assertEqual(imported["evidence_status"], "answered")
        self.assertEqual(imported["claims"][0]["relationship"]["relation"], "IMPORTS")
        self.assertEqual(imported["claims"][0]["relationship"]["line"], 1)
        inherited = self.run_query(engine, "Does worker.Worker inherit from core.Base?")
        self.assertEqual(inherited["evidence_status"], "answered")
        self.assertEqual(inherited["claims"][0]["relationship"]["relation"], "INHERITS")
        self.assertEqual(inherited["claims"][0]["citations"][0]["line"], 3)

    def test_claim_can_cite_lines_beyond_the_preview(self):
        self.write("calculation.py", "def total():\n" + "    value = 1\n" * 45 + "    return value\n")
        build_index(self.source, self.index)
        engine = EngineIndex(self.index)
        result = self.run_query(engine, "What does calculation.total return?")
        self.assertEqual(result["evidence_status"], "answered")
        self.assertTrue(result["citations"][0]["truncated"])
        evidence = result["claims"][0]["citations"][0]
        self.assertEqual((evidence["line"], evidence["end_line"], evidence["excerpt"]), (47, 47, "    return value"))
        self.assertEqual(engine.verifier.validate(evidence), "valid")
        self.assertEqual(engine.verifier.validate({**evidence, "line": 46, "end_line": 46}), "excerpt_mismatch")
