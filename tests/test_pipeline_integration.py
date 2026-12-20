from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.context_builder import ContextBuilder
from app.hybrid_retriever import HybridRetriever
from app.index_repository import build_index
from app.llm_answer_generator import LLMAnswerGenerator
from app.main import run_pipeline
from app.semantic_retriever import SemanticRetriever


DISPATCH_QUERY = "How does Flask dispatch an incoming HTTP request?"


class PipelineTests(unittest.TestCase):
    def test_bundled_index_answers_dispatch_without_model_or_source_checkout(self):
        retriever = HybridRetriever(use_semantic=False)
        builder = ContextBuilder(source_root=None)
        results = retriever.search(DISPATCH_QUERY, candidate_k=20)
        context = builder.build(DISPATCH_QUERY, results)
        answer = LLMAnswerGenerator().generate(DISPATCH_QUERY, context)
        self.assertIn("Flask.full_dispatch_request", answer)
        self.assertIn("dispatch_request()", answer)
        self.assertIn("handle_user_exception()", answer)
        self.assertIn("finalize_request()", answer)

        flow = next(
            flow for flow in context["execution_flows"]
            if flow["root"] == "Flask.full_dispatch_request"
        )
        self.assertTrue(all(item["line"] >= flow["line"] for item in flow["control_flow"]))
        self.assertIn("Flask.dispatch_request", {edge["target"] for edge in flow["calls"]})
        bounded = builder.build(DISPATCH_QUERY, results, max_results=1)
        for field in ("results", "documents", "execution_flows", "path_results"):
            self.assertLessEqual(len(bounded[field]), 1)

    def test_provider_receives_one_grounded_prompt_and_falls_back_on_failure(self):
        builder = ContextBuilder(source_root=None)
        result = {"qualified_name": "Flask.full_dispatch_request"}
        context = builder.build(DISPATCH_QUERY, [result])
        provider = Mock()
        provider.generate.return_value = " Provider answer "
        generator = LLMAnswerGenerator(provider)
        self.assertEqual(generator.generate(DISPATCH_QUERY, context), "Provider answer")
        provider.generate.assert_called_once()
        prompt, = provider.generate.call_args.args
        self.assertIn(DISPATCH_QUERY, prompt)
        self.assertIn("def full_dispatch_request", prompt)

        provider.generate.side_effect = RuntimeError("private provider response")
        with self.assertLogs("app.llm_answer_generator", level="WARNING") as logs:
            answer = generator.generate(DISPATCH_QUERY, context)
        self.assertNotIn("private provider response", str(logs.output))
        self.assertIn("Flask.full_dispatch_request", answer)

    def test_cli_pipeline_routes_to_the_mock_provider(self):
        output = StringIO()
        with redirect_stdout(output):
            run_pipeline(DISPATCH_QUERY, "mock", use_semantic=False)
        self.assertIn("mock LLM", output.getvalue())
        self.assertNotIn("def full_dispatch_request", output.getvalue())

    def test_unknown_lexical_query_returns_no_evidence(self):
        retriever = HybridRetriever(use_semantic=False)
        self.assertEqual(retriever.search("zzzxxyqk"), [])

    def test_context_uses_the_selected_document_when_names_collide(self):
        with tempfile.TemporaryDirectory() as temporary:
            index_dir = Path(temporary)
            documents = [
                {"id": 0, "qualified_name": "run", "file": "first.py", "line": 10,
                 "text": "def run():\n    return first()"},
                {"id": 1, "qualified_name": "run", "file": "second.py", "line": 20,
                 "text": "def run():\n    return second()"},
            ]
            path = index_dir / "code_documents.json"
            path.write_text(json.dumps(documents), encoding="utf-8")
            builder = ContextBuilder(index_dir / "graph.json", path, source_root=None)
            context = builder.build("What does run do?", [{"document_id": 0, "qualified_name": "run"}])
        flow = context["execution_flows"][0]
        self.assertEqual(flow["file"], "first.py")
        self.assertIn("CALL first (line 11)", flow["formatted_control_flow"])
        self.assertIn("RETURN first()", flow["formatted_control_flow"])


class IndexTests(unittest.TestCase):
    def test_clean_build_resolves_inherited_calls_and_answers_from_new_index(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_dir = root / "source"
            source_dir.mkdir()
            (source_dir / "handlers.py").write_text(
                "class Base:\n"
                "    def handle(self):\n"
                "        return 42\n\n"
                "class Service(Base):\n"
                "    def public_handler(self, enabled):\n"
                "        if enabled:\n"
                "            return self.handle()\n"
                "        return None\n",
                encoding="utf-8",
            )
            index_dir = root / "index"
            document_count, _ = build_index(source_dir, index_dir)
            self.assertEqual(document_count, 4)
            calls = json.loads((index_dir / "resolved_calls.json").read_text(encoding="utf-8"))
            self.assertIn(
                {"source": "Service.public_handler", "target": "Base.handle",
                 "type": "CALLS", "line": 8},
                calls,
            )
            with self.assertRaises(FileExistsError):
                build_index(source_dir, index_dir)
            output = StringIO()
            with redirect_stdout(output):
                run_pipeline("Service.public_handler", use_semantic=False, index_dir=index_dir)
            self.assertIn("Service.public_handler", output.getvalue())
            self.assertIn("IF enabled", output.getvalue())
            self.assertIn("RETURN self.handle()", output.getvalue())

    def test_invalid_source_leaves_no_published_index(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "invalid.py").write_text("def invalid(:", encoding="utf-8")
            target = root / "index"
            with self.assertRaises(SyntaxError):
                build_index(root, target)
            self.assertFalse(target.exists())

    def test_semantic_cache_rebuilds_on_reorder_or_corruption(self):
        model = Mock()
        model.get_embedding_dimension.return_value = 2
        model.encode.return_value = np.eye(2, dtype=np.float32)
        sentence_transformers = SimpleNamespace(SentenceTransformer=Mock(return_value=model))
        documents = [
            {"id": i, "qualified_name": name, "name": name, "type": "function",
             "file": "example.py", "line": i + 1, "text": f"def {name}(): pass"}
            for i, name in enumerate(("first", "second"))
        ]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "code_documents.json"
            path.write_text(json.dumps(documents), encoding="utf-8")
            with patch.dict("sys.modules", {"sentence_transformers": sentence_transformers}):
                SemanticRetriever(path)
                SemanticRetriever(path)
                self.assertEqual(model.encode.call_count, 1)
                path.write_text(json.dumps(documents[::-1]), encoding="utf-8")
                SemanticRetriever(path)
                self.assertEqual(model.encode.call_count, 2)
                path.with_suffix(".embeddings.npz").write_bytes(b"invalid cache")
                SemanticRetriever(path)
                self.assertEqual(model.encode.call_count, 3)
