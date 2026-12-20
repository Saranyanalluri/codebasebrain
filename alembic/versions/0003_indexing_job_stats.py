"""Persist indexing mode and statistics."""

from alembic import op
import sqlalchemy as sa


revision = "0003_indexing_job_stats"
down_revision = "0002_user_auth_columns"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("indexing_jobs", sa.Column(
        "requested_mode", sa.String(length=16), server_default="incremental", nullable=False,
    ))
    op.add_column("indexing_jobs", sa.Column("stats_json", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("indexing_jobs", "stats_json")
    op.drop_column("indexing_jobs", "requested_mode")
