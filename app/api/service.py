from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import secrets
from threading import BoundedSemaphore, Event, RLock
import time
from uuid import UUID, uuid4

from app.api.auth import create_access_token, decode_access_token, hash_password, verify_password
from app.api.engine import EngineIndex, index_snapshot
from app.api.errors import ApiProblem, JobCancelled
from app.api.ingestion import Ingestion, JobBudget, PythonDiagnostics
from app.api.schemas import (
    IndexStats,
    JobRecord,
    ProblemDetail,
    QueryHistoryRecord,
    QueryResponse,
    RepositoryRecord,
    SavedAnswerCreate,
    SavedAnswerRecord,
    TokenResponse,
    UserLogin,
    UserRecord,
    UserRegister,
)
from app.api.settings import Settings
from app.api.storage import Catalog, IndexFiles
from app.impact_analysis import ImpactIndex


logger = logging.getLogger(__name__)
JOB_HISTORY_LIMIT = 20
INDEX_CACHE_SIZE = 4


def now():
    return datetime.now(timezone.utc)


class RepositoryService:
    def __init__(self, settings: Settings, catalog: Catalog, files: IndexFiles):
        self.settings = settings
        self.catalog = catalog
        self.files = files
        self.ingestion = Ingestion(settings)
        self.lock = RLock()
        self.events: dict[UUID, Event] = {}
        self.cache: OrderedDict[UUID, EngineIndex] = OrderedDict()
        self.impact_cache: OrderedDict[UUID, ImpactIndex] = OrderedDict()
        self.query_slots = BoundedSemaphore(settings.workers * 2)
        self._auth_secret = settings.auth_secret or secrets.token_hex(32)
        self.recover()
        self.pool = ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="index")

    def health_check(self) -> bool:
        return self.catalog.health_check()

    def recover(self):
        active_indexes = self.catalog.recover_interrupted_jobs(
            now(),
            ProblemDetail(code="job_interrupted", message="The API stopped during indexing."),
        )
        self.files.recover(active_indexes)

    def close(self):
        with self.lock:
            for event in self.events.values():
                event.set()
        self.pool.shutdown(wait=True)

    def register_user(self, request: UserRegister) -> TokenResponse:
        with self.lock:
            user = UserRecord(
                id=uuid4(),
                username=request.username,
                email=request.email,
                display_name=request.display_name,
                is_active=True,
                created_at=now(),
            )
            created = self.catalog.create_user(user, hash_password(request.password))
            token = create_access_token(
                created.id, created.username, self._auth_secret, self.settings.auth_token_ttl_seconds,
            )
            return TokenResponse(access_token=token, user=created)

    def login_user(self, request: UserLogin) -> TokenResponse:
        with self.lock:
            found = self.catalog.get_user_by_username(request.username)
            if found is None:
                raise ApiProblem(401, "invalid_credentials", "Invalid username or password.")
            user, stored_hash = found
            if not user.is_active or not verify_password(request.password, stored_hash):
                raise ApiProblem(401, "invalid_credentials", "Invalid username or password.")
            token = create_access_token(
                user.id, user.username, self._auth_secret, self.settings.auth_token_ttl_seconds,
            )
            return TokenResponse(access_token=token, user=user)

    def authenticate_token(self, token: str) -> UserRecord:
        user_id, _ = decode_access_token(token, self._auth_secret)
        user = self.catalog.get_user(user_id)
        if not user.is_active:
            raise ApiProblem(401, "inactive_user", "User account is inactive.")
        return user

    def _require_owned_repository(self, repo_id: UUID, owner_id: UUID | None) -> RepositoryRecord:
        repository = self.catalog.get_repository(repo_id)
        if owner_id is not None and repository.owner_id != owner_id:
            raise ApiProblem(403, "forbidden", "You do not have access to this repository.")
        return repository

    def register(self, request, owner_id: UUID | None = None):
        self.ingestion.validate(request.source)
        with self.lock:
            created_at = now()
            repository = RepositoryRecord(
                **request.model_dump(),
                id=uuid4(),
                owner_id=owner_id,
                created_at=created_at,
                updated_at=created_at,
            )
            return self.catalog.create_repository(repository, self.settings.max_repositories)

    def repositories(self, offset, limit, owner_id: UUID | None = None):
        with self.lock:
            return self.catalog.list_repositories(offset, limit, owner_id=owner_id)

    def repository(self, repo_id, owner_id: UUID | None = None):
        with self.lock:
            return self._require_owned_repository(repo_id, owner_id)

    def delete(self, repo_id, owner_id: UUID | None = None):
        with self.lock:
            self._require_owned_repository(repo_id, owner_id)
            active_index_id = self.catalog.delete_repository(repo_id)
            if active_index_id:
                self.cache.pop(active_index_id, None)
                self.impact_cache.pop(active_index_id, None)
                self.files.discard(self.files.index(active_index_id))

    def start_job(self, repo_id, owner_id: UUID | None = None, *, mode="incremental"):
        with self.lock:
            if len(self.events) >= self.settings.max_pending_jobs:
                raise ApiProblem(429, "job_queue_full", "The indexing queue is full. Try again later.")
            repository = self._require_owned_repository(repo_id, owner_id)
            job = JobRecord(id=uuid4(), repository_id=repo_id, created_at=now(), requested_mode=mode)
            created = self.catalog.create_job(repo_id, job, JOB_HISTORY_LIMIT)
            event = self.events[created.id] = Event()
            self.pool.submit(self.run_job, created, repository, event)
            return created

    def job(self, job_id, owner_id: UUID | None = None):
        with self.lock:
            job = self.catalog.get_job(job_id)
            if owner_id is not None:
                self._require_owned_repository(job.repository_id, owner_id)
            return job

    def jobs(self, repo_id, offset, limit, owner_id: UUID | None = None):
        with self.lock:
            self._require_owned_repository(repo_id, owner_id)
            return self.catalog.list_jobs(repo_id, offset, limit)

    def cancel(self, job_id, owner_id: UUID | None = None):
        with self.lock:
            if owner_id is not None:
                job_check = self.catalog.get_job(job_id)
                self._require_owned_repository(job_check.repository_id, owner_id)
            job, _ = self.catalog.cancel_job(job_id, now())
            if job_id in self.events:
                self.events[job_id].set()
            return job

    def advance(self, job_id, event, stage, progress):
        with self.lock:
            if event.is_set():
                raise JobCancelled()
            self.catalog.advance_job(job_id, stage, progress, now())

    def run_job(self, job, repository, event):
        job_id = job.id
        workspace = self.files.workspace(job_id)
        diagnostics = PythonDiagnostics()
        moved = False
        completed = False
        started = time.monotonic()
        try:
            self.advance(job_id, event, "snapshotting", 10)
            workspace.mkdir()
            active = repository.active_index_job_id
            budget = JobBudget(
                self.settings, workspace, event, started + self.settings.job_timeout, diagnostics,
                previous_index=self.files.index(active) if active is not None else None,
                full_rebuild=job.requested_mode == "full",
            )
            snapshot = self.ingestion.snapshot(repository.source, budget)
            self.advance(job_id, event, "indexing", 55)
            documents, edges, stats = index_snapshot(snapshot, budget)
            self.advance(job_id, event, "publishing", 95)
            with self.lock:
                budget.check()
                self.files.publish(job_id)
                moved = True
                stats["duration_seconds"] = round(time.monotonic() - started, 3)
                previous = self.catalog.complete_job(job_id, now(), documents, edges, IndexStats(**stats))
                completed = True
                if previous:
                    self.cache.pop(previous, None)
                    self.impact_cache.pop(previous, None)
                    self.files.discard(self.files.index(previous))
            logger.info("Indexing succeeded for job %s", job_id)
        except JobCancelled:
            self.finish_unsuccessful(job_id, event)
        except ApiProblem as error:
            counts = diagnostics.report()
            details = [{
                "location": ["Python files"],
                "message": ", ".join(f"{counts[key]} {key}" for key in ("discovered", "accepted", "excluded", "failed")),
            }]
            details.extend({
                "location": [path],
                "message": f"{outcome}: {reason.replace('_', ' ')}",
            } for outcome, path, reason in diagnostics.examples)
            self.finish_unsuccessful(
                job_id, event, ProblemDetail(code=error.code, message=error.message, details=details),
            )
        except Exception:
            logger.exception("Indexing failed for job %s", job_id)
            self.finish_unsuccessful(
                job_id,
                event,
                ProblemDetail(code="index_failed", message="Indexing could not complete."),
            )
        finally:
            logger.info("Python discovery for job %s: %s", job_id, json.dumps(diagnostics.report()))
            self.files.discard(workspace)
            with self.lock:
                if moved and not completed:
                    # A database failure during commit can leave its outcome unclear.
                    # Keep the candidate if we cannot confirm that it is inactive.
                    try:
                        if self.catalog.get_repository(repository.id).active_index_job_id != job_id:
                            self.files.discard(self.files.index(job_id))
                    except Exception:
                        logger.warning("Could not confirm publication state for %s", job_id)
                self.events.pop(job_id, None)

    def finish_unsuccessful(self, job_id, event, error=None):
        status = "cancelled" if event.is_set() else "failed"
        final_error = None if event.is_set() else error
        with self.lock:
            self.catalog.fail_job(job_id, status, now(), final_error)
        logger.info("Indexing job %s finished with status %s", job_id, status)

    def active_index(self, repo_id, owner_id: UUID | None = None):
        with self.lock:
            repository = self._require_owned_repository(repo_id, owner_id)
            job_id = repository.active_index_job_id
            if job_id is None:
                raise ApiProblem(409, "index_required", "Build an index for this repository first.")
            if job_id not in self.cache:
                try:
                    self.cache[job_id] = EngineIndex(self.files.index(job_id))
                except (OSError, ValueError, KeyError) as error:
                    raise ApiProblem(503, "index_unavailable", "The active index could not be loaded.") from error
            self.cache.move_to_end(job_id)
            if len(self.cache) > INDEX_CACHE_SIZE:
                self.cache.popitem(last=False)
            return job_id, self.cache[job_id]

    def impact_index(self, repo_id, owner_id, expected_job=None):
        with self.lock:
            repository = self._require_owned_repository(repo_id, owner_id)
            job = repository.active_index_job_id
            if job is None:
                raise ApiProblem(409, "index_required", "Build an index for this repository first.")
            if expected_job is not None and job != expected_job:
                raise ApiProblem(409, "index_changed", "The index changed. Reload impact analysis.")
            if job not in self.impact_cache:
                try:
                    self.impact_cache[job] = ImpactIndex(self.files.index(job))
                except (OSError, KeyError, ValueError) as error:
                    raise ApiProblem(503, "index_unavailable", "Impact data could not be loaded.") from error
            self.impact_cache.move_to_end(job)
            if len(self.impact_cache) > INDEX_CACHE_SIZE:
                self.impact_cache.popitem(last=False)
            return job, self.impact_cache[job]

    def query(self, repo_id, request, owner_id: UUID | None = None):
        if not self.query_slots.acquire(blocking=False):
            raise ApiProblem(429, "query_limit", "Too many queries are running. Try again later.")
        try:
            job_id, engine = self.active_index(repo_id, owner_id=owner_id)
            payload = engine.query(request)
            history = QueryHistoryRecord(
                id=uuid4(),
                repository_id=repo_id,
                index_job_id=job_id,
                question=payload["question"],
                top_k=request.top_k,
                answer=payload["answer"],
                answer_truncated=payload["answer_truncated"],
                primary_citation_document_id=payload["primary_citation_document_id"],
                result_count=len(payload["results"]),
                citation_count=len(payload["citations"]),
                created_at=now(),
            )
            with self.lock:
                if self._require_owned_repository(repo_id, owner_id).active_index_job_id != job_id:
                    raise ApiProblem(409, "index_changed", "The index changed. Ask the question again to refresh evidence.")
                self.catalog.record_query(history)
            return history.id, QueryResponse(
                repository_id=repo_id,
                index_job_id=job_id,
                **payload,
            )
        finally:
            self.query_slots.release()

    def verify_citations(self, repo_id, request, owner_id):
        with self.lock:
            active, engine = self.active_index(repo_id, owner_id)
            return {
                "active_index_job_id": active,
                "checks": [
                    {"document_id": citation.document_id,
                     "status": engine.verifier.validate(citation.model_dump()) if active == request.index_job_id
                     else "stale_snapshot"}
                    for citation in request.citations
                ],
            }

    def query_history(self, repo_id, offset, limit, owner_id: UUID | None = None):
        with self.lock:
            self._require_owned_repository(repo_id, owner_id)
            return self.catalog.list_query_history(repo_id, offset, limit)

    def get_query_history(self, query_id, owner_id: UUID | None = None):
        with self.lock:
            item = self.catalog.get_query_history(query_id)
            if owner_id is not None:
                self._require_owned_repository(item.repository_id, owner_id)
            return item

    def delete_query_history(self, query_id, owner_id: UUID | None = None):
        with self.lock:
            if owner_id is not None:
                item = self.catalog.get_query_history(query_id)
                self._require_owned_repository(item.repository_id, owner_id)
            self.catalog.delete_query_history(query_id)

    def save_answer(self, repo_id: UUID, request: SavedAnswerCreate, owner_id: UUID | None = None) -> SavedAnswerRecord:
        with self.lock:
            repository = self._require_owned_repository(repo_id, owner_id)
            if request.index_job_id is not None and request.index_job_id != repository.active_index_job_id:
                raise ApiProblem(409, "index_changed", "The index changed. Refresh the evidence before saving.")
            if request.citations or request.primary_citation_document_id is not None:
                if request.index_job_id is None:
                    raise ApiProblem(422, "citation_snapshot_required", "Citations require the active index snapshot ID.")
                _, engine = self.active_index(repo_id, owner_id)
                if any(engine.verifier.validate(citation.model_dump()) != "valid" for citation in request.citations):
                    raise ApiProblem(422, "invalid_citation", "A citation does not match the active index snapshot.")
                if (request.primary_citation_document_id is not None and
                        request.primary_citation_document_id not in {cite.document_id for cite in request.citations}):
                    raise ApiProblem(422, "invalid_citation", "The primary citation must be included in the citations.")
            timestamp = now()
            record = SavedAnswerRecord(
                id=uuid4(),
                repository_id=repo_id,
                index_job_id=request.index_job_id,
                query_history_id=request.query_history_id,
                title=request.title,
                question=request.question,
                answer=request.answer,
                answer_truncated=request.answer_truncated,
                primary_citation_document_id=request.primary_citation_document_id,
                citations=request.citations,
                created_at=timestamp,
                updated_at=timestamp,
            )
            return self.catalog.create_saved_answer(record)

    def saved_answers(self, repo_id, offset, limit, owner_id: UUID | None = None):
        with self.lock:
            self._require_owned_repository(repo_id, owner_id)
            return self.catalog.list_saved_answers(repo_id, offset, limit)

    def get_saved_answer(self, answer_id, owner_id: UUID | None = None):
        with self.lock:
            item = self.catalog.get_saved_answer(answer_id)
            if owner_id is not None:
                self._require_owned_repository(item.repository_id, owner_id)
            return item

    def delete_saved_answer(self, answer_id, owner_id: UUID | None = None):
        with self.lock:
            if owner_id is not None:
                item = self.catalog.get_saved_answer(answer_id)
                self._require_owned_repository(item.repository_id, owner_id)
            self.catalog.delete_saved_answer(answer_id)
