"""Database tables. Schema changes go through Alembic (migrations/versions)."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, ForeignKeyConstraint, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .costing import Usage


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scene_key: Mapped[str] = mapped_column(String(255))
    frame_start: Mapped[int] = mapped_column(Integer)
    frame_end: Mapped[int] = mapped_column(Integer)
    samples: Mapped[int] = mapped_column(Integer)
    resolution_pct: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    predicted_seconds: Mapped[float | None] = mapped_column(Float)  # compute, estimated at submit
    model_version: Mapped[str | None] = mapped_column(String(32))   # which model estimated it
    scene_features: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))  # <scene>.json at submit
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|running|done|failed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    frames: Mapped[list["Frame"]] = relationship(back_populates="job", order_by="Frame.frame")


class Frame(Base):
    __tablename__ = "frames"

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    frame: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|rendering|done|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    node: Mapped[str | None] = mapped_column(String(255))
    pod: Mapped[str | None] = mapped_column(String(255))
    wall_seconds: Mapped[float | None] = mapped_column(Float)
    cpu_seconds: Mapped[float | None] = mapped_column(Float)
    output_key: Mapped[str | None] = mapped_column(String(512))
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[Job] = relationship(back_populates="frames")


class Attempt(Base):
    """One delivery of one frame to a worker. A frame has 1 attempt normally,
    more after a crash, a spot kill or an error. Wasted work lives here."""

    __tablename__ = "attempts"
    __table_args__ = (
        ForeignKeyConstraint(["job_id", "frame"], ["frames.job_id", "frames.frame"], ondelete="CASCADE"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    frame: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt: Mapped[int] = mapped_column(Integer, primary_key=True)  # JetStream delivery count
    status: Mapped[str] = mapped_column(String(16))  # started|done|failed
    counted: Mapped[bool] = mapped_column(Boolean, default=False)  # the result we kept
    node: Mapped[str | None] = mapped_column(String(255))
    pod: Mapped[str | None] = mapped_column(String(255))
    wall_seconds: Mapped[float | None] = mapped_column(Float)
    cpu_seconds: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Phase 6: where it ran, what it reserved, and what that cost (costing.py)
    pool: Mapped[str | None] = mapped_column(String(16))
    instance_type: Mapped[str | None] = mapped_column(String(64))
    region: Mapped[str | None] = mapped_column(String(64))
    cpu_request: Mapped[float | None] = mapped_column(Float)
    memory_request_gb: Mapped[float | None] = mapped_column(Float)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    on_demand_usd: Mapped[float | None] = mapped_column(Float)
    energy_wh: Mapped[float | None] = mapped_column(Float)
    # ML: mean worker pods sharing the CPU while it rendered (worker node_info.py)
    sharing_workers: Mapped[float | None] = mapped_column(Float)
    co2_g: Mapped[float | None] = mapped_column(Float)

    def usage(self, wall_seconds: float, cpu_seconds: float | None) -> Usage:
        return Usage(self.pool, self.instance_type, self.region, self.cpu_request,
                     self.memory_request_gb, wall_seconds, cpu_seconds)
