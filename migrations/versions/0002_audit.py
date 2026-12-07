"""Append-only task status and failure history."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"


def upgrade():
    op.create_table("job_events", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(80)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_job_events_job_id", "job_events", ["job_id"])


def downgrade():
    op.drop_table("job_events")
