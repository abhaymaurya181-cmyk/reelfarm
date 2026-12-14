"""ML features: scene facts per job, CPU sharing per attempt (render-time model)

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Frozen at submit time from "<scene>.json", so a training row always has the
    # facts the job was rendered with, even if the scene file changes later.
    op.add_column("jobs", sa.Column("scene_features", postgresql.JSONB(), nullable=True))
    # Mean number of worker pods sharing the CPU while this attempt rendered.
    op.add_column("attempts", sa.Column("sharing_workers", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("attempts", "sharing_workers")
    op.drop_column("jobs", "scene_features")
