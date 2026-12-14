"""attempts: where it ran, what it reserved, what it cost (Phase 6)

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

COLUMNS = [
    ("pool", sa.String(16)),
    ("instance_type", sa.String(64)),
    ("region", sa.String(64)),
    ("cpu_request", sa.Float()),
    ("memory_request_gb", sa.Float()),
    ("cost_usd", sa.Float()),
    ("on_demand_usd", sa.Float()),
    ("energy_wh", sa.Float()),
    ("co2_g", sa.Float()),
]


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column("attempts", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("attempts", name)
