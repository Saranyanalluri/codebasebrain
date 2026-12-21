from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.engine import index_snapshot
from app.api.errors import ApiProblem
from app.api.ingestion import Ingestion, JobBudget, Snapshot
from app.api.main import create_app
from app.api.settings import Settings
from app.api.storage import IndexFiles, JsonCatalog
from app.index_repository import update_index


SOURCE = """def calculate(value):
    if value >= 2:
        return value * 3
    return 0

def process(value):
    return calculate(value)
"""
API = "/api/v1"


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.local_root = self.root / "sources"
        self.local_root.mkdir()
        self.write_source("example")

    def write_source(self, name, source=SOURCE):
        folder = self.local_root / name
        folder.mkdir(exist_ok=True)
        path = folder / "calculations.py"
        path.write_text(source, encoding="utf-8")
        return path

    def settings(self, **options):
        return Settings(
            data_dir=self.root / "api", local_root=self.local_root, **options,
        )

    def client(self, **options):
        return TestClient(create_app(self.settings(**options)), base_url="http://localhost")

    def register(self, client, name="example"):
        response = client.post(f"{API}/repositories", json={
            "name": name, "source": {"kind": "local", "path": name},
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def start(self, client, repo, mode=None):
        options = {"json": {"mode": mode}} if mode else {}
        response = client.post(f"{API}/repositories/{repo}/jobs", **options)
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.headers["location"], f"{API}/jobs/{response.json()['id']}")
        return response.json()["id"]

    def wait_for_job(self, client, job_id, expected_status="succeeded"):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            response = client.get(f"{API}/jobs/{job_id}")
            self.assertEqual(response.status_code, 200, response.text)
            job = response.json()
            if job["status"] in {"succeeded", "failed", "cancelled"}:
                self.assertEqual(job["status"], expected_status, job)
                return job
            time.sleep(0.03)
        self.fail(f"Indexing job did not finish: {job_id}")

    def test_complete_workflow_and_citation_integrity(self):
        with self.client() as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            self.assertEqual(client.get("/ready").json(), {"status": "ready"})
            openapi = client.get("/openapi.json").json()
            self.assertIn(f"{API}/repositories/{{repo_id}}/query", openapi["paths"])
            self.assertEqual(client.get("/docs").status_code, 200)
            repo = self.register(client)
            repo_url = f"{API}/repositories/{repo}"
            self.assertEqual(client.get(f"{API}/repositories").json()["total"], 1)
            self.assertIsNone(client.get(repo_url).json()["active_index_job_id"])
            response = client.post(f"{repo_url}/query", json={"question": "process"})
            self.assertEqual(response.json()["error"]["code"], "index_required")

            job = self.start(client, repo)
            self.assertEqual(self.wait_for_job(client, job)["progress"], 100)
            self.assertEqual(client.get(repo_url).json()["document_count"], 2)
            self.assertEqual(client.get(f"{repo_url}/jobs").json()["total"], 1)
            response = client.post(f"{repo_url}/query", json={
                "question": "What does calculations.process do?", "top_k": 2,
            })
            self.assertEqual(response.status_code, 200, response.text)
            query = response.json()
            self.assertEqual(query["index_job_id"], job)
            self.assertIn("RETURN calculate(value)", query["answer"])
            citation = query["citations"][0]
            self.assertEqual(query["primary_citation_document_id"], citation["document_id"])
            self.assertEqual(citation["module_qualified_name"], "calculations.process")
            self.assertEqual(citation["file"], "calculations.py")
            self.assertEqual(citation["line"], 6)
            self.assertEqual(citation["end_line"], 7)
            self.assertEqual(citation["excerpt"], "\n".join(SOURCE.splitlines()[5:7]))
            self.assertEqual(query["results"][0]["document_id"], citation["document_id"])
            self.assertIn("bm25", query["results"][0]["sources"])

            symbols = client.get(f"{repo_url}/symbols", params={"q": "process"}).json()
            self.assertEqual(symbols["total"], 1)
            self.assertEqual(symbols["items"][0]["symbol_id"], citation["symbol_id"])
            source_url = f"{repo_url}/symbols/{citation['document_id']}/source"
            self.assertEqual(client.get(source_url, params={"index_job_id": job}).json(), citation)
            self.assertEqual(client.get(source_url, params={"index_job_id": str(uuid4())}).status_code, 409)
            graph = client.get(f"{repo_url}/graph", params={"symbol_id": citation["symbol_id"]})
            self.assertEqual(graph.status_code, 200, graph.text)
            edge = graph.json()["edges"][0]
            self.assertEqual((edge["source"], edge["type"]), (citation["symbol_id"], "CALLS"))
            self.assertIn("calculate", edge["target"])

            self.assertEqual(client.delete(repo_url).status_code, 204)
            self.assertEqual(client.get(repo_url).status_code, 404)
            self.assertEqual(client.get(f"{API}/jobs/{job}").status_code, 404)
            self.assertTrue((self.local_root / "example/calculations.py").is_file())

    def test_citation_verification_rejects_fabricated_evidence_and_stale_snapshots(self):
        with self.client() as client:
            repo = self.register(client)
            base = f"{API}/repositories/{repo}"
            job = self.start(client, repo)
            self.wait_for_job(client, job)
            q = client.post(f"{base}/query", json={"question": "What does calculations.process return?"}).json()
            verified = q["claims"][0]["citations"][0]
            self.assertEqual((verified["line"], verified["end_line"]), (7, 7))
            self.assertEqual(verified["excerpt"].strip(), "return calculate(value)")
            citations = [verified, {**verified, "file": "made_up.py"}, {**verified, "line": 100, "end_line": 100},
                         {**verified, "qualified_name": "fake"}, {**verified, "excerpt": "    return False"},
                         {**verified, "document_id": 900}]
            check = client.post(f"{base}/citations/verify", json={"index_job_id": job, "citations": citations})
            self.assertEqual(check.status_code, 200, check.text)
            self.assertEqual([entry["status"] for entry in check.json()["checks"]],
                             ["valid", "file_mismatch", "citation_range", "symbol_mismatch", "excerpt_mismatch", "document_not_found"])
            save = {"question": q["question"], "answer": q["answer"], "index_job_id": job, "citations": [citations[4]]}
            self.assertEqual(client.post(f"{base}/saved-answers", json=save).json()["error"]["code"], "invalid_citation")
            self.assertEqual(client.post(f"{base}/saved-answers", json={**save, "citations": [verified]}).status_code, 201)
            newer_job = self.start(client, repo)
            self.wait_for_job(client, newer_job)
            stale = client.post(f"{base}/citations/verify", json={"index_job_id": job, "citations": [verified]}).json()
            self.assertEqual(stale["active_index_job_id"], newer_job)
            self.assertEqual(stale["checks"][0]["status"], "stale_snapshot")
            self.assertEqual(client.post(f"{base}/saved-answers", json=save).status_code, 409)

    def test_verified_graph_claim_partial_and_abstention(self):
        with self.client() as client:
            repo = self.register(client)
            url = f"{API}/repositories/{repo}/query"
            self.wait_for_job(client, self.start(client, repo))
            question = "Does calculations.process call calculations.calculate? Does calculations.calculate call calculations.process?"
            result = client.post(url, json={"question": question}).json()
            self.assertEqual(result["evidence_status"], "partial")
            self.assertEqual(len(result["claims"]), 1)
            claim = result["claims"][0]
            self.assertEqual((claim["kind"], claim["relationship"]["relation"], claim["relationship"]["line"]),
                             ("dependency", "CALLS", 7))
            self.assertEqual(result["unsupported"][0]["reason"], "dependency_unverified")
            refused = client.post(url, json={"question": "Does calculations.process always call calculations.calculate?"}).json()
            self.assertEqual(refused["evidence_status"], "abstained")
            self.assertEqual(refused["citations"], [])
            self.assertEqual(refused["claims"], [])

    def test_validation_missing_repositories_and_origin_protection(self):
        cases = [
            {"kind": "local", "path": "../outside"},
            {"kind": "local", "path": "example/../outside"},
            {"kind": "local", "path": "C:/outside"},
            {"kind": "local", "path": "example\\folder"},
            {"kind": "local", "path": "example/file:stream"},
            {"kind": "github", "url": "https://github.com.example.org/team/repo"},
            {"kind": "github", "url": "https://name@github.com/team/repo"},
            {"kind": "github", "url": "file:///tmp/repository"},
            {"kind": "github", "url": "https://github.com/team/repo?token=private"},
        ]
        with self.client(cors_origins=("http://localhost:5173",), max_request_bytes=256) as client:
            for source in cases:
                with self.subTest(source=source):
                    rejected = client.post(f"{API}/repositories", json={"name": "test", "source": source})
                    self.assertEqual(rejected.status_code, 422, rejected.text)
                    self.assertEqual(rejected.json()["error"]["code"], "validation_error")
                    self.assertNotIn("token=private", rejected.text)
            nonexistent = client.post(f"{API}/repositories", json={
                "name": "missing", "source": {"kind": "local", "path": "missing"},
            })
            self.assertEqual(nonexistent.status_code, 404)
            self.assertEqual(nonexistent.json()["error"]["code"], "source_not_found")
            self.assertEqual(client.get(f"{API}/repositories/{uuid4()}").status_code, 404)
            self.assertEqual(client.get(f"{API}/repositories/invalid").status_code, 422)
            self.assertEqual(client.get("/unknown").json()["error"]["code"], "route_not_found")
            self.assertEqual(client.get("/health", headers={"Host": "example.org"}).status_code, 400)
            self.assertEqual(client.post(f"{API}/repositories", json={},
                                         headers={"Origin": "https://example.org"}).status_code, 403)
            allowed = client.post(f"{API}/repositories", json={},
                                  headers={"Origin": "http://localhost:5173"})
            self.assertEqual(allowed.headers["access-control-allow-origin"], "http://localhost:5173")
            self.assertEqual(client.post(f"{API}/repositories", content="{}").status_code, 415)
            oversized = client.post(f"{API}/repositories", json={"name": "x" * 400})
            self.assertEqual(oversized.status_code, 413)
            repo = self.register(client)
            validation = client.post(f"{API}/repositories/{repo}/query", json={"question": " ", "top_k": 11})
            self.assertEqual(validation.status_code, 422)
            self.assertEqual(len(validation.json()["error"]["details"]), 2)
            self.assertEqual(client.get(f"{API}/repositories/{repo}/symbols", params={"limit": 101}).status_code, 422)

    def test_failed_rebuild_keeps_previous_index_and_persists_across_restart(self):
        with self.client() as client:
            repo = self.register(client)
            first = self.start(client, repo)
            self.wait_for_job(client, first)
            self.write_source("example", "def broken(:\n")
            failed = self.start(client, repo)
            job = self.wait_for_job(client, failed, "failed")
            self.assertEqual(job["error"]["code"], "invalid_python_source")
            self.assertIn("calculations.py at line 1", job["error"]["message"])
            self.assertIn(
                {"location": ["calculations.py"], "message": "failed: invalid python source"},
                job["error"]["details"],
            )
            self.assertNotIn(str(self.root), job["error"]["message"])
        with self.client() as client:
            repo_url = f"{API}/repositories/{repo}"
            record = client.get(repo_url).json()
            self.assertEqual(record["active_index_job_id"], first)
            self.assertEqual(record["last_job_id"], failed)
            self.assertEqual(client.post(f"{repo_url}/query", json={"question": "process"}).status_code, 200)
            self.assertEqual(client.post(f"{API}/jobs/{failed}/cancel").status_code, 409)

    def test_incremental_job_stats_and_stale_citations(self):
        with self.client() as client:
            repo = self.register(client)
            url = f"{API}/repositories/{repo}"
            self.assertEqual(client.post(f"{url}/jobs", json={"mode": "other"}).status_code, 422)
            first = self.start(client, repo)
            self.assertEqual(self.wait_for_job(client, first)["stats"]["mode"], "full")
            prior = client.post(f"{url}/query", json={"question": "Explain calculations.process"}).json()
            document = prior["citations"][0]["document_id"]
            self.write_source("example").unlink()
            update = self.start(client, repo, "incremental")
            job = self.wait_for_job(client, update)
            self.assertEqual(job["stats"]["deleted_files"], 1)
            self.assertEqual(job["stats"]["mode"], "incremental")
            self.assertEqual(client.get(f"{url}/symbols").json()["total"], 0)
            self.assertEqual(client.get(f"{url}/graph").json()["total_edges"], 0)
            self.assertEqual(client.post(f"{url}/query", json={"question": "process"}).json()["citations"], [])
            stale = client.get(f"{url}/symbols/{document}/source", params={"index_job_id": first})
            self.assertEqual(stale.json()["error"]["code"], "index_changed")
            self.write_source("example")
            full = self.wait_for_job(client, self.start(client, repo, "full"))
            self.assertEqual((full["requested_mode"], full["stats"]["mode"]), ("full", "full"))
        with self.client() as client:
            self.assertEqual(client.get(f"{API}/jobs/{update}").json()["stats"], job["stats"])

    def test_cancel_after_staging_preserves_active_index(self):
        staged = Event()
        resume = Event()

        def pause_after_staging(source, budget):
            result = index_snapshot(source, budget)
            staged.set()
            if not resume.wait(8):
                raise RuntimeError("The staged update was not released")
            return result

        with self.client() as client:
            repo = self.register(client)
            url = f"{API}/repositories/{repo}"
            first = self.start(client, repo)
            self.wait_for_job(client, first)
            self.write_source("example", "def replacement():\n    return 10\n")
            with patch("app.api.service.index_snapshot", side_effect=pause_after_staging):
                update = self.start(client, repo)
                try:
                    self.assertTrue(staged.wait(8))
                    self.assertEqual(client.get(url).json()["active_index_job_id"], first)
                    self.assertEqual(client.post(f"{url}/jobs", json={"mode": "full"}).status_code, 409)
                    self.assertEqual(client.post(f"{API}/jobs/{update}/cancel").status_code, 202)
                finally:
                    resume.set()
                self.wait_for_job(client, update, "cancelled")
            self.assertEqual(client.get(url).json()["active_index_job_id"], first)
            self.assertEqual(client.get(f"{url}/symbols", params={"q": "replacement"}).json()["total"], 0)
        with self.client() as client:
            self.assertEqual(client.get(url).json()["active_index_job_id"], first)

    def test_failed_catalog_publish_does_not_replace_active_files(self):
        with self.client() as client:
            repo = self.register(client)
            url = f"{API}/repositories/{repo}"
            first = self.start(client, repo)
            self.wait_for_job(client, first)
            self.write_source("example", "def replacement():\n    return 10\n")
            with patch.object(JsonCatalog, "complete_job", side_effect=ApiProblem(503, "catalog_write_failed", "Write failed.")):
                update = self.start(client, repo)
                failed = self.wait_for_job(client, update, "failed")
                self.assertEqual(failed["error"]["code"], "catalog_write_failed")
            self.assertEqual(client.get(url).json()["active_index_job_id"], first)
        indexes = self.settings().data_dir / "indexes"
        self.assertTrue((indexes / first / "code_documents.json").exists())
        self.assertFalse((indexes / update).exists())

    def test_concurrent_start_and_parallel_queries(self):
        started = Event()
        release = Event()

        def held_index(source, budget):
            started.set()
            if not release.wait(8):
                budget.check()
                raise RuntimeError("Test worker was not released.")
            return index_snapshot(source, budget)

        with patch("app.api.service.index_snapshot", side_effect=held_index), self.client() as client:
            repo = self.register(client)
            repo_url = f"{API}/repositories/{repo}"
            barrier = Barrier(2)

            def start_race():
                barrier.wait(timeout=5)
                return client.post(f"{repo_url}/jobs")

            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [pool.submit(start_race) for _ in range(2)]
                responses = [request.result(timeout=6) for request in requests]
                try:
                    self.assertCountEqual([response.status_code for response in responses], [202, 409])
                    job = next(response.json()["id"] for response in responses if response.status_code == 202)
                    self.assertTrue(started.wait(5))
                    progress = client.get(f"{API}/jobs/{job}").json()
                    self.assertEqual((progress["status"], progress["progress"]), ("running", 55))
                    self.assertEqual(client.delete(repo_url).status_code, 409)
                finally:
                    release.set()
                self.wait_for_job(client, job)
                queries = [
                    pool.submit(client.post, f"{repo_url}/query", json={"question": "calculations.process"})
                    for _ in range(2)
                ]
                answers = [query.result(timeout=5) for query in queries]
                self.assertEqual([response.status_code for response in answers], [200, 200])
                self.assertEqual(answers[0].json(), answers[1].json())

    def test_running_and_queued_cancellation_and_queue_limit(self):
        started = Event()

        def blocked_index(_source, budget):
            started.set()
            if not budget.cancelled.wait(8):
                raise RuntimeError("Cancellation did not arrive.")
            budget.check()

        self.write_source("second")
        self.write_source("third")
        with patch("app.api.service.index_snapshot", side_effect=blocked_index), self.client(
            workers=1, max_pending_jobs=2,
        ) as client:
            first, second, third = [self.register(client, name) for name in ("example", "second", "third")]
            running = self.start(client, first)
            self.assertTrue(started.wait(5))
            queued = self.start(client, second)
            self.assertEqual(client.get(f"{API}/jobs/{queued}").json()["status"], "queued")
            self.assertEqual(client.post(f"{API}/repositories/{third}/jobs").status_code, 429)
            self.assertEqual(client.post(f"{API}/jobs/{queued}/cancel").status_code, 202)
            self.wait_for_job(client, queued, "cancelled")
            self.assertEqual(client.post(f"{API}/jobs/{running}/cancel").status_code, 202)
            self.wait_for_job(client, running, "cancelled")
            self.assertIsNone(client.get(f"{API}/repositories/{first}").json()["active_index_job_id"])

    @unittest.skipUnless(shutil.which("git"), "Git is required for archive metadata")
    def test_git_archive_metadata_reports_rename_with_edits(self):
        workspace = self.root / "work"
        checkout = workspace / "remote"
        checkout.mkdir(parents=True)
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "-c", "core.autocrlf=false", "-C", str(checkout), *args], env=env, text=True,
            ).strip()

        git("init", "--initial-branch=main", "--template=")
        original = checkout / "original.py"
        original.write_text("def calculate():\n    return (\n" + "        100 +\n" * 30 + "        1\n    )\n", encoding="utf-8")
        git("add", "original.py")
        git("commit", "-m", "Initial file")
        before = git("rev-parse", "HEAD")
        previous = self.root / "previous"
        update_index(checkout, previous, revision=before)
        renamed = checkout / "renamed.py"
        git("mv", original.name, renamed.name)
        renamed.write_text(renamed.read_text(encoding="utf-8").replace("        1\n", "        2\n"), encoding="utf-8")
        git("add", "renamed.py")
        git("commit", "-m", "Rename and edit")
        archive = workspace / "source.tar"
        git("archive", "--format=tar", f"--output={archive}", "HEAD")
        budget = JobBudget(self.settings(), workspace, Event(), time.monotonic() + 20, previous_index=previous)
        snapshot = Snapshot(workspace / "source" / "remote", budget)
        Ingestion.copy_archive(archive, (), snapshot)
        Ingestion.git_metadata(archive, (), snapshot)
        metadata = json.loads((workspace / "git-metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata, {
            "revision": git("rev-parse", "HEAD"), "renames": [["original.py", "renamed.py"]],
            "changed_paths": ["original.py", "renamed.py"], "diff_available": True,
        })

    def test_impact_api_tracks_changes_and_rejects_stale_targets(self):
        with self.client() as client:
            repo = self.register(client)
            url = f"{API}/repositories/{repo}"
            self.assertEqual(client.get(f"{url}/impact/changes").status_code, 409)
            first = self.start(client, repo)
            self.wait_for_job(client, first)
            baseline = client.get(f"{url}/impact/changes").json()
            self.assertFalse(baseline["baseline_available"])
            symbol = client.get(f"{url}/symbols", params={"q": "calculate"}).json()["items"][0]
            impact = client.get(f"{url}/impact", params={"symbol_id": symbol["symbol_id"], "relation": "callers"}).json()
            self.assertEqual(impact["affected"][0]["classification"], "direct_caller")
            self.assertEqual(impact["affected"][0]["symbol"]["qualified_name"], "process")
            self.write_source("example", "def process(value):\n    return 0\n")
            current = self.start(client, repo)
            self.wait_for_job(client, current)
            response = client.get(f"{url}/impact/changes")
            self.assertEqual(response.status_code, 200, response.text)
            latest = response.json()
            deleted = next(change for change in latest["items"] if change["kind"] == "deleted")
            self.assertTrue(latest["baseline_available"])
            self.assertEqual(deleted["before"]["qualified_name"], "calculate")
            old = client.get(f"{url}/impact", params={"change_id": deleted["id"], "relation": "callers", "index_job_id": current})
            self.assertEqual(old.status_code, 200, old.text)
            self.assertEqual(old.json()["affected"][0]["snapshot"], "previous")
            self.assertEqual(client.get(f"{url}/impact", params={"change_id": deleted["id"], "index_job_id": first}).status_code, 409)
            self.assertEqual(client.get(f"{url}/impact", params={"change_id": 50}).status_code, 404)
            self.assertEqual(client.get(f"{url}/impact", params={"change_id": 0, "symbol_id": "both"}).status_code, 422)
            self.assertEqual(client.get(f"{url}/impact", params={"change_id": 0, "depth": 11}).status_code, 422)

    def test_public_github_adapter_and_selected_package(self):
        commands = []
        original_run = JobBudget.run

        def cloned(budget, command, *, env=None):
            if "clone" in command:
                commands.append(command)
                self.assertEqual(command[-2], "https://github.com/example/demo.git")
                self.assertIn("--no-checkout", command)
                self.assertIn("--no-recurse-submodules", command)
                self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
                return 0
            if "archive" in command:
                output = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--output="))
                with tarfile.open(output, "w") as archive:
                    for name in ("src/demo/__init__.py", "src/demo/engine.py", "excluded.py"):
                        data = SOURCE.encode()
                        entry = tarfile.TarInfo(name)
                        entry.size = len(data)
                        archive.addfile(entry, BytesIO(data))
                    symlink = tarfile.TarInfo("src/demo/skip.py")
                    symlink.type = tarfile.SYMTYPE
                    symlink.linkname = "../../excluded.py"
                    archive.addfile(symlink)
                return 0
            return original_run(budget, command, env=env)

        with patch.object(JobBudget, "run", cloned), self.client() as client:
            response = client.post(f"{API}/repositories", json={
                "name": "public", "source": {
                    "kind": "github", "url": "https://github.com/example/demo", "subdirectory": "src/demo",
                },
            })
            self.assertEqual(response.status_code, 201, response.text)
            repo = response.json()["id"]
            self.wait_for_job(client, self.start(client, repo))
            symbols = client.get(f"{API}/repositories/{repo}/symbols").json()["items"]
            self.assertEqual({item["file"] for item in symbols}, {"__init__.py", "engine.py"})
            self.assertEqual(len(commands), 1)

    def test_file_limits_and_disabled_github(self):
        with self.client(max_file_bytes=24, github_enabled=False) as client:
            repo = self.register(client)
            error = self.wait_for_job(client, self.start(client, repo), "failed")["error"]
            self.assertEqual(error["code"], "file_size_limit")
            self.assertIn(
                {"location": ["calculations.py"], "message": "failed: file size limit"},
                error["details"],
            )
            response = client.post(f"{API}/repositories", json={
                "name": "remote", "source": {"kind": "github", "url": "https://github.com/example/demo"},
            })
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"]["code"], "github_disabled")

    def test_catalog_excludes_second_owner_and_releases_on_close(self):
        path = self.settings().data_dir
        with JsonCatalog(path).open():
            with self.assertRaises(RuntimeError), JsonCatalog(path).open():
                pass
        with JsonCatalog(path).open() as catalog:
            self.assertEqual(catalog.read().repositories, {})

    def test_managed_cleanup_handles_read_only_files(self):
        files = IndexFiles(self.settings().data_dir)
        workspace = files.workspace(uuid4())
        workspace.mkdir()
        packed = workspace / "pack"
        packed.write_text("fixture", encoding="utf-8")
        packed.chmod(stat.S_IREAD)
        files.discard(workspace)
        self.assertFalse(workspace.exists())

    def test_archive_rejects_source_outside_snapshot(self):
        archive_path = self.root / "fixture.tar"
        with tarfile.open(archive_path, "w") as archive:
            data = SOURCE.encode()
            entry = tarfile.TarInfo("../outside.py")
            entry.size = len(data)
            archive.addfile(entry, BytesIO(data))
        budget = JobBudget(self.settings(), self.root, Event(), time.monotonic() + 5)
        snapshot = Snapshot(self.root / "snapshot", budget)
        with self.assertRaises(ApiProblem) as error:
            Ingestion.copy_archive(archive_path, (), snapshot)
        self.assertEqual(error.exception.code, "unsafe_archive_path")
        self.assertFalse(snapshot.root.exists())

    def test_uppercase_github_repo_and_nested_packages_use_the_selected_root(self):
        archive_path = self.root / "nested.tar"
        with tarfile.open(archive_path, "w") as archive:
            for path, source in {
                "gnm/prediction/process.py": "from gnm.shape.model import shape\ndef predict():\n    return shape()\n",
                "gnm/shape/model.py": "def shape():\n    return 42\n",
                ".hidden/ignored.py": "this is never parsed",
            }.items():
                data = source.encode()
                entry = tarfile.TarInfo(path)
                entry.size = len(data)
                archive.addfile(entry, BytesIO(data))

        def register(client, prefix):
            response = client.post(f"{API}/repositories", json={
                "name": "Nested Python",
                "source": {"kind": "github", "url": "https://github.com/example/GNM", "subdirectory": prefix},
            })
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["source"]["url"], "https://github.com/example/GNM.git")
            return response.json()["id"]

        with patch.object(Ingestion, "clone_archive", return_value=archive_path), self.client() as client:
            bad = register(client, "src/flask")
            error = self.wait_for_job(client, self.start(client, bad), "failed")["error"]
            self.assertEqual(error["code"], "subdirectory_not_found")
            self.assertIn("src/flask", error["message"])
            self.assertIn("3 discovered, 0 accepted, 3 excluded, 0 failed", error["details"][0]["message"])
            self.assertIn(
                {"location": ["gnm/prediction/process.py"], "message": "excluded: outside subdirectory"},
                error["details"],
            )

            repo = register(client, None)
            self.wait_for_job(client, self.start(client, repo))
            base = f"{API}/repositories/{repo}"
            symbols = client.get(f"{base}/symbols").json()["items"]
            self.assertEqual({symbol["file"] for symbol in symbols}, {
                "gnm/prediction/process.py", "gnm/shape/model.py",
            })
            answer = client.post(f"{base}/query", json={"question": "Explain gnm.prediction.process.predict"}).json()
            self.assertEqual(answer["citations"][0]["file"], "gnm/prediction/process.py")
            graph = client.get(f"{base}/graph", params={"symbol_id": answer["citations"][0]["symbol_id"]}).json()
            self.assertTrue(any(edge["type"] == "CALLS" and "gnm/shape/model.py" in edge["target"]
                                for edge in graph["edges"]))

    def test_git_child_does_not_inherit_application_secrets(self):
        budget = JobBudget(self.settings(), self.root, Event(), time.monotonic() + 10)
        with patch("app.api.ingestion.shutil.which", return_value="git"), patch.dict(os.environ, {
            "CODEBASEBRAIN_AUTH_SECRET": "test-only",
            "CODEBASEBRAIN_DATABASE_URL": "test-only",
            "MYSQL_ROOT_PASSWORD": "test-only",
            "GIT_TRACE": "test-only",
            "HTTPS_PROXY": "http://localhost:1234",
        }):
            command, env = Ingestion.git_context(budget)
        self.assertFalse({"CODEBASEBRAIN_AUTH_SECRET", "CODEBASEBRAIN_DATABASE_URL", "MYSQL_ROOT_PASSWORD", "GIT_TRACE"} & env.keys())
        self.assertEqual(env["HTTPS_PROXY"], "http://localhost:1234")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn("http.followRedirects=false", command)

    def test_running_subprocess_obeys_job_deadline(self):
        budget = JobBudget(self.settings(), self.root, Event(), time.monotonic() + 1)
        started = time.monotonic()
        with self.assertRaises(ApiProblem) as error:
            budget.run([sys.executable, "-c", "import time; time.sleep(20)"])
        self.assertEqual(error.exception.code, "job_timeout")
        self.assertLess(time.monotonic() - started, 8)
