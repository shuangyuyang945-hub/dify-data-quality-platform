from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import select, update

from . import storage
from .db import Input, Job, RuleVersion, audit, session, utcnow
from .engine import CheckError, rule_info
from .inputs import InputError, extract_gdb, shared_path
from .queue import celery, enqueue
from .settings import settings

ROOT = Path(__file__).resolve().parent.parent


def log(event, job_id, **safe_fields):
    print(json.dumps({"event": event, "job_id": job_id, **safe_fields}), flush=True)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def snapshot(source, target, limit):
    """Copy read-only share into private job space; never work against live user GDB."""
    target.mkdir()
    total = 0
    manifest = {}
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            if path.is_dir():
                continue
            raise InputError("SHARED_SPECIAL_FILE")
        relative = path.relative_to(source)
        resolved = path.resolve(strict=True)
        if path.is_symlink() or not resolved.is_relative_to(source):
            raise InputError("UNSAFE_PATH")
        total += path.stat().st_size
        if total > limit:
            raise InputError("INPUT_SIZE_LIMIT")
        dest = target / relative
        dest.parent.mkdir(exist_ok=True, parents=True)
        before = (path.stat().st_size, path.stat().st_mtime_ns)
        shutil.copyfile(path, dest)
        if before != (path.stat().st_size, path.stat().st_mtime_ns) or digest(path) != digest(dest):
            raise InputError("SHARED_INPUT_CHANGED")
        manifest[str(relative).replace("\\", "/")] = digest(dest)
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def command(args, timeout, error_code):
    try:
        # Never log GDAL diagnostics, source attributes or full paths.
        subprocess.run(args, cwd=ROOT, capture_output=True, timeout=timeout, check=True)
    except subprocess.TimeoutExpired:
        raise CheckError(f"{error_code}_TIMEOUT") from None
    except (subprocess.CalledProcessError, OSError):
        raise CheckError(error_code) from None


@celery.task(name="quality.run", bind=True, max_retries=2)
def run(self, job_id):
    started = time.monotonic()
    with session() as db:
        claimed = db.execute(update(Job).where(Job.id == job_id, Job.status.in_(["queued", "retrying"])).values(
            status="running", started_at=utcnow(), finished_at=None, error=None,
            attempts=Job.attempts + 1).returning(Job.id)).scalar_one_or_none()
        db.commit()
        if not claimed:
            return
        job = db.get(Job, job_id)
        audit(db, job)
        db.commit()
        source = db.get(Input, job.input_id)
        rule = db.get(RuleVersion, job.rule_id)
        log("job_started", job_id, attempt=job.attempts, rule=rule.id)
        try:
            if rule.sha256 != rule_info(rule.region)["sha256"]:
                raise CheckError("RULE_VERSION_MISMATCH")
            settings().work_dir.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryDirectory(dir=settings().work_dir, prefix="job-") as temporary:
                work = Path(temporary).resolve()
                if source.kind == "zip":
                    archive = work / "input.zip"
                    storage.get(source.locator["object_key"], archive)
                    if archive.stat().st_size > settings().max_upload_bytes or digest(archive) != source.sha256:
                        raise InputError("INPUT_HASH_MISMATCH")
                    data = extract_gdb(archive, work / "unpacked", max_bytes=settings().max_unpacked_bytes,
                                       max_entries=settings().max_zip_entries, max_ratio=settings().max_zip_ratio)
                    input_hash = source.sha256
                else:
                    shared = shared_path(settings().shared_roots, source.locator["root_id"], source.locator["relative_path"])
                    data = work / "snapshot.gdb"
                    input_hash = snapshot(shared, data, settings().max_unpacked_bytes)
                json_file, excel = work / "report.json", work / "report.xlsx"
                # Separate process bounds native GDAL/engine hangs and memory lifetime.
                command([sys.executable, "-m", "quality_platform.run_engine", str(data), job.layer,
                         rule.region, str(json_file)], settings().engine_timeout, "CHECK_FAILED")
                report = json.loads(json_file.read_text(encoding="utf-8"))
                if "error" in report:
                    raise CheckError(report["error"])
                command([settings().node_binary, str(ROOT / "report" / "build.mjs"), str(json_file), str(excel)],
                        settings().report_timeout, "REPORT_FAILED")
                outputs = {}
                for fmt, path, mime in [("json", json_file, "application/json"),
                    ("xlsx", excel, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")]:
                    key = f"jobs/{job.id}/{fmt}"
                    storage.put(path, key, mime)
                    outputs[fmt] = {"key": key, "sha256": digest(path)}
                job.status, job.outputs = "succeeded", outputs
                job.summary = {"counts": report["汇总"], "average_grade": report["县域平均等级"],
                               "input_sha256": input_hash, "rule_sha256": rule.sha256}
        except (BotoCoreError, ClientError, ConnectionError) as exc:
            job.error = "STORAGE_TEMPORARILY_UNAVAILABLE"
            if job.retry_count < self.max_retries:
                job.retry_count += 1
                job.status = "retrying"
                job.elapsed = time.monotonic() - started
                audit(db, job)
                db.commit()
                log("job_retrying", job_id, error=job.error)
                raise self.retry(exc=RuntimeError(job.error), countdown=2 ** (self.request.retries + 2))
            job.status = "failed"
        except (InputError, CheckError) as exc:
            job.status, job.error = "failed", str(exc)
        except Exception:
            job.status, job.error = "failed", "INTERNAL_ERROR"
        job.finished_at, job.elapsed = utcnow(), time.monotonic() - started
        audit(db, job)
        db.commit()
        log("job_finished", job_id, status=job.status, error=job.error, elapsed_seconds=job.elapsed)


@celery.task(name="quality.recover")
def recover():
    # A crashed worker's in-flight task becomes failed after its bounded lease.
    # Never reclaim a legitimately running job; user may explicitly retry after inspection.
    cutoff = utcnow() - timedelta(seconds=settings().engine_timeout + settings().report_timeout + 300)
    with session() as db:
        stale = db.execute(update(Job).where(Job.status == "running", Job.started_at < cutoff).values(
            status="failed", error="WORKER_LOST", finished_at=utcnow()).returning(Job.id)).scalars().all()
        for job_id in stale:
            audit(db, db.get(Job, job_id))
        db.commit()
        ids = db.scalars(select(Job.id).where(Job.status.in_(["queued", "retrying"]))).all()
    for job_id in ids:
        enqueue(job_id)
