"""Normalized SQLAlchemy ORM models for CodebaseBrain application metadata."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME, MEDIUMTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

UTCDateTime = DateTime(timezone=False).with_variant(MYSQL_DATETIME(fsp=6), "mysql")
LongText = Text().with_variant(MEDIUMTEXT(), "mysql")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UserModel(Base):
    """Placeholder user entity for future authentication and ownership (Phase 5)."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint("email", name="uq_users_email"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    repositories: Mapped[list["RepositoryModel"]] = relationship(
        back_populates="owner",
        passive_deletes=True,
    )


class RepositoryModel(Base):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_repositories_source_key"),
        CheckConstraint("source_kind IN ('local', 'github')", name="source_kind_valid"),
        CheckConstraint("document_count >= 0", name="document_count_non_negative"),
        CheckConstraint("edge_count >= 0", name="edge_count_non_negative"),
        Index("ix_repositories_created_at", "created_at"),
        Index("ix_repositories_owner_id", "owner_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    owner_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", ondelete="SET NULL", name="fk_repositories_owner_id"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source_location: Mapped[str] = mapped_column(String(400), nullable=False)
    source_subdirectory: Mapped[str | None] = mapped_column(String(400), nullable=True)
    source_key: Mapped[str] = mapped_column(String(600), nullable=False)
    active_index_job_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey(
            "indexing_jobs.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_repositories_active_index_job_id",
        ),
        nullable=True,
    )
    last_job_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey(
            "indexing_jobs.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_repositories_last_job_id",
        ),
        nullable=True,
    )
    document_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    owner: Mapped["UserModel | None"] = relationship(back_populates="repositories")
    jobs: Mapped[list["IndexingJobModel"]] = relationship(
        back_populates="repository",
        foreign_keys="IndexingJobModel.repository_id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    query_history: Mapped[list["QueryHistoryModel"]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    saved_answers: Mapped[list["SavedAnswerModel"]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class IndexingJobModel(Base):
    __tablename__ = "indexing_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'cancelling', 'cancelled', 'failed', 'succeeded')",
            name="status_valid",
        ),
        CheckConstraint("progress >= 0 AND progress <= 100", name="progress_range"),
        Index("ix_indexing_jobs_repo_created", "repository_id", "created_at"),
        Index("ix_indexing_jobs_status", "status"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("repositories.id", ondelete="CASCADE", name="fk_indexing_jobs_repository_id"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    stage: Mapped[str] = mapped_column(String(64), nullable=False, default="queued")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_details_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    requested_mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default="incremental")
    stats_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    repository: Mapped["RepositoryModel"] = relationship(
        back_populates="jobs",
        foreign_keys=[repository_id],
    )


class QueryHistoryModel(Base):
    __tablename__ = "query_history"
    __table_args__ = (
        CheckConstraint("top_k >= 1 AND top_k <= 10", name="top_k_range"),
        CheckConstraint("result_count >= 0", name="result_count_non_negative"),
        CheckConstraint("citation_count >= 0", name="citation_count_non_negative"),
        Index("ix_query_history_repo_created", "repository_id", "created_at"),
        Index("ix_query_history_owner_created", "owner_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("repositories.id", ondelete="CASCADE", name="fk_query_history_repository_id"),
        nullable=False,
    )
    index_job_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey("indexing_jobs.id", ondelete="SET NULL", name="fk_query_history_index_job_id"),
        nullable=True,
    )
    owner_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", ondelete="SET NULL", name="fk_query_history_owner_id"),
        nullable=True,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    top_k: Mapped[int] = mapped_column(Integer, nullable=False)
    answer: Mapped[str] = mapped_column(LongText, nullable=False)
    answer_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    primary_citation_document_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    citation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    repository: Mapped["RepositoryModel"] = relationship(back_populates="query_history")


class SavedAnswerModel(Base):
    __tablename__ = "saved_answers"
    __table_args__ = (
        Index("ix_saved_answers_repo_created", "repository_id", "created_at"),
        Index("ix_saved_answers_owner_created", "owner_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("repositories.id", ondelete="CASCADE", name="fk_saved_answers_repository_id"),
        nullable=False,
    )
    index_job_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey("indexing_jobs.id", ondelete="SET NULL", name="fk_saved_answers_index_job_id"),
        nullable=True,
    )
    query_history_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey("query_history.id", ondelete="SET NULL", name="fk_saved_answers_query_history_id"),
        nullable=True,
    )
    owner_id: Mapped[str | None] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", ondelete="SET NULL", name="fk_saved_answers_owner_id"),
        nullable=True,
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(LongText, nullable=False)
    answer_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    primary_citation_document_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    repository: Mapped["RepositoryModel"] = relationship(back_populates="saved_answers")
    citations: Mapped[list["SavedAnswerCitationModel"]] = relationship(
        back_populates="saved_answer",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SavedAnswerCitationModel.citation_order",
    )


class SavedAnswerCitationModel(Base):
    __tablename__ = "saved_answer_citations"
    __table_args__ = (
        UniqueConstraint("saved_answer_id", "citation_order", name="uq_saved_answer_citation_order"),
        CheckConstraint("citation_order >= 0", name="citation_order_non_negative"),
        CheckConstraint("start_line >= 0", name="start_line_non_negative"),
        CheckConstraint("end_line >= 0", name="end_line_non_negative"),
        Index("ix_saved_answer_citations_symbol_id", "symbol_id"),
        Index("ix_saved_answer_citations_qualified_name", "qualified_name"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    saved_answer_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("saved_answers.id", ondelete="CASCADE", name="fk_saved_answer_citations_answer_id"),
        nullable=False,
    )
    citation_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    document_id: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    qualified_name: Mapped[str] = mapped_column(String(512), nullable=False)
    module_qualified_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    symbol_type: Mapped[str] = mapped_column(String(64), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    saved_answer: Mapped["SavedAnswerModel"] = relationship(back_populates="citations")
