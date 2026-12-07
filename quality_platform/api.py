from __future__ import annotations

import hashlib
import json
import secrets
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text, update

from . import storage
from .db import Input, Job, JobEvent, RuleVersion, audit, seed_rules, session
from .engine import REGIONS, rule_info
from .inputs import InputError, shared_path
from .queue import enqueue
from .settings import settings


@asynccontextmanager
async def lifespan(app):
    with session() as db:
        seed_rules(db)
    yield


app = FastAPI(title="Spatial quality platform", version="0.1.0", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Pydantic's default errors echo submitted values, potentially including private paths.
    return JSONResponse(status_code=422, content={"detail": "INVALID_REQUEST"})


def authorized(authorization: Annotated[str | None, Header()] = None):
    expected = f"Bearer {settings().api_key.get_secret_value()}"
    if not authorization or not secrets.compare_digest(authorization, expected):
        raise HTTPException(401, "UNAUTHORIZED")


Auth = Depends(authorized)


class SharedInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root_id: str = Field(min_length=1, max_length=64)
    relative_path: str = Field(min_length=1, max_length=512)


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_id: UUID
    region: Literal["demo_a", "demo_b"]
    layer: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f]+$")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health/live")
def live():
    return {"status": "ok"}


@app.get("/health/ready", dependencies=[Auth])
def ready():
    try:
        from redis import Redis
        with session() as db:
            db.execute(text("SELECT 1"))
        Redis.from_url(settings().redis_url, socket_connect_timeout=3).ping()
        storage.client().head_bucket(Bucket=settings().s3_bucket)
    except Exception:
        raise HTTPException(503, "DEPENDENCY_UNAVAILABLE") from None
    return {"status": "ready"}


@app.get("/rules", dependencies=[Auth])
def rules():
    return [{k: v for k, v in rule_info(region).items() if k != "config"} for region in REGIONS]


@app.get("/shared-roots", dependencies=[Auth])
def roots():
    return list(settings().shared_roots)


@app.post("/inputs/shared", status_code=201, dependencies=[Auth])
def register_shared(body: SharedInput):
    try:
        shared_path(settings().shared_roots, body.root_id, body.relative_path)
    except InputError as exc:
        raise HTTPException(422, str(exc)) from None
    with session() as db:
        source = Input(id=str(uuid4()), kind="shared", locator=body.model_dump())
        db.add(source)
        db.commit()
        return {"input_id": source.id}


@app.post("/inputs/upload", status_code=201, dependencies=[Auth])
def upload(file: UploadFile):
    if not file.filename or Path(file.filename).suffix.lower() != ".zip":
        raise HTTPException(422, "ZIP_REQUIRED")
    source_id = str(uuid4())
    size, digest = 0, hashlib.sha256()
    settings().work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings().work_dir) as temporary:
        archive = Path(temporary) / "input.zip"
        with archive.open("wb") as output:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > settings().max_upload_bytes:
                    raise HTTPException(413, "UPLOAD_SIZE_LIMIT")
                digest.update(chunk)
                output.write(chunk)
        # Full validation and bounded extraction run asynchronously in the worker.
        import zipfile
        if not zipfile.is_zipfile(archive):
            raise HTTPException(422, "ZIP_INVALID")
        key = f"inputs/{source_id}/input.zip"
        try:
            storage.put(archive, key, "application/zip")
        except (BotoCoreError, ClientError):
            raise HTTPException(503, "STORAGE_UNAVAILABLE") from None
    with session() as db:
        source = Input(id=source_id, kind="zip", locator={"object_key": key}, sha256=digest.hexdigest())
        db.add(source)
        db.commit()
    return {"input_id": source_id, "bytes": size, "sha256": digest.hexdigest()}


def dispatch(db, job):
    try:
        enqueue(job.id)
    except Exception:
        # Keep durable queued record; the recovery scheduler republishes it.
        return {"job_id": job.id, "status": "queued", "message": "QUEUE_DELAYED_AUTO_RECOVERY"}
    return {"job_id": job.id, "status": "queued"}


@app.post("/jobs", status_code=202, dependencies=[Auth])
def create_job(body: JobRequest):
    with session() as db:
        if not db.get(Input, str(body.input_id)):
            raise HTTPException(404, "INPUT_NOT_FOUND")
        version = db.get(RuleVersion, f"{body.region}-v1")
        if not version or version.sha256 != rule_info(body.region)["sha256"]:
            raise HTTPException(409, "RULE_VERSION_MISMATCH")
        job = Job(id=str(uuid4()), input_id=str(body.input_id), rule_id=version.id, layer=body.layer)
        db.add(job)
        db.flush()
        audit(db, job)
        db.commit()
        return dispatch(db, job)


@app.get("/jobs/{job_id}", dependencies=[Auth])
def get_job(job_id: UUID):
    with session() as db:
        job = db.get(Job, str(job_id))
        if not job:
            raise HTTPException(404, "JOB_NOT_FOUND")
        return {"job_id": job.id, "status": job.status, "rule_version": job.rule_id,
                "attempts": job.attempts, "error": job.error, "elapsed_seconds": job.elapsed,
                "created_at": job.created_at, "started_at": job.started_at,
                "finished_at": job.finished_at, "summary": job.summary,
                "events": [{"status": e.status, "attempt": e.attempt, "error": e.error, "at": e.created_at}
                           for e in db.scalars(select(JobEvent).where(JobEvent.job_id == job.id).order_by(JobEvent.id))],
                "result_available": job.status == "succeeded"}


@app.get("/jobs/{job_id}/results", dependencies=[Auth])
def results(job_id: UUID):
    with session() as db:
        job = db.get(Job, str(job_id))
        if not job:
            raise HTTPException(404, "JOB_NOT_FOUND")
        if job.status != "succeeded":
            raise HTTPException(409, "RESULT_NOT_READY")
        return {"expires_in": settings().result_ttl, "files": {
            fmt: {"url": storage.signed(info["key"], f"report.{fmt}"), "sha256": info["sha256"]}
            for fmt, info in job.outputs.items()}}


@app.post("/jobs/{job_id}/retry", status_code=202, dependencies=[Auth])
def retry(job_id: UUID):
    with session() as db:
        changed = db.execute(update(Job).where(Job.id == str(job_id), Job.status == "failed").values(
            status="queued", error=None, finished_at=None, retry_count=0).returning(Job.id)).scalar_one_or_none()
        if not changed:
            raise HTTPException(409, "RETRY_REQUIRES_FAILED_JOB")
        audit(db, db.get(Job, changed))
        db.commit()
        return dispatch(db, db.get(Job, changed))
