"""jobs.resolution_pct: render at 10-100% of the scene's resolution (ML-1)

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("resolution_pct", sa.Integer(), nullable=False, server_default="100"))


def downgrade() -> None:
    op.drop_column("jobs", "resolution_pct")
