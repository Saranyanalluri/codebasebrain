"""Initial normalized MySQL metadata schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-19 18:27:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UTCDateTime = sa.DateTime(timezone=False).with_variant(mysql.DATETIME(fsp=6), "mysql")
LongText = sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.CHAR(length=36), nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=120), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.Column("updated_at", UTCDateTime, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "repositories",
        sa.Column("id", sa.CHAR(length=36), nullable=False),
        sa.Column("owner_id", sa.CHAR(length=36), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("source_kind", sa.String(length=16), nullable=False),
        sa.Column("source_location", sa.String(length=400), nullable=False),
        sa.Column("source_subdirectory", sa.String(length=400), nullable=True),
        sa.Column("source_key", sa.String(length=600), nullable=False),
        sa.Column("active_index_job_id", sa.CHAR(length=36), nullable=True),
        sa.Column("last_job_id", sa.CHAR(length=36), nullable=True),
        sa.Column("document_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("edge_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.Column("updated_at", UTCDateTime, nullable=False),
        sa.CheckConstraint("source_kind IN ('local', 'github')", name="ck_repositories_source_kind_valid"),
        sa.CheckConstraint("document_count >= 0", name="ck_repositories_document_count_non_negative"),
        sa.CheckConstraint("edge_count >= 0", name="ck_repositories_edge_count_non_negative"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_repositories_owner_id", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_repositories"),
        sa.UniqueConstraint("source_key", name="uq_repositories_source_key"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_repositories_created_at", "repositories", ["created_at"])
    op.create_index("ix_repositories_owner_id", "repositories", ["owner_id"])

    op.create_table(
        "indexing_jobs",
        sa.Column("id", sa.CHAR(length=36), nullable=False),
        sa.Column("repository_id", sa.CHAR(length=36), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("stage", sa.String(length=64), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("progress", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_details_json", sa.JSON(), nullable=True),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.Column("started_at", UTCDateTime, nullable=True),
        sa.Column("finished_at", UTCDateTime, nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'cancelling', 'cancelled', 'failed', 'succeeded')",
            name="ck_indexing_jobs_status_valid",
        ),
        sa.CheckConstraint("progress >= 0 AND progress <= 100", name="ck_indexing_jobs_progress_range"),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name="fk_indexing_jobs_repository_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_indexing_jobs"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_indexing_jobs_repo_created", "indexing_jobs", ["repository_id", "created_at"])
    op.create_index("ix_indexing_jobs_status", "indexing_jobs", ["status"])

    op.create_foreign_key(
        "fk_repositories_active_index_job_id",
        "repositories",
        "indexing_jobs",
        ["active_index_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_repositories_last_job_id",
        "repositories",
        "indexing_jobs",
        ["last_job_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "query_history",
        sa.Column("id", sa.CHAR(length=36), nullable=False),
        sa.Column("repository_id", sa.CHAR(length=36), nullable=False),
        sa.Column("index_job_id", sa.CHAR(length=36), nullable=True),
        sa.Column("owner_id", sa.CHAR(length=36), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("top_k", sa.Integer(), nullable=False),
        sa.Column("answer", LongText, nullable=False),
        sa.Column("answer_truncated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("primary_citation_document_id", sa.Integer(), nullable=True),
        sa.Column("result_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("citation_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.CheckConstraint("top_k >= 1 AND top_k <= 10", name="ck_query_history_top_k_range"),
        sa.CheckConstraint("result_count >= 0", name="ck_query_history_result_count_non_negative"),
        sa.CheckConstraint("citation_count >= 0", name="ck_query_history_citation_count_non_negative"),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name="fk_query_history_repository_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["index_job_id"],
            ["indexing_jobs.id"],
            name="fk_query_history_index_job_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_query_history_owner_id", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_query_history"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_query_history_repo_created", "query_history", ["repository_id", "created_at"])
    op.create_index("ix_query_history_owner_created", "query_history", ["owner_id", "created_at"])

    op.create_table(
        "saved_answers",
        sa.Column("id", sa.CHAR(length=36), nullable=False),
        sa.Column("repository_id", sa.CHAR(length=36), nullable=False),
        sa.Column("index_job_id", sa.CHAR(length=36), nullable=True),
        sa.Column("query_history_id", sa.CHAR(length=36), nullable=True),
        sa.Column("owner_id", sa.CHAR(length=36), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", LongText, nullable=False),
        sa.Column("answer_truncated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("primary_citation_document_id", sa.Integer(), nullable=True),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.Column("updated_at", UTCDateTime, nullable=False),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name="fk_saved_answers_repository_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["index_job_id"],
            ["indexing_jobs.id"],
            name="fk_saved_answers_index_job_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["query_history_id"],
            ["query_history.id"],
            name="fk_saved_answers_query_history_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_saved_answers_owner_id", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_saved_answers"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_saved_answers_repo_created", "saved_answers", ["repository_id", "created_at"])
    op.create_index("ix_saved_answers_owner_created", "saved_answers", ["owner_id", "created_at"])

    op.create_table(
        "saved_answer_citations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("saved_answer_id", sa.CHAR(length=36), nullable=False),
        sa.Column("citation_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("symbol_id", sa.String(length=512), nullable=True),
        sa.Column("qualified_name", sa.String(length=512), nullable=False),
        sa.Column("module_qualified_name", sa.String(length=512), nullable=True),
        sa.Column("symbol_type", sa.String(length=64), nullable=False),
        sa.Column("file_path", sa.String(length=512), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.CheckConstraint("citation_order >= 0", name="ck_saved_answer_citations_citation_order_non_negative"),
        sa.CheckConstraint("start_line >= 0", name="ck_saved_answer_citations_start_line_non_negative"),
        sa.CheckConstraint("end_line >= 0", name="ck_saved_answer_citations_end_line_non_negative"),
        sa.ForeignKeyConstraint(
            ["saved_answer_id"],
            ["saved_answers.id"],
            name="fk_saved_answer_citations_answer_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_saved_answer_citations"),
        sa.UniqueConstraint("saved_answer_id", "citation_order", name="uq_saved_answer_citation_order"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_saved_answer_citations_symbol_id", "saved_answer_citations", ["symbol_id"])
    op.create_index("ix_saved_answer_citations_qualified_name", "saved_answer_citations", ["qualified_name"])


def downgrade() -> None:
    op.drop_constraint("fk_repositories_last_job_id", "repositories", type_="foreignkey")
    op.drop_constraint("fk_repositories_active_index_job_id", "repositories", type_="foreignkey")
    op.drop_table("saved_answer_citations")
    op.drop_table("saved_answers")
    op.drop_table("query_history")
    op.drop_table("indexing_jobs")
    op.drop_table("repositories")
    op.drop_table("users")
