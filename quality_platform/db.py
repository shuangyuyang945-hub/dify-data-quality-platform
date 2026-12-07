from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import DateTime, ForeignKey, JSON, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .settings import settings


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class RuleVersion(Base):
    __tablename__ = "rule_versions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    region: Mapped[str] = mapped_column(String(32))
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Input(Base):
    __tablename__ = "inputs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    locator: Mapped[dict] = mapped_column(JSON)
    sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    input_id: Mapped[str] = mapped_column(ForeignKey("inputs.id"))
    rule_id: Mapped[str] = mapped_column(ForeignKey("rule_versions.id"))
    layer: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    retry_count: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(String(80))
    summary: Mapped[dict | None] = mapped_column(JSON)
    outputs: Mapped[dict | None] = mapped_column(JSON)
    elapsed: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobEvent(Base):
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    attempt: Mapped[int]
    error: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def audit(db, job):
    db.add(JobEvent(job_id=job.id, status=job.status, attempt=job.attempts or 0, error=job.error))


@lru_cache
def engine():
    return create_engine(settings().database_url, pool_pre_ping=True)


def session():
    return sessionmaker(engine(), expire_on_commit=False)()


def seed_rules(db):
    from .engine import REGIONS, rule_info
    for region in REGIONS:
        info = rule_info(region)
        key = f"{region}-v1"
        old = db.get(RuleVersion, key)
        if old and old.sha256 != info["sha256"]:
            raise RuntimeError("RULE_VERSION_MUTATED")
        if not old:
            db.add(RuleVersion(id=key, region=region, sha256=info["sha256"]))
    db.commit()
