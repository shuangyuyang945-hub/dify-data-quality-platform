"""Persist automatic retry budget across message recovery."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    op.add_column("jobs", sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("jobs", "retry_count")
