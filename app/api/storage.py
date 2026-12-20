"""Catalog and index storage for a single API process."""

from contextlib import contextmanager
from datetime import datetime
import logging
import os
from pathlib import Path
import shutil
import stat
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from app.api.errors import ApiProblem
from app.api.schemas import (
    ACTIVE_JOB_STATUSES,
    IndexStats,
    JobRecord,
    Page,
    ProblemDetail,
    QueryHistoryRecord,
    RepositoryRecord,
    SavedAnswerRecord,
    UserRecord,
)


logger = logging.getLogger(__name__)


class StoredUser(UserRecord):
    password_hash: str | None = None


class CatalogState(BaseModel):
    users: dict[UUID, StoredUser] = Field(default_factory=dict)
    repositories: dict[UUID, RepositoryRecord] = Field(default_factory=dict)
    jobs: dict[UUID, JobRecord] = Field(default_factory=dict)
    query_history: dict[UUID, QueryHistoryRecord] = Field(default_factory=dict)
    saved_answers: dict[UUID, SavedAnswerRecord] = Field(default_factory=dict)


class Catalog(Protocol):
    def open(self): ...
    def health_check(self) -> bool: ...
    def recover_interrupted_jobs(self, finished_at: datetime, error: ProblemDetail) -> set[UUID]: ...
    def create_user(self, user: UserRecord, password_hash: str) -> UserRecord: ...
    def get_user_by_username(self, username: str) -> tuple[UserRecord, str | None] | None: ...
    def get_user(self, user_id: UUID) -> UserRecord: ...
    def create_repository(self, record: RepositoryRecord, max_repositories: int) -> RepositoryRecord: ...
    def list_repositories(self, offset: int, limit: int, owner_id: UUID | None = None) -> Page[RepositoryRecord]: ...
    def get_repository(self, repo_id: UUID) -> RepositoryRecord: ...
    def delete_repository(self, repo_id: UUID) -> UUID | None: ...
    def create_job(self, repo_id: UUID, job: JobRecord, history_limit: int) -> JobRecord: ...
    def get_job(self, job_id: UUID) -> JobRecord: ...
    def list_jobs(self, repo_id: UUID, offset: int, limit: int) -> Page[JobRecord]: ...
    def cancel_job(self, job_id: UUID, finished_at: datetime) -> tuple[JobRecord, bool]: ...
    def advance_job(self, job_id: UUID, stage: str, progress: int, started_at: datetime) -> JobRecord: ...
    def complete_job(
        self,
        job_id: UUID,
        finished_at: datetime,
        document_count: int,
        edge_count: int,
        stats: IndexStats | None = None,
    ) -> UUID | None: ...
    def fail_job(
        self,
        job_id: UUID,
        status: str,
        finished_at: datetime,
        error: ProblemDetail | None,
    ) -> None: ...
    def record_query(self, entry: QueryHistoryRecord) -> QueryHistoryRecord: ...
    def list_query_history(self, repo_id: UUID, offset: int, limit: int) -> Page[QueryHistoryRecord]: ...
    def get_query_history(self, query_id: UUID) -> QueryHistoryRecord: ...
    def delete_query_history(self, query_id: UUID) -> None: ...
    def create_saved_answer(self, record: SavedAnswerRecord) -> SavedAnswerRecord: ...
    def list_saved_answers(self, repo_id: UUID, offset: int, limit: int) -> Page[SavedAnswerRecord]: ...
    def get_saved_answer(self, answer_id: UUID) -> SavedAnswerRecord: ...
    def delete_saved_answer(self, answer_id: UUID) -> None: ...


class JsonCatalog:
    def __init__(self, directory: Path):
        self.directory = directory
        self.path = directory / "catalog.json"
        self._lock = RLock()

    @contextmanager
    def open(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        lock_path = self.directory / "catalog.lock"
        if lock_path.resolve() != lock_path or self.path.resolve() != self.path:
            raise OSError("Catalog paths must be local to the API data directory.")
        with lock_path.open("a+b") as lease:
            try:
                if os.name == "nt":
                    import msvcrt

                    lease.seek(0)
                    msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise RuntimeError("The API data directory is already in use.") from error
            self.save(self.read())
            yield self

    def health_check(self) -> bool:
        return self.path.parent.is_dir()

    def read(self):
        with self._lock:
            try:
                return CatalogState.model_validate_json(self.path.read_bytes())
            except FileNotFoundError:
                return CatalogState()

    def save(self, state):
        with self._lock:
            temporary_path = None
            try:
                with NamedTemporaryFile(dir=self.directory, delete=False) as temporary:
                    temporary_path = Path(temporary.name)
                    temporary.write(state.model_dump_json().encode("utf-8"))
                    temporary.flush()
                    os.fsync(temporary.fileno())
                temporary_path.replace(self.path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _find_repository(state: CatalogState, repo_id: UUID) -> RepositoryRecord:
        repository = state.repositories.get(repo_id)
        if repository is None:
            raise ApiProblem(404, "repository_not_found", "Repository was not found.")
        return repository

    @staticmethod
    def _find_job(state: CatalogState, job_id: UUID) -> JobRecord:
        job = state.jobs.get(job_id)
        if job is None:
            raise ApiProblem(404, "job_not_found", "Indexing job was not found.")
        return job

    def recover_interrupted_jobs(self, finished_at: datetime, error: ProblemDetail) -> set[UUID]:
        state = self.read()
        for job in state.jobs.values():
            if job.status in ACTIVE_JOB_STATUSES:
                job.status = "failed"
                job.stage = "interrupted"
                job.finished_at = finished_at
                job.error = error
        self.save(state)
        return {
            repo.active_index_job_id
            for repo in state.repositories.values()
            if repo.active_index_job_id is not None
        }

    def create_user(self, user: UserRecord, password_hash: str) -> UserRecord:
        state = self.read()
        if any(u.username.lower() == user.username.lower() for u in state.users.values()):
            raise ApiProblem(409, "duplicate_username", "Username is already registered.")
        if user.email and any(u.email and u.email.lower() == user.email.lower() for u in state.users.values()):
            raise ApiProblem(409, "duplicate_email", "Email is already registered.")
        state.users[user.id] = StoredUser(**user.model_dump(), password_hash=password_hash)
        self.save(state)
        return user

    def get_user_by_username(self, username: str) -> tuple[UserRecord, str | None] | None:
        state = self.read()
        for u in state.users.values():
            if u.username.lower() == username.lower():
                return UserRecord(**u.model_dump(exclude={"password_hash"})), u.password_hash
        return None

    def get_user(self, user_id: UUID) -> UserRecord:
        user = self.read().users.get(user_id)
        if user is None:
            raise ApiProblem(404, "user_not_found", "User was not found.")
        return UserRecord(**user.model_dump(exclude={"password_hash"}))

    def create_repository(self, record: RepositoryRecord, max_repositories: int) -> RepositoryRecord:
        state = self.read()
        if len(state.repositories) >= max_repositories:
            raise ApiProblem(409, "repository_limit", "The repository limit has been reached.")
        if any(repo.source == record.source for repo in state.repositories.values()):
            raise ApiProblem(409, "duplicate_repository", "This source is already registered.")
        state.repositories[record.id] = record
        self.save(state)
        return record

    def list_repositories(self, offset: int, limit: int, owner_id: UUID | None = None) -> Page[RepositoryRecord]:
        state = self.read()
        repos = state.repositories.values()
        if owner_id is not None:
            repos = [repo for repo in repos if repo.owner_id == owner_id]
        items = sorted(repos, key=lambda repo: repo.created_at, reverse=True)
        return Page[RepositoryRecord](
            items=items[offset:offset + limit],
            total=len(items),
            offset=offset,
            limit=limit,
        )

    def get_repository(self, repo_id: UUID) -> RepositoryRecord:
        return self._find_repository(self.read(), repo_id)

    def delete_repository(self, repo_id: UUID) -> UUID | None:
        state = self.read()
        repository = self._find_repository(state, repo_id)
        if any(job.repository_id == repo_id and job.status in ACTIVE_JOB_STATUSES for job in state.jobs.values()):
            raise ApiProblem(409, "job_active", "Wait for indexing to finish or cancel the active job.")
        state.jobs = {key: job for key, job in state.jobs.items() if job.repository_id != repo_id}
        state.query_history = {
            key: item for key, item in state.query_history.items() if item.repository_id != repo_id
        }
        state.saved_answers = {
            key: item for key, item in state.saved_answers.items() if item.repository_id != repo_id
        }
        del state.repositories[repo_id]
        self.save(state)
        return repository.active_index_job_id

    def create_job(self, repo_id: UUID, job: JobRecord, history_limit: int) -> JobRecord:
        state = self.read()
        repository = self._find_repository(state, repo_id)
        if repository.last_job_id and state.jobs[repository.last_job_id].status in ACTIVE_JOB_STATUSES:
            raise ApiProblem(409, "job_active", "This repository already has an active indexing job.")
        state.jobs[job.id] = job
        repository.last_job_id = job.id
        repository.updated_at = job.created_at
        history = sorted(
            (item for item in state.jobs.values() if item.repository_id == repo_id),
            key=lambda item: item.created_at,
            reverse=True,
        )
        for stale in history[history_limit:]:
            if stale.id != repository.active_index_job_id:
                del state.jobs[stale.id]
        self.save(state)
        return job

    def get_job(self, job_id: UUID) -> JobRecord:
        return self._find_job(self.read(), job_id)

    def list_jobs(self, repo_id: UUID, offset: int, limit: int) -> Page[JobRecord]:
        state = self.read()
        self._find_repository(state, repo_id)
        items = sorted(
            (job for job in state.jobs.values() if job.repository_id == repo_id),
            key=lambda job: job.created_at,
            reverse=True,
        )
        return Page[JobRecord](
            items=items[offset:offset + limit],
            total=len(items),
            offset=offset,
            limit=limit,
        )

    def cancel_job(self, job_id: UUID, finished_at: datetime) -> tuple[JobRecord, bool]:
        state = self.read()
        job = self._find_job(state, job_id)
        if job.status in {"cancelled", "cancelling"}:
            return job, False
        if job.status not in ACTIVE_JOB_STATUSES:
            raise ApiProblem(409, "job_finished", "The indexing job has already finished.")
        if job.status == "queued":
            job.status = job.stage = "cancelled"
            job.finished_at = finished_at
            self.save(state)
            return job, True
        job.status = job.stage = "cancelling"
        self.save(state)
        return job, False

    def advance_job(self, job_id: UUID, stage: str, progress: int, started_at: datetime) -> JobRecord:
        state = self.read()
        job = self._find_job(state, job_id)
        job.status = "running"
        job.stage = stage
        job.progress = progress
        if job.started_at is None:
            job.started_at = started_at
        self.save(state)
        return job

    def complete_job(
        self,
        job_id: UUID,
        finished_at: datetime,
        document_count: int,
        edge_count: int,
        stats: IndexStats | None = None,
    ) -> UUID | None:
        state = self.read()
        job = self._find_job(state, job_id)
        repository = self._find_repository(state, job.repository_id)
        previous = repository.active_index_job_id
        repository.active_index_job_id = job_id
        repository.updated_at = finished_at
        repository.document_count = document_count
        repository.edge_count = edge_count
        job.status = job.stage = "succeeded"
        job.progress = 100
        job.finished_at = finished_at
        job.stats = stats
        self.save(state)
        return previous

    def fail_job(
        self,
        job_id: UUID,
        status: str,
        finished_at: datetime,
        error: ProblemDetail | None,
    ) -> None:
        state = self.read()
        job = state.jobs.get(job_id)
        if job is None or job.status not in ACTIVE_JOB_STATUSES:
            return
        job.status = job.stage = status
        job.finished_at = finished_at
        job.error = error
        self.save(state)

    def record_query(self, entry: QueryHistoryRecord) -> QueryHistoryRecord:
        state = self.read()
        state.query_history[entry.id] = entry
        self.save(state)
        return entry

    def list_query_history(self, repo_id: UUID, offset: int, limit: int) -> Page[QueryHistoryRecord]:
        state = self.read()
        self._find_repository(state, repo_id)
        items = sorted(
            (item for item in state.query_history.values() if item.repository_id == repo_id),
            key=lambda item: item.created_at,
            reverse=True,
        )
        return Page[QueryHistoryRecord](
            items=items[offset:offset + limit],
            total=len(items),
            offset=offset,
            limit=limit,
        )

    def get_query_history(self, query_id: UUID) -> QueryHistoryRecord:
        item = self.read().query_history.get(query_id)
        if item is None:
            raise ApiProblem(404, "query_not_found", "Query history entry was not found.")
        return item

    def delete_query_history(self, query_id: UUID) -> None:
        state = self.read()
        if query_id not in state.query_history:
            raise ApiProblem(404, "query_not_found", "Query history entry was not found.")
        del state.query_history[query_id]
        self.save(state)

    def create_saved_answer(self, record: SavedAnswerRecord) -> SavedAnswerRecord:
        state = self.read()
        self._find_repository(state, record.repository_id)
        if record.index_job_id is not None:
            job = state.jobs.get(record.index_job_id)
            if job is None or job.repository_id != record.repository_id:
                raise ApiProblem(404, "job_not_found", "Indexing job was not found for this repository.")
        if record.query_history_id is not None:
            history = state.query_history.get(record.query_history_id)
            if history is None or history.repository_id != record.repository_id:
                raise ApiProblem(404, "query_not_found", "Query history entry was not found for this repository.")
        state.saved_answers[record.id] = record
        self.save(state)
        return record

    def list_saved_answers(self, repo_id: UUID, offset: int, limit: int) -> Page[SavedAnswerRecord]:
        state = self.read()
        self._find_repository(state, repo_id)
        items = sorted(
            (item for item in state.saved_answers.values() if item.repository_id == repo_id),
            key=lambda item: item.created_at,
            reverse=True,
        )
        return Page[SavedAnswerRecord](
            items=items[offset:offset + limit],
            total=len(items),
            offset=offset,
            limit=limit,
        )

    def get_saved_answer(self, answer_id: UUID) -> SavedAnswerRecord:
        item = self.read().saved_answers.get(answer_id)
        if item is None:
            raise ApiProblem(404, "saved_answer_not_found", "Saved answer was not found.")
        return item

    def delete_saved_answer(self, answer_id: UUID) -> None:
        state = self.read()
        if answer_id not in state.saved_answers:
            raise ApiProblem(404, "saved_answer_not_found", "Saved answer was not found.")
        del state.saved_answers[answer_id]
        self.save(state)


class IndexFiles:
    def __init__(self, root: Path):
        self.work = root / "work"
        self.indexes = root / "indexes"
        for directory in (self.work, self.indexes):
            if directory.resolve() != directory:
                raise OSError("Managed directories must be local to the API data directory.")
            directory.mkdir(parents=True, exist_ok=True)

    def workspace(self, job_id: UUID):
        return self.work / str(job_id)

    def index(self, job_id: UUID):
        return self.indexes / str(job_id)

    def publish(self, job_id: UUID):
        (self.workspace(job_id) / "index").rename(self.index(job_id))

    def discard(self, target: Path):
        if target.parent not in (self.work, self.indexes) or target.resolve() != target:
            logger.error("Skipping cleanup of an unsafe managed path")
            return
        def clear_readonly(operation, filename, error):
            path = Path(filename)
            if (
                os.name != "nt" or not isinstance(error, PermissionError)
                or not path.is_relative_to(target) or path.resolve() != path
            ):
                raise error
            path.chmod(stat.S_IREAD | stat.S_IWRITE)
            operation(filename)

        try:
            shutil.rmtree(target, onexc=clear_readonly)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Managed artifacts could not be removed for %s", target.name)

    def recover(self, active_indexes: set[UUID]):
        for directory in (self.work, self.indexes):
            for target in directory.iterdir():
                try:
                    job_id = UUID(target.name)
                except ValueError:
                    continue
                if directory == self.work or job_id not in active_indexes:
                    self.discard(target)
