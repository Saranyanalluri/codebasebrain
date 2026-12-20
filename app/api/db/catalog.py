"""MySQL-backed catalog implementation using SQLAlchemy ORM."""

from contextlib import contextmanager
from datetime import datetime, timezone
import logging
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import joinedload, selectinload

from app.api.db.models import (
    IndexingJobModel,
    QueryHistoryModel,
    RepositoryModel,
    SavedAnswerCitationModel,
    SavedAnswerModel,
    UserModel,
)
from app.api.db.session import create_db_engine, create_session_factory, session_scope
from app.api.errors import ApiProblem
from app.api.schemas import (
    ACTIVE_JOB_STATUSES,
    Citation,
    ErrorDetail,
    GitHubSource,
    IndexStats,
    JobRecord,
    LocalSource,
    Page,
    ProblemDetail,
    QueryHistoryRecord,
    RepositoryRecord,
    SavedAnswerRecord,
    UserRecord,
)
from app.api.settings import Settings


logger = logging.getLogger(__name__)


def _to_db_dt(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _from_db_dt(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def source_key_for(source: LocalSource | GitHubSource) -> str:
    if isinstance(source, LocalSource):
        return f"local:{source.path}"
    subdir = source.subdirectory or ""
    return f"github:{source.url}#{subdir}"


def _source_from_row(row: RepositoryModel) -> LocalSource | GitHubSource:
    if row.source_kind == "local":
        return LocalSource(kind="local", path=row.source_location)
    return GitHubSource(kind="github", url=row.source_location, subdirectory=row.source_subdirectory)


def _user_from_row(row: UserModel) -> UserRecord:
    return UserRecord(
        id=UUID(row.id),
        username=row.username,
        email=row.email,
        display_name=row.display_name,
        is_active=row.is_active,
        created_at=_from_db_dt(row.created_at),
    )


def _repo_from_row(row: RepositoryModel) -> RepositoryRecord:
    return RepositoryRecord(
        id=UUID(row.id),
        owner_id=UUID(row.owner_id) if row.owner_id else None,
        name=row.name,
        source=_source_from_row(row),
        created_at=_from_db_dt(row.created_at),
        updated_at=_from_db_dt(row.updated_at),
        active_index_job_id=UUID(row.active_index_job_id) if row.active_index_job_id else None,
        last_job_id=UUID(row.last_job_id) if row.last_job_id else None,
        document_count=row.document_count,
        edge_count=row.edge_count,
    )


def _job_from_row(row: IndexingJobModel) -> JobRecord:
    error = None
    if row.error_code is not None:
        details = [ErrorDetail(**item) for item in (row.error_details_json or [])]
        error = ProblemDetail(
            code=row.error_code,
            message=row.error_message or "",
            details=details,
        )
    return JobRecord(
        id=UUID(row.id),
        repository_id=UUID(row.repository_id),
        status=row.status,
        stage=row.stage,
        progress=row.progress,
        created_at=_from_db_dt(row.created_at),
        started_at=_from_db_dt(row.started_at),
        finished_at=_from_db_dt(row.finished_at),
        error=error,
        requested_mode=row.requested_mode,
        stats=row.stats_json,
    )


def _history_from_row(row: QueryHistoryModel) -> QueryHistoryRecord:
    return QueryHistoryRecord(
        id=UUID(row.id),
        repository_id=UUID(row.repository_id),
        index_job_id=UUID(row.index_job_id) if row.index_job_id else None,
        question=row.question,
        top_k=row.top_k,
        answer=row.answer,
        answer_truncated=row.answer_truncated,
        primary_citation_document_id=row.primary_citation_document_id,
        result_count=row.result_count,
        citation_count=row.citation_count,
        created_at=_from_db_dt(row.created_at),
    )


def _citation_from_row(row: SavedAnswerCitationModel) -> Citation:
    return Citation(
        document_id=row.document_id,
        symbol_id=row.symbol_id,
        qualified_name=row.qualified_name,
        module_qualified_name=row.module_qualified_name,
        type=row.symbol_type,
        file=row.file_path,
        line=row.start_line,
        end_line=row.end_line,
        excerpt=row.excerpt,
        truncated=row.truncated,
    )


def _saved_answer_from_row(row: SavedAnswerModel) -> SavedAnswerRecord:
    return SavedAnswerRecord(
        id=UUID(row.id),
        repository_id=UUID(row.repository_id),
        index_job_id=UUID(row.index_job_id) if row.index_job_id else None,
        query_history_id=UUID(row.query_history_id) if row.query_history_id else None,
        title=row.title,
        question=row.question,
        answer=row.answer,
        answer_truncated=row.answer_truncated,
        primary_citation_document_id=row.primary_citation_document_id,
        citations=[_citation_from_row(item) for item in row.citations],
        created_at=_from_db_dt(row.created_at),
        updated_at=_from_db_dt(row.updated_at),
    )


class MySqlCatalog:
    """Relational catalog backed by MySQL Community Edition via SQLAlchemy."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.engine = None
        self.session_factory = None

    @contextmanager
    def open(self):
        self.engine = create_db_engine(self.settings)
        self.session_factory = create_session_factory(self.engine)
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            yield self
        except OperationalError as error:
            logger.error("Could not connect to MySQL database: %s", type(error).__name__)
            raise RuntimeError("MySQL database connection failed.") from error
        finally:
            if self.engine is not None:
                self.engine.dispose()
                self.engine = None
                self.session_factory = None

    def _require_session_factory(self):
        if self.session_factory is None:
            raise ApiProblem(503, "database_unavailable", "The database connection pool is not initialized.")
        return self.session_factory

    @contextmanager
    def _tx(self):
        factory = self._require_session_factory()
        try:
            with session_scope(factory) as session:
                yield session
        except ApiProblem:
            raise
        except OperationalError as error:
            logger.error("Database operational failure: %s", type(error).__name__)
            raise ApiProblem(503, "database_unavailable", "The database is temporarily unavailable.") from error
        except SQLAlchemyError as error:
            logger.error("Database query failure: %s", type(error).__name__)
            raise ApiProblem(500, "database_error", "A database error occurred.") from error

    def health_check(self) -> bool:
        if self.engine is None:
            return False
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except SQLAlchemyError:
            return False

    def recover_interrupted_jobs(self, finished_at: datetime, error: ProblemDetail) -> set[UUID]:
        with self._tx() as session:
            details_json = [item.model_dump() for item in error.details] if error.details else None
            session.execute(
                update(IndexingJobModel)
                .where(IndexingJobModel.status.in_(tuple(ACTIVE_JOB_STATUSES)))
                .values(
                    status="failed",
                    stage="interrupted",
                    finished_at=_to_db_dt(finished_at),
                    error_code=error.code,
                    error_message=error.message,
                    error_details_json=details_json,
                )
            )
            active_ids = session.scalars(
                select(RepositoryModel.active_index_job_id).where(RepositoryModel.active_index_job_id.is_not(None))
            ).all()
            return {UUID(job_id) for job_id in active_ids if job_id}

    def create_user(self, user: UserRecord, password_hash: str) -> UserRecord:
        with self._tx() as session:
            existing = session.scalar(select(UserModel.id).where(UserModel.username == user.username))
            if existing is not None:
                raise ApiProblem(409, "duplicate_username", "Username is already registered.")
            if user.email:
                existing_email = session.scalar(select(UserModel.id).where(UserModel.email == user.email))
                if existing_email is not None:
                    raise ApiProblem(409, "duplicate_email", "Email is already registered.")
            ts = _to_db_dt(user.created_at)
            row = UserModel(
                id=str(user.id),
                username=user.username,
                email=user.email,
                display_name=user.display_name,
                password_hash=password_hash,
                is_active=user.is_active,
                created_at=ts,
                updated_at=ts,
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError as exc:
                raise ApiProblem(409, "duplicate_username", "Username or email is already registered.") from exc
            return _user_from_row(row)

    def get_user_by_username(self, username: str) -> tuple[UserRecord, str | None] | None:
        with self._tx() as session:
            row = session.scalar(select(UserModel).where(UserModel.username == username))
            if row is None:
                return None
            return _user_from_row(row), row.password_hash

    def get_user(self, user_id: UUID) -> UserRecord:
        with self._tx() as session:
            row = session.get(UserModel, str(user_id))
            if row is None:
                raise ApiProblem(404, "user_not_found", "User was not found.")
            return _user_from_row(row)

    def create_repository(self, record: RepositoryRecord, max_repositories: int) -> RepositoryRecord:
        with self._tx() as session:
            total = session.scalar(select(func.count()).select_from(RepositoryModel)) or 0
            if total >= max_repositories:
                raise ApiProblem(409, "repository_limit", "The repository limit has been reached.")
            key = source_key_for(record.source)
            existing = session.scalar(
                select(RepositoryModel.id).where(RepositoryModel.source_key == key)
            )
            if existing is not None:
                raise ApiProblem(409, "duplicate_repository", "This source is already registered.")
            source_location = (
                record.source.path if isinstance(record.source, LocalSource) else record.source.url
            )
            source_subdir = None if isinstance(record.source, LocalSource) else record.source.subdirectory
            row = RepositoryModel(
                id=str(record.id),
                owner_id=str(record.owner_id) if record.owner_id else None,
                name=record.name,
                source_kind=record.source.kind,
                source_location=source_location,
                source_subdirectory=source_subdir,
                source_key=key,
                active_index_job_id=str(record.active_index_job_id) if record.active_index_job_id else None,
                last_job_id=str(record.last_job_id) if record.last_job_id else None,
                document_count=record.document_count,
                edge_count=record.edge_count,
                created_at=_to_db_dt(record.created_at),
                updated_at=_to_db_dt(record.updated_at),
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError as exc:
                raise ApiProblem(409, "duplicate_repository", "This source is already registered.") from exc
            return _repo_from_row(row)

    def list_repositories(self, offset: int, limit: int, owner_id: UUID | None = None) -> Page[RepositoryRecord]:
        with self._tx() as session:
            count_stmt = select(func.count()).select_from(RepositoryModel)
            stmt = select(RepositoryModel)
            if owner_id is not None:
                count_stmt = count_stmt.where(RepositoryModel.owner_id == str(owner_id))
                stmt = stmt.where(RepositoryModel.owner_id == str(owner_id))
            total = session.scalar(count_stmt) or 0
            rows = session.scalars(
                stmt.order_by(RepositoryModel.created_at.desc()).offset(offset).limit(limit)
            ).all()
            return Page[RepositoryRecord](
                items=[_repo_from_row(row) for row in rows],
                total=total,
                offset=offset,
                limit=limit,
            )

    def get_repository(self, repo_id: UUID) -> RepositoryRecord:
        with self._tx() as session:
            row = session.get(RepositoryModel, str(repo_id))
            if row is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            return _repo_from_row(row)

    def delete_repository(self, repo_id: UUID) -> UUID | None:
        with self._tx() as session:
            row = session.scalar(
                select(RepositoryModel)
                .where(RepositoryModel.id == str(repo_id))
                .with_for_update()
            )
            if row is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            active_job = session.scalar(
                select(IndexingJobModel.id)
                .where(
                    IndexingJobModel.repository_id == str(repo_id),
                    IndexingJobModel.status.in_(tuple(ACTIVE_JOB_STATUSES)),
                )
                .limit(1)
            )
            if active_job is not None:
                raise ApiProblem(409, "job_active", "Wait for indexing to finish or cancel the active job.")
            active_index_id = UUID(row.active_index_job_id) if row.active_index_job_id else None
            row.active_index_job_id = None
            row.last_job_id = None
            session.flush()
            session.delete(row)
            return active_index_id

    def create_job(self, repo_id: UUID, job: JobRecord, history_limit: int) -> JobRecord:
        with self._tx() as session:
            repo = session.scalar(
                select(RepositoryModel)
                .where(RepositoryModel.id == str(repo_id))
                .with_for_update()
            )
            if repo is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            if repo.last_job_id is not None:
                last_status = session.scalar(
                    select(IndexingJobModel.status).where(IndexingJobModel.id == repo.last_job_id)
                )
                if last_status in ACTIVE_JOB_STATUSES:
                    raise ApiProblem(409, "job_active", "This repository already has an active indexing job.")
            job_row = IndexingJobModel(
                id=str(job.id),
                repository_id=str(repo_id),
                status=job.status,
                stage=job.stage,
                progress=job.progress,
                created_at=_to_db_dt(job.created_at),
                started_at=_to_db_dt(job.started_at),
                finished_at=_to_db_dt(job.finished_at),
                requested_mode=job.requested_mode,
            )
            session.add(job_row)
            session.flush()
            repo.last_job_id = str(job.id)
            repo.updated_at = _to_db_dt(job.created_at)

            # Prune stale jobs beyond history_limit while preserving active_index_job_id.
            keep_ids = session.scalars(
                select(IndexingJobModel.id)
                .where(IndexingJobModel.repository_id == str(repo_id))
                .order_by(IndexingJobModel.created_at.desc())
                .limit(history_limit)
            ).all()
            if keep_ids:
                stale_query = select(IndexingJobModel).where(
                    IndexingJobModel.repository_id == str(repo_id),
                    IndexingJobModel.id.not_in(keep_ids),
                )
                if repo.active_index_job_id is not None:
                    stale_query = stale_query.where(IndexingJobModel.id != repo.active_index_job_id)
                for stale in session.scalars(stale_query).all():
                    session.delete(stale)

            return _job_from_row(job_row)

    def get_job(self, job_id: UUID) -> JobRecord:
        with self._tx() as session:
            row = session.get(IndexingJobModel, str(job_id))
            if row is None:
                raise ApiProblem(404, "job_not_found", "Indexing job was not found.")
            return _job_from_row(row)

    def list_jobs(self, repo_id: UUID, offset: int, limit: int) -> Page[JobRecord]:
        with self._tx() as session:
            if session.get(RepositoryModel, str(repo_id)) is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            total = session.scalar(
                select(func.count())
                .select_from(IndexingJobModel)
                .where(IndexingJobModel.repository_id == str(repo_id))
            ) or 0
            rows = session.scalars(
                select(IndexingJobModel)
                .where(IndexingJobModel.repository_id == str(repo_id))
                .order_by(IndexingJobModel.created_at.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            return Page[JobRecord](
                items=[_job_from_row(row) for row in rows],
                total=total,
                offset=offset,
                limit=limit,
            )

    def cancel_job(self, job_id: UUID, finished_at: datetime) -> tuple[JobRecord, bool]:
        with self._tx() as session:
            row = session.scalar(
                select(IndexingJobModel)
                .where(IndexingJobModel.id == str(job_id))
                .with_for_update()
            )
            if row is None:
                raise ApiProblem(404, "job_not_found", "Indexing job was not found.")
            if row.status in {"cancelled", "cancelling"}:
                return _job_from_row(row), False
            if row.status not in ACTIVE_JOB_STATUSES:
                raise ApiProblem(409, "job_finished", "The indexing job has already finished.")
            if row.status == "queued":
                row.status = "cancelled"
                row.stage = "cancelled"
                row.finished_at = _to_db_dt(finished_at)
                return _job_from_row(row), True
            row.status = "cancelling"
            row.stage = "cancelling"
            return _job_from_row(row), False

    def advance_job(self, job_id: UUID, stage: str, progress: int, started_at: datetime) -> JobRecord:
        with self._tx() as session:
            row = session.scalar(
                select(IndexingJobModel)
                .where(IndexingJobModel.id == str(job_id))
                .with_for_update()
            )
            if row is None:
                raise ApiProblem(404, "job_not_found", "Indexing job was not found.")
            row.status = "running"
            row.stage = stage
            row.progress = progress
            if row.started_at is None:
                row.started_at = _to_db_dt(started_at)
            return _job_from_row(row)

    def complete_job(
        self,
        job_id: UUID,
        finished_at: datetime,
        document_count: int,
        edge_count: int,
        stats: IndexStats | None = None,
    ) -> UUID | None:
        with self._tx() as session:
            row = session.scalar(
                select(IndexingJobModel)
                .where(IndexingJobModel.id == str(job_id))
                .with_for_update()
            )
            if row is None:
                raise ApiProblem(404, "job_not_found", "Indexing job was not found.")
            repo = session.scalar(
                select(RepositoryModel)
                .where(RepositoryModel.id == row.repository_id)
                .with_for_update()
            )
            if repo is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            previous = UUID(repo.active_index_job_id) if repo.active_index_job_id else None
            ts = _to_db_dt(finished_at)
            repo.active_index_job_id = str(job_id)
            repo.updated_at = ts
            repo.document_count = document_count
            repo.edge_count = edge_count
            row.status = "succeeded"
            row.stage = "succeeded"
            row.progress = 100
            row.finished_at = ts
            row.stats_json = stats.model_dump() if stats else None
            return previous

    def fail_job(
        self,
        job_id: UUID,
        status: str,
        finished_at: datetime,
        error: ProblemDetail | None,
    ) -> None:
        with self._tx() as session:
            row = session.scalar(
                select(IndexingJobModel)
                .where(IndexingJobModel.id == str(job_id))
                .with_for_update()
            )
            if row is None or row.status not in ACTIVE_JOB_STATUSES:
                return
            row.status = status
            row.stage = status
            row.finished_at = _to_db_dt(finished_at)
            if error is not None:
                row.error_code = error.code
                row.error_message = error.message
                row.error_details_json = [item.model_dump() for item in error.details] if error.details else None
            else:
                row.error_code = None
                row.error_message = None
                row.error_details_json = None

    def record_query(self, entry: QueryHistoryRecord) -> QueryHistoryRecord:
        with self._tx() as session:
            row = QueryHistoryModel(
                id=str(entry.id),
                repository_id=str(entry.repository_id),
                index_job_id=str(entry.index_job_id) if entry.index_job_id else None,
                question=entry.question,
                top_k=entry.top_k,
                answer=entry.answer,
                answer_truncated=entry.answer_truncated,
                primary_citation_document_id=entry.primary_citation_document_id,
                result_count=entry.result_count,
                citation_count=entry.citation_count,
                created_at=_to_db_dt(entry.created_at),
            )
            session.add(row)
            return entry

    def list_query_history(self, repo_id: UUID, offset: int, limit: int) -> Page[QueryHistoryRecord]:
        with self._tx() as session:
            if session.get(RepositoryModel, str(repo_id)) is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            total = session.scalar(
                select(func.count())
                .select_from(QueryHistoryModel)
                .where(QueryHistoryModel.repository_id == str(repo_id))
            ) or 0
            rows = session.scalars(
                select(QueryHistoryModel)
                .join(RepositoryModel, QueryHistoryModel.repository_id == RepositoryModel.id)
                .where(RepositoryModel.id == str(repo_id))
                .order_by(QueryHistoryModel.created_at.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            return Page[QueryHistoryRecord](
                items=[_history_from_row(row) for row in rows],
                total=total,
                offset=offset,
                limit=limit,
            )

    def get_query_history(self, query_id: UUID) -> QueryHistoryRecord:
        with self._tx() as session:
            row = session.get(QueryHistoryModel, str(query_id))
            if row is None:
                raise ApiProblem(404, "query_not_found", "Query history entry was not found.")
            return _history_from_row(row)

    def delete_query_history(self, query_id: UUID) -> None:
        with self._tx() as session:
            row = session.get(QueryHistoryModel, str(query_id))
            if row is None:
                raise ApiProblem(404, "query_not_found", "Query history entry was not found.")
            session.delete(row)

    def create_saved_answer(self, record: SavedAnswerRecord) -> SavedAnswerRecord:
        with self._tx() as session:
            if session.get(RepositoryModel, str(record.repository_id)) is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            if record.index_job_id is not None:
                job = session.get(IndexingJobModel, str(record.index_job_id))
                if job is None or job.repository_id != str(record.repository_id):
                    raise ApiProblem(404, "job_not_found", "Indexing job was not found for this repository.")
            if record.query_history_id is not None:
                history = session.get(QueryHistoryModel, str(record.query_history_id))
                if history is None or history.repository_id != str(record.repository_id):
                    raise ApiProblem(404, "query_not_found", "Query history entry was not found for this repository.")
            answer_row = SavedAnswerModel(
                id=str(record.id),
                repository_id=str(record.repository_id),
                index_job_id=str(record.index_job_id) if record.index_job_id else None,
                query_history_id=str(record.query_history_id) if record.query_history_id else None,
                title=record.title,
                question=record.question,
                answer=record.answer,
                answer_truncated=record.answer_truncated,
                primary_citation_document_id=record.primary_citation_document_id,
                created_at=_to_db_dt(record.created_at),
                updated_at=_to_db_dt(record.updated_at),
            )
            for idx, citation in enumerate(record.citations):
                answer_row.citations.append(
                    SavedAnswerCitationModel(
                        citation_order=idx,
                        document_id=citation.document_id,
                        symbol_id=citation.symbol_id,
                        qualified_name=citation.qualified_name,
                        module_qualified_name=citation.module_qualified_name,
                        symbol_type=citation.type,
                        file_path=citation.file,
                        start_line=citation.line,
                        end_line=citation.end_line,
                        excerpt=citation.excerpt,
                        truncated=citation.truncated,
                        is_primary=(citation.document_id == record.primary_citation_document_id),
                    )
                )
            session.add(answer_row)
            session.flush()
            return _saved_answer_from_row(answer_row)

    def list_saved_answers(self, repo_id: UUID, offset: int, limit: int) -> Page[SavedAnswerRecord]:
        with self._tx() as session:
            if session.get(RepositoryModel, str(repo_id)) is None:
                raise ApiProblem(404, "repository_not_found", "Repository was not found.")
            total = session.scalar(
                select(func.count())
                .select_from(SavedAnswerModel)
                .where(SavedAnswerModel.repository_id == str(repo_id))
            ) or 0
            rows = session.scalars(
                select(SavedAnswerModel)
                .options(selectinload(SavedAnswerModel.citations))
                .where(SavedAnswerModel.repository_id == str(repo_id))
                .order_by(SavedAnswerModel.created_at.desc())
                .offset(offset)
                .limit(limit)
            ).unique().all()
            return Page[SavedAnswerRecord](
                items=[_saved_answer_from_row(row) for row in rows],
                total=total,
                offset=offset,
                limit=limit,
            )

    def get_saved_answer(self, answer_id: UUID) -> SavedAnswerRecord:
        with self._tx() as session:
            row = session.scalar(
                select(SavedAnswerModel)
                .options(joinedload(SavedAnswerModel.citations))
                .where(SavedAnswerModel.id == str(answer_id))
            )
            if row is None:
                raise ApiProblem(404, "saved_answer_not_found", "Saved answer was not found.")
            return _saved_answer_from_row(row)

    def delete_saved_answer(self, answer_id: UUID) -> None:
        with self._tx() as session:
            row = session.get(SavedAnswerModel, str(answer_id))
            if row is None:
                raise ApiProblem(404, "saved_answer_not_found", "Saved answer was not found.")
            session.delete(row)
