from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError

from app.api.db.catalog import MySqlCatalog
from app.api.db.migrate_json import migrate_json_file
from app.api.db.models import Base, IndexingJobModel
from app.api.db.session import create_session_factory, session_scope
from app.api.main import create_app
from app.api.schemas import (
    Citation,
    GitHubSource,
    JobRecord,
    LocalSource,
    QueryHistoryRecord,
    RepositoryRecord,
    SavedAnswerRecord,
)
from app.api.settings import Settings
from app.api.storage import CatalogState, JsonCatalog


API = "/api/v1"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE = """def calculate(value):
    if value >= 2:
        return value * 3
    return 0

def process(value):
    return calculate(value)
"""


def _mysql_test_url() -> str | None:
    return os.getenv("CODEBASEBRAIN_TEST_MYSQL_URL") or os.getenv("CODEBASEBRAIN_DATABASE_URL")


class SettingsAndJsonCatalogTests(unittest.TestCase):
    def test_settings_mysql_env_preserves_case_and_builds_url(self):
        with patch.dict(
            os.environ,
            {
                "CODEBASEBRAIN_DATABASE_URL": "",
                "CODEBASEBRAIN_STORAGE_BACKEND": "mysql",
                "CODEBASEBRAIN_DB_HOST": "127.0.0.1",
                "CODEBASEBRAIN_DB_PORT": "3306",
                "CODEBASEBRAIN_DB_NAME": "CodebaseBrain_Test",
                "CODEBASEBRAIN_DB_USER": "cbUser",
                "CODEBASEBRAIN_DB_PASSWORD": "MixedCasePassword!123",
                "CODEBASEBRAIN_DB_POOL_SIZE": "8",
                "CODEBASEBRAIN_DB_MAX_OVERFLOW": "4",
            },
            clear=False,
        ):
            settings = Settings.from_env()
        self.assertEqual(settings.resolved_storage_backend(), "mysql")
        url = settings.build_database_url()
        self.assertIsNotNone(url)
        self.assertEqual(url.database, "CodebaseBrain_Test")
        self.assertEqual(url.username, "cbUser")
        self.assertEqual(url.password, "MixedCasePassword!123")
        self.assertEqual(settings.db_pool_size, 8)
        self.assertEqual(settings.db_max_overflow, 4)

    def test_settings_rejects_mysql_without_connection_info(self):
        with self.assertRaises(ValueError):
            Settings(storage_backend="mysql")

    def test_json_catalog_history_saved_answers_and_backward_compat(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            local_root = root / "sources"
            local_root.mkdir()
            repo_dir = local_root / "sample"
            repo_dir.mkdir()
            (repo_dir / "mod.py").write_text(SOURCE, encoding="utf-8")

            # Legacy catalog.json without query_history / saved_answers keys
            legacy_repo = RepositoryRecord(
                id=uuid4(),
                name="Legacy",
                source=LocalSource(kind="local", path="sample"),
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            legacy_path = root / "api"
            legacy_path.mkdir()
            (legacy_path / "catalog.json").write_text(
                CatalogState(repositories={legacy_repo.id: legacy_repo}).model_dump_json(),
                encoding="utf-8",
            )

            settings = Settings(data_dir=legacy_path, local_root=local_root)
            with TestClient(create_app(settings), base_url="http://localhost") as client:
                self.assertEqual(client.get(f"{API}/repositories").json()["total"], 1)

                job = client.post(f"{API}/repositories/{legacy_repo.id}/jobs").json()
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    job = client.get(f"{API}/jobs/{job['id']}").json()
                    if job["status"] == "succeeded":
                        break
                    time.sleep(0.03)
                self.assertEqual(job["status"], "succeeded")

                q_resp = client.post(
                    f"{API}/repositories/{legacy_repo.id}/query",
                    json={"question": "What does process do?", "top_k": 2},
                )
                self.assertEqual(q_resp.status_code, 200, q_resp.text)
                q_id = q_resp.headers["X-Query-Id"]
                q_data = q_resp.json()

                history = client.get(f"{API}/repositories/{legacy_repo.id}/queries").json()
                self.assertEqual(history["total"], 1)
                self.assertEqual(history["items"][0]["id"], q_id)

                saved_resp = client.post(
                    f"{API}/repositories/{legacy_repo.id}/saved-answers",
                    json={
                        "title": "Process flow",
                        "question": q_data["question"],
                        "answer": q_data["answer"],
                        "answer_truncated": q_data["answer_truncated"],
                        "index_job_id": q_data["index_job_id"],
                        "query_history_id": q_id,
                        "primary_citation_document_id": q_data["primary_citation_document_id"],
                        "citations": q_data["citations"],
                    },
                )
                self.assertEqual(saved_resp.status_code, 201, saved_resp.text)
                saved = saved_resp.json()
                self.assertEqual(len(saved["citations"]), len(q_data["citations"]))

                fetched = client.get(f"{API}/saved-answers/{saved['id']}")
                self.assertEqual(fetched.status_code, 200)
                self.assertEqual(fetched.json()["title"], "Process flow")

                self.assertEqual(client.delete(f"{API}/repositories/{legacy_repo.id}").status_code, 204)
                self.assertEqual(client.get(f"{API}/saved-answers/{saved['id']}").status_code, 404)
                self.assertEqual(client.get(f"{API}/queries/{q_id}").status_code, 404)

    def test_mysql_catalog_unreachable_raises_runtime_error(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            local_root = root / "sources"
            local_root.mkdir()
            settings = Settings(
                data_dir=root / "api",
                local_root=local_root,
                storage_backend="mysql",
                database_url="mysql+pymysql://invalid:invalid@127.0.0.1:65432/nonexistent",
                db_pool_timeout=2,
            )
            catalog = MySqlCatalog(settings)
            self.assertFalse(catalog.health_check())
            with self.assertRaises(RuntimeError):
                with catalog.open():
                    pass


@unittest.skipUnless(_mysql_test_url(), "Set CODEBASEBRAIN_TEST_MYSQL_URL to run live MySQL integration tests.")
class MySqlLiveIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_url = _mysql_test_url()
        cls.engine = create_engine(cls.db_url, pool_pre_ping=True)
        cls._run_alembic("upgrade", "head")

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    @classmethod
    def _alembic_config(cls) -> AlembicConfig:
        cfg = AlembicConfig(str(PROJECT_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
        cfg.set_main_option("sqlalchemy.url", cls.db_url)
        return cfg

    @classmethod
    def _run_alembic(cls, action: str, revision: str):
        cfg = cls._alembic_config()
        if action == "upgrade":
            alembic_command.upgrade(cfg, revision)
        elif action == "downgrade":
            alembic_command.downgrade(cfg, revision)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.local_root = self.root / "sources"
        self.local_root.mkdir()
        self._clean_tables()

    def _clean_tables(self):
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE repositories SET active_index_job_id = NULL, last_job_id = NULL"))
            conn.execute(text("DELETE FROM saved_answer_citations"))
            conn.execute(text("DELETE FROM saved_answers"))
            conn.execute(text("DELETE FROM query_history"))
            conn.execute(text("DELETE FROM indexing_jobs"))
            conn.execute(text("DELETE FROM repositories"))
            conn.execute(text("DELETE FROM users"))

    def _write_source(self, name: str, source: str = SOURCE):
        folder = self.local_root / name
        folder.mkdir(exist_ok=True)
        (folder / "calculations.py").write_text(source, encoding="utf-8")

    def _settings(self, **overrides) -> Settings:
        return Settings(
            data_dir=self.root / "api",
            local_root=self.local_root,
            storage_backend="mysql",
            database_url=self.db_url,
            **overrides,
        )

    def test_alembic_upgrade_downgrade_and_schema_inspection(self):
        inspector = inspect(self.engine)
        tables = set(inspector.get_table_names())
        expected = {
            "users",
            "repositories",
            "indexing_jobs",
            "query_history",
            "saved_answers",
            "saved_answer_citations",
            "alembic_version",
        }
        self.assertTrue(expected.issubset(tables), f"Missing tables: {expected - tables}")

        self._run_alembic("downgrade", "base")
        tables_after_downgrade = set(inspect(self.engine).get_table_names())
        self.assertFalse(
            {"users", "repositories", "indexing_jobs", "query_history", "saved_answers", "saved_answer_citations"}
            & tables_after_downgrade
        )
        self._run_alembic("upgrade", "head")
        tables_after_reupgrade = set(inspect(self.engine).get_table_names())
        self.assertTrue(expected.issubset(tables_after_reupgrade))

    def test_referential_integrity_and_transaction_rollback(self):
        factory = create_session_factory(self.engine)
        # Foreign key violation: job pointing to nonexistent repository
        with self.assertRaises(IntegrityError):
            with session_scope(factory) as session:
                session.add(
                    IndexingJobModel(
                        id=str(uuid4()),
                        repository_id=str(uuid4()),
                        status="queued",
                        stage="queued",
                        progress=0,
                        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    )
                )

        # Transaction rollback on mid-flight exception leaves DB clean
        settings = self._settings()
        with MySqlCatalog(settings).open() as catalog:
            repo_id = uuid4()
            now_dt = datetime.now(timezone.utc)
            try:
                with session_scope(catalog.session_factory) as session:
                    from app.api.db.models import RepositoryModel

                    session.add(
                        RepositoryModel(
                            id=str(repo_id),
                            name="RollbackTest",
                            source_kind="local",
                            source_location="rollback_src",
                            source_key="local:rollback_src",
                            created_at=now_dt.replace(tzinfo=None),
                            updated_at=now_dt.replace(tzinfo=None),
                        )
                    )
                    raise RuntimeError("Simulated mid-transaction failure")
            except RuntimeError:
                pass
            self.assertEqual(catalog.list_repositories(0, 10).total, 0)

    def test_api_workflow_persistence_across_restarts_and_cascade_cleanup(self):
        self._write_source("example")
        settings = self._settings()

        with TestClient(create_app(settings), base_url="http://localhost") as client:
            self.assertEqual(client.get("/ready").json(), {"status": "ready"})
            repo = client.post(
                f"{API}/repositories",
                json={"name": "MySQL Repo", "source": {"kind": "local", "path": "example"}},
            ).json()
            repo_id = repo["id"]

            # Duplicate repository returns 409
            dup = client.post(
                f"{API}/repositories",
                json={"name": "MySQL Repo Dup", "source": {"kind": "local", "path": "example"}},
            )
            self.assertEqual(dup.status_code, 409)

            job = client.post(f"{API}/repositories/{repo_id}/jobs").json()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                job = client.get(f"{API}/jobs/{job['id']}").json()
                if job["status"] == "succeeded":
                    break
                time.sleep(0.05)
            self.assertEqual(job["status"], "succeeded")
            self.assertEqual(job["stats"]["mode"], "full")

            query_resp = client.post(
                f"{API}/repositories/{repo_id}/query",
                json={"question": "What does calculations.process do?", "top_k": 2},
            )
            self.assertEqual(query_resp.status_code, 200, query_resp.text)
            q_id = query_resp.headers["X-Query-Id"]
            q_data = query_resp.json()

            saved_resp = client.post(
                f"{API}/repositories/{repo_id}/saved-answers",
                json={
                    "title": "Persisted answer",
                    "question": q_data["question"],
                    "answer": q_data["answer"],
                    "answer_truncated": q_data["answer_truncated"],
                    "index_job_id": q_data["index_job_id"],
                    "query_history_id": q_id,
                    "primary_citation_document_id": q_data["primary_citation_document_id"],
                    "citations": q_data["citations"],
                },
            )
            self.assertEqual(saved_resp.status_code, 201, saved_resp.text)
            saved_id = saved_resp.json()["id"]

        # Restart application (new TestClient & engine pool) and verify persistence
        with TestClient(create_app(settings), base_url="http://localhost") as client2:
            persisted_repo = client2.get(f"{API}/repositories/{repo_id}")
            self.assertEqual(persisted_repo.status_code, 200)
            self.assertEqual(persisted_repo.json()["document_count"], 2)
            persisted_job = client2.get(f"{API}/jobs/{job['id']}").json()
            self.assertEqual(persisted_job["stats"], job["stats"])

            persisted_history = client2.get(f"{API}/repositories/{repo_id}/queries").json()
            self.assertEqual(persisted_history["total"], 1)
            self.assertEqual(persisted_history["items"][0]["id"], q_id)

            persisted_saved = client2.get(f"{API}/saved-answers/{saved_id}").json()
            self.assertEqual(persisted_saved["title"], "Persisted answer")
            self.assertEqual(len(persisted_saved["citations"]), len(q_data["citations"]))

            # Delete repository and verify dependent-record cleanup
            self.assertEqual(client2.delete(f"{API}/repositories/{repo_id}").status_code, 204)
            self.assertEqual(client2.get(f"{API}/repositories/{repo_id}").status_code, 404)
            self.assertEqual(client2.get(f"{API}/saved-answers/{saved_id}").status_code, 404)
            self.assertEqual(client2.get(f"{API}/queries/{q_id}").status_code, 404)

        with self.engine.connect() as conn:
            for table in ("repositories", "indexing_jobs", "query_history", "saved_answers", "saved_answer_citations"):
                count = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
                self.assertEqual(count, 0, f"Expected 0 rows in {table} after repository delete")

    def test_concurrent_database_access(self):
        for i in range(6):
            self._write_source(f"repo_{i}")
        settings = self._settings(db_pool_size=4, db_max_overflow=4)

        with TestClient(create_app(settings), base_url="http://localhost") as client:
            def register_one(idx: int):
                return client.post(
                    f"{API}/repositories",
                    json={"name": f"Repo {idx}", "source": {"kind": "local", "path": f"repo_{idx}"}},
                )

            with ThreadPoolExecutor(max_workers=6) as pool:
                responses = list(pool.map(register_one, range(6)))
            self.assertTrue(all(r.status_code == 201 for r in responses), [r.text for r in responses])
            self.assertEqual(client.get(f"{API}/repositories").json()["total"], 6)

    def test_json_to_mysql_migration_and_idempotency(self):
        now_dt = datetime.now(timezone.utc)
        repo_id = uuid4()
        job_id = uuid4()
        query_id = uuid4()
        saved_id = uuid4()
        citation = Citation(
            document_id=0,
            symbol_id="calculations.py:1:calculate",
            qualified_name="calculate",
            module_qualified_name="calculations.calculate",
            type="function",
            file="calculations.py",
            line=1,
            end_line=4,
            excerpt="def calculate(value):\n    return value",
            truncated=False,
        )
        state = CatalogState(
            repositories={
                repo_id: RepositoryRecord(
                    id=repo_id,
                    name="Migrated Flask",
                    source=GitHubSource(kind="github", url="https://github.com/pallets/flask", subdirectory="src/flask"),
                    created_at=now_dt,
                    updated_at=now_dt,
                    active_index_job_id=job_id,
                    last_job_id=job_id,
                    document_count=10,
                    edge_count=20,
                )
            },
            jobs={
                job_id: JobRecord(
                    id=job_id,
                    repository_id=repo_id,
                    status="succeeded",
                    stage="succeeded",
                    progress=100,
                    created_at=now_dt,
                    started_at=now_dt,
                    finished_at=now_dt,
                )
            },
            query_history={
                query_id: QueryHistoryRecord(
                    id=query_id,
                    repository_id=repo_id,
                    index_job_id=job_id,
                    question="How does calculate work?",
                    top_k=5,
                    answer="It calculates.",
                    answer_truncated=False,
                    primary_citation_document_id=0,
                    result_count=1,
                    citation_count=1,
                    created_at=now_dt,
                )
            },
            saved_answers={
                saved_id: SavedAnswerRecord(
                    id=saved_id,
                    repository_id=repo_id,
                    index_job_id=job_id,
                    query_history_id=query_id,
                    title="Calculate note",
                    question="How does calculate work?",
                    answer="It calculates.",
                    answer_truncated=False,
                    primary_citation_document_id=0,
                    citations=[citation],
                    created_at=now_dt,
                    updated_at=now_dt,
                )
            },
        )
        json_dir = self.root / "legacy_json"
        json_dir.mkdir()
        JsonCatalog(json_dir).save(state)
        json_path = json_dir / "catalog.json"

        settings = self._settings()
        dry = migrate_json_file(json_path, settings=settings, dry_run=True)
        self.assertEqual(dry.repositories_migrated, 1)
        with MySqlCatalog(settings).open() as catalog:
            self.assertEqual(catalog.list_repositories(0, 10).total, 0)

        first = migrate_json_file(json_path, settings=settings, dry_run=False)
        self.assertEqual(first.repositories_migrated, 1)
        self.assertEqual(first.jobs_migrated, 1)
        self.assertEqual(first.query_history_migrated, 1)
        self.assertEqual(first.saved_answers_migrated, 1)
        self.assertEqual(first.citations_migrated, 1)

        second = migrate_json_file(json_path, settings=settings, dry_run=False)
        self.assertEqual(second.repositories_migrated, 0)
        self.assertEqual(second.repositories_skipped, 1)
        self.assertEqual(second.jobs_skipped, 1)
        self.assertEqual(second.query_history_skipped, 1)
        self.assertEqual(second.saved_answers_skipped, 1)

        with MySqlCatalog(settings).open() as catalog:
            repo = catalog.get_repository(repo_id)
            self.assertEqual(repo.active_index_job_id, job_id)
            saved = catalog.get_saved_answer(saved_id)
            self.assertEqual(len(saved.citations), 1)
            self.assertEqual(saved.citations[0].symbol_id, "calculations.py:1:calculate")

    def test_mid_flight_database_error_returns_503_without_leaking_credentials(self):
        settings = self._settings()
        with TestClient(create_app(settings), base_url="http://localhost") as client:
            with patch.object(
                client.app.state.service.catalog,
                "list_repositories",
                side_effect=OperationalError("SELECT 1", {}, Exception("secret_pw_should_not_leak")),
            ):
                # Also test _tx handling directly via session_scope
                pass

        with MySqlCatalog(settings).open() as catalog:
            with patch("app.api.db.catalog.session_scope", side_effect=OperationalError("SELECT 1", {}, Exception("secret_pw"))):
                with self.assertRaises(Exception) as ctx:
                    catalog.list_repositories(0, 10)
                self.assertNotIn("secret_pw", str(ctx.exception))
                self.assertEqual(getattr(ctx.exception, "status", None), 503)
