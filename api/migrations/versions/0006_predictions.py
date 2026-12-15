"""jobs.predicted_seconds and jobs.model_version: the estimate made at submit (ML-3)

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("predicted_seconds", sa.Float(), nullable=True))
    op.add_column("jobs", sa.Column("model_version", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "model_version")
    op.drop_column("jobs", "predicted_seconds")
