"""Initial durable task and rule registry."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def upgrade():
    op.create_table("rule_versions", sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("region", sa.String(32), nullable=False), sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("inputs", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False), sa.Column("locator", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(64)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("jobs", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("input_id", sa.String(36), sa.ForeignKey("inputs.id"), nullable=False),
        sa.Column("rule_id", sa.String(32), sa.ForeignKey("rule_versions.id"), nullable=False),
        sa.Column("layer", sa.String(200), nullable=False), sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False), sa.Column("error", sa.String(80)),
        sa.Column("summary", sa.JSON()), sa.Column("outputs", sa.JSON()), sa.Column("elapsed", sa.Float()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("finished_at", sa.DateTime(timezone=True)))
    op.create_index("ix_jobs_status", "jobs", ["status"])


def downgrade():
    op.drop_table("jobs")
    op.drop_table("inputs")
    op.drop_table("rule_versions")
