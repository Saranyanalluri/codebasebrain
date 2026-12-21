import json
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest

from app.context_builder import ContextBuilder
from app.hybrid_retriever import HybridRetriever
from app.index_repository import build_index
from app.llm_answer_generator import LLMAnswerGenerator


class ModuleGraphTests(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(TemporaryDirectory())
        self.source = Path(workspace) / "sample"
        self.index = Path(workspace) / "index"

    def write(self, file, content):
        path = self.source / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(content), encoding="utf-8")

    def build(self):
        build_index(self.source, self.index)
        graph = json.loads((self.index / "code_graph.json").read_text(encoding="utf-8"))
        self.nodes = {node["symbol_id"]: node for node in graph["nodes"]}
        self.edges = graph["edges"]
        self.assertEqual(len(self.nodes), len(graph["nodes"]))
        self.assertEqual(graph["schema_version"], 2)
        for edge in self.edges:
            self.assertIn(edge["source"], self.nodes)
            self.assertIn(edge["target"], self.nodes)

    def targets(self, source, kind="CALLS"):
        return {
            self.nodes[edge["target"]].get("module_qualified_name", self.nodes[edge["target"]]["module"])
            for edge in self.edges
            if edge["type"] == kind
            and self.nodes[edge["source"]].get("module_qualified_name", self.nodes[edge["source"]]["module"]) == source
        }

    def test_lexical_reranking_prefers_the_dependency_subject_and_keeps_the_first_page(self):
        self.write("__init__.py", "")
        self.write("backend.py", "def read():\n    return 1\n")
        self.write("service.py", """
            from . import backend

            def retrieve():
                return backend.read()

            def retrieve_later():
                return retrieve()
        """)
        self.build()
        retriever = HybridRetriever(index_dir=self.index, use_semantic=False)
        query = "Does sample.service.retrieve call sample.backend.read?"
        baseline = retriever.search(query, top_k=5, rerank=False)
        ranked = retriever.search(query, top_k=5)
        self.assertEqual({hit["document_id"] for hit in baseline}, {hit["document_id"] for hit in ranked})
        self.assertEqual(ranked[0]["module_qualified_name"], "sample.service.retrieve")
        self.assertTrue(ranked[0]["evidence"]["rerank"]["explicit_source"])

    def test_cross_file_aliases_and_duplicate_names_reach_the_correct_documents(self):
        self.write("__init__.py", "from .east import clean as tidy\n")
        self.write("east.py", """
            def clean():
                return 'east'
            class Worker:
                def run(self):
                    return clean()
        """)
        self.write("west.py", """
            def clean():
                return 'west'
            class Worker:
                def run(self):
                    return clean()
        """)
        self.write("handlers.py", """
            from . import tidy
            from .east import Worker as EastWorker
            from . import west
            import sample.east
            import sample.west
            import sample.west as western

            def run():
                return tidy(), EastWorker.run, west.clean(), sample.east.clean(), sample.west.clean(), western.clean()
        """)
        self.build()
        self.assertEqual(self.targets("sample.east.Worker.run"), {"sample.east.clean"})
        self.assertEqual(self.targets("sample.west.Worker.run"), {"sample.west.clean"})
        self.assertEqual(self.targets("sample.handlers.run"), {"sample.east.clean", "sample.west.clean"})
        self.assertEqual(self.targets("sample.handlers", "IMPORTS"), {
            "sample", "sample.east", "sample.west",
        })
        retriever = HybridRetriever(use_semantic=False, index_dir=self.index)
        query = "What does sample.west.Worker.run do?"
        results = retriever.search(query, top_k=3, candidate_k=15)
        self.assertEqual(results[0]["module_qualified_name"], "sample.west.Worker.run")
        self.assertEqual(
            retriever.graph.search([results[0]["symbol_id"]], max_depth=1)[0]["file"], "west.py"
        )
        builder = ContextBuilder(self.index / "code_graph.json", self.index / "code_documents.json")
        context = builder.build(query, results)
        self.assertEqual(context["execution_flows"][0]["calls"][0]["target"], "sample.west.clean")
        self.assertIn("CALLS sample.west.clean (line 6) [module binding]", context["llm_context"])
        self.assertEqual(context["implementation_paths"][0]["path"], [
            "sample.west.Worker.run", "sample.west.clean",
        ])
        answer = LLMAnswerGenerator().generate(query, context)
        self.assertIn("sample.west.Worker.run", answer)
        self.assertIn("west.py:", answer)

    def test_ambiguous_dynamic_and_shadowed_calls_are_omitted(self):
        self.write("__init__.py", "")
        self.write("base.py", """
            def target():
                return 1

            class Base:
                def invoke(self):
                    return self.handle()

                def handle(self):
                    return 2

            class Child(Base):
                def handle(self):
                    return super().handle()
        """)
        self.write("caller.py", """
            from .base import target

            def repeated():
                return 1

            def repeated():
                return 2

            def dispatch(target, receiver):
                target()
                receiver.handle()
                repeated()
                getattr(receiver, 'handle')()

            def conditional(flag):
                if flag:
                    from .base import target
                return target()

            def property_call():
                return Descriptor.callback()

            def replace():
                global target
                target = lambda: None

            def call_rebound():
                return target()

            class Descriptor:
                @property
                def callback(self):
                    return target
        """)
        self.build()
        self.assertEqual(self.targets("sample.caller.dispatch"), set())
        self.assertEqual(self.targets("sample.caller.conditional"), set())
        self.assertEqual(self.targets("sample.caller.property_call"), set())
        self.assertEqual(self.targets("sample.caller.call_rebound"), set())
        self.assertEqual(self.targets("sample.base.Base.invoke"), set())
        self.assertEqual(self.targets("sample.base.Child.handle"), {"sample.base.Base.handle"})
        self.assertEqual(self.targets("sample.base.Child.handle", "INHERITS_METHOD"), {"sample.base.Base.handle"})
        self.assertEqual(self.targets("sample.caller", "IMPORTS"), {"sample.base"})

    def test_imported_base_and_declared_receiver_are_connected(self):
        self.write("__init__.py", "")
        self.write("base.py", """
            class Base:
                def handle(self):
                    return 1
        """)
        self.write("derived.py", """
            from sample.base import Base as Parent

            class Child(Parent):
                def call(self):
                    self.called = True
                    return self.handle()

            class Shadow(Parent):
                def __init__(self, replacement):
                    self.handle = replacement

                def call(self):
                    return self.handle()
        """)
        self.build()
        self.assertEqual(self.targets("sample.derived.Child", "INHERITS"), {"sample.base.Base"})
        self.assertEqual(self.targets("sample.derived.Child.call"), {"sample.base.Base.handle"})
        self.assertEqual(self.targets("sample.derived.Shadow.call"), set())
        receiver = next(edge for edge in self.edges if edge["type"] == "CALLS")
        self.assertEqual(receiver["resolution"], "declared_receiver")

    def test_ordinary_words_do_not_override_the_ranked_answer(self):
        self.write("commands.py", """
            class Command:
                def parse_options(self):
                    return dict()
            def command():
                return Command()
        """)
        self.build()
        builder = ContextBuilder(self.index / "code_graph.json", self.index / "code_documents.json")
        query = "How is the command parsed?"
        context = builder.build(query, [
            {"qualified_name": "Command.parse_options"},
            {"qualified_name": "command"},
        ])
        answer = LLMAnswerGenerator().generate(query, context)
        self.assertIn("commands.Command.parse_options", answer)
