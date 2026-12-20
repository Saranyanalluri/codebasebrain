"""Safe, idempotent migration of file-backed JSON catalog metadata into MySQL."""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.db.catalog import _to_db_dt, source_key_for
from app.api.db.models import (
    IndexingJobModel,
    QueryHistoryModel,
    RepositoryModel,
    SavedAnswerCitationModel,
    SavedAnswerModel,
)
from app.api.db.session import create_db_engine, create_session_factory
from app.api.schemas import LocalSource
from app.api.settings import Settings
from app.api.storage import CatalogState


@dataclass
class MigrationSummary:
    repositories_migrated: int = 0
    repositories_skipped: int = 0
    jobs_migrated: int = 0
    jobs_skipped: int = 0
    query_history_migrated: int = 0
    query_history_skipped: int = 0
    saved_answers_migrated: int = 0
    saved_answers_skipped: int = 0
    citations_migrated: int = 0
    dry_run: bool = False


def migrate_catalog_state(
    state: CatalogState,
    session_factory: sessionmaker[Session],
    *,
    dry_run: bool = False,
) -> MigrationSummary:
    summary = MigrationSummary(dry_run=dry_run)
    session = session_factory()
    try:
        existing_repo_ids = set(session.scalars(select(RepositoryModel.id)).all())
        existing_source_keys = set(session.scalars(select(RepositoryModel.source_key)).all())
        migrated_repo_ids: set[str] = set(existing_repo_ids)

        pending_pointers: list[tuple[str, str | None, str | None]] = []
        for repo in state.repositories.values():
            repo_id = str(repo.id)
            key = source_key_for(repo.source)
            if repo_id in existing_repo_ids or key in existing_source_keys:
                summary.repositories_skipped += 1
                continue
            source_location = repo.source.path if isinstance(repo.source, LocalSource) else repo.source.url
            source_subdir = None if isinstance(repo.source, LocalSource) else repo.source.subdirectory
            session.add(
                RepositoryModel(
                    id=repo_id,
                    name=repo.name,
                    source_kind=repo.source.kind,
                    source_location=source_location,
                    source_subdirectory=source_subdir,
                    source_key=key,
                    active_index_job_id=None,
                    last_job_id=None,
                    document_count=repo.document_count,
                    edge_count=repo.edge_count,
                    created_at=_to_db_dt(repo.created_at),
                    updated_at=_to_db_dt(repo.updated_at),
                )
            )
            existing_source_keys.add(key)
            migrated_repo_ids.add(repo_id)
            pending_pointers.append(
                (
                    repo_id,
                    str(repo.active_index_job_id) if repo.active_index_job_id else None,
                    str(repo.last_job_id) if repo.last_job_id else None,
                )
            )
            summary.repositories_migrated += 1

        session.flush()

        existing_job_ids = set(session.scalars(select(IndexingJobModel.id)).all())
        known_job_ids = set(existing_job_ids)
        for job in state.jobs.values():
            job_id = str(job.id)
            repo_id = str(job.repository_id)
            if job_id in existing_job_ids or repo_id not in migrated_repo_ids:
                summary.jobs_skipped += 1
                continue
            error_details = [item.model_dump() for item in job.error.details] if (job.error and job.error.details) else None
            session.add(
                IndexingJobModel(
                    id=job_id,
                    repository_id=repo_id,
                    status=job.status,
                    stage=job.stage,
                    progress=job.progress,
                    error_code=job.error.code if job.error else None,
                    error_message=job.error.message if job.error else None,
                    error_details_json=error_details,
                    requested_mode=job.requested_mode,
                    stats_json=job.stats.model_dump() if job.stats else None,
                    created_at=_to_db_dt(job.created_at),
                    started_at=_to_db_dt(job.started_at),
                    finished_at=_to_db_dt(job.finished_at),
                )
            )
            known_job_ids.add(job_id)
            summary.jobs_migrated += 1

        session.flush()

        for repo_id, active_job_id, last_job_id in pending_pointers:
            repo_row = session.get(RepositoryModel, repo_id)
            if repo_row is not None:
                repo_row.active_index_job_id = active_job_id if active_job_id in known_job_ids else None
                repo_row.last_job_id = last_job_id if last_job_id in known_job_ids else None

        existing_query_ids = set(session.scalars(select(QueryHistoryModel.id)).all())
        known_query_ids = set(existing_query_ids)
        for entry in state.query_history.values():
            query_id = str(entry.id)
            repo_id = str(entry.repository_id)
            if query_id in existing_query_ids or repo_id not in migrated_repo_ids:
                summary.query_history_skipped += 1
                continue
            index_job_id = str(entry.index_job_id) if entry.index_job_id else None
            if index_job_id is not None and index_job_id not in known_job_ids:
                index_job_id = None
            session.add(
                QueryHistoryModel(
                    id=query_id,
                    repository_id=repo_id,
                    index_job_id=index_job_id,
                    question=entry.question,
                    top_k=entry.top_k,
                    answer=entry.answer,
                    answer_truncated=entry.answer_truncated,
                    primary_citation_document_id=entry.primary_citation_document_id,
                    result_count=entry.result_count,
                    citation_count=entry.citation_count,
                    created_at=_to_db_dt(entry.created_at),
                )
            )
            known_query_ids.add(query_id)
            summary.query_history_migrated += 1

        session.flush()

        existing_saved_ids = set(session.scalars(select(SavedAnswerModel.id)).all())
        for saved in state.saved_answers.values():
            saved_id = str(saved.id)
            repo_id = str(saved.repository_id)
            if saved_id in existing_saved_ids or repo_id not in migrated_repo_ids:
                summary.saved_answers_skipped += 1
                continue
            index_job_id = str(saved.index_job_id) if saved.index_job_id else None
            if index_job_id is not None and index_job_id not in known_job_ids:
                index_job_id = None
            query_history_id = str(saved.query_history_id) if saved.query_history_id else None
            if query_history_id is not None and query_history_id not in known_query_ids:
                query_history_id = None
            saved_row = SavedAnswerModel(
                id=saved_id,
                repository_id=repo_id,
                index_job_id=index_job_id,
                query_history_id=query_history_id,
                title=saved.title,
                question=saved.question,
                answer=saved.answer,
                answer_truncated=saved.answer_truncated,
                primary_citation_document_id=saved.primary_citation_document_id,
                created_at=_to_db_dt(saved.created_at),
                updated_at=_to_db_dt(saved.updated_at),
            )
            for idx, citation in enumerate(saved.citations):
                saved_row.citations.append(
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
                        is_primary=(citation.document_id == saved.primary_citation_document_id),
                    )
                )
                summary.citations_migrated += 1
            session.add(saved_row)
            summary.saved_answers_migrated += 1

        if dry_run:
            session.rollback()
        else:
            session.commit()
        return summary
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def migrate_json_file(
    json_path: Path,
    settings: Settings | None = None,
    *,
    dry_run: bool = False,
) -> MigrationSummary:
    if not json_path.is_file():
        raise FileNotFoundError(f"JSON catalog file not found: {json_path}")
    state = CatalogState.model_validate_json(json_path.read_bytes())
    settings = settings or Settings.from_env()
    engine = create_db_engine(settings)
    try:
        factory = create_session_factory(engine)
        return migrate_catalog_state(state, factory, dry_run=dry_run)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-path", type=Path, default=Path("data/api/catalog.json"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    summary = migrate_json_file(args.json_path, dry_run=args.dry_run)
    print(json.dumps(asdict(summary), indent=2))


if __name__ == "__main__":
    main()
