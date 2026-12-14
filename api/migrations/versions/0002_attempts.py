"""attempts: one row per delivery of a frame

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attempts",
        sa.Column("job_id", sa.Uuid(), primary_key=True),
        sa.Column("frame", sa.Integer(), primary_key=True),
        sa.Column("attempt", sa.Integer(), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("counted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("node", sa.String(255)),
        sa.Column("pod", sa.String(255)),
        sa.Column("wall_seconds", sa.Float()),
        sa.Column("cpu_seconds", sa.Float()),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["job_id", "frame"], ["frames.job_id", "frames.frame"], ondelete="CASCADE"),
    )


def downgrade() -> None:
    op.drop_table("attempts")
