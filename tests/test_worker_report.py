import json
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from botocore.exceptions import EndpointConnectionError
from celery.exceptions import Retry
from openpyxl import load_workbook

from conftest import make_gdb, zip_gdb
from quality_platform.db import Input, Job, seed_rules, session, utcnow
from quality_platform.engine import check
from quality_platform.settings import settings

ROOT = Path(__file__).parents[1]


def add_job(region, archive, sha):
    input_id, job_id = str(uuid4()), str(uuid4())
    with session() as db:
        seed_rules(db)
        db.add(Input(id=input_id, kind="zip", locator={"object_key": str(archive)}, sha256=sha))
        db.commit()
        db.add(Job(id=job_id, input_id=input_id, rule_id=region + "-v1", layer="units"))
        db.commit()
    return job_id


@pytest.mark.parametrize("region", ["demo_a", "demo_b"])
def test_worker_real_gdb_engine_node_report(isolated, monkeypatch, region):
    from quality_platform import worker
    path = make_gdb(isolated / "sample.gdb", region)
    archive = isolated / "data.zip"
    archive.write_bytes(zip_gdb(path))
    job_id = add_job(region, archive, worker.digest(archive))
    monkeypatch.setattr(worker.storage, "get", lambda key, dest: shutil.copyfile(key, dest))
    results = isolated / "objects"
    results.mkdir()
    monkeypatch.setattr(worker.storage, "put", lambda path, key, mime: shutil.copyfile(path, results / path.name))
    worker.run.run(job_id)
    with session() as db:
        job = db.get(Job, job_id)
        assert job.status == "succeeded", job.error
        assert job.attempts == 1 and job.elapsed > 0
        assert set(job.outputs) == {"xlsx", "json"}
    assert json.loads((results / "report.json").read_text(encoding="utf-8")) == check(path, "units", region)
    workbook = load_workbook(results / "report.xlsx", data_only=False)
    assert workbook.sheetnames == ["汇总", "错误图斑汇总", "土种质地多样性"]
    expected_formula = '=IFERROR(B15/B16,"")' if region == "demo_b" else "=B12/B13"
    cell = "B17" if region == "demo_b" else "B14"
    assert workbook["汇总"][cell].value == expected_formula
    cached = load_workbook(results / "report.xlsx", data_only=True)["汇总"][cell].value
    assert cached == check(path, "units", region)["县域平均等级"][0]["平均等级"]
    # Duplicate deliveries never execute a completed job again.
    worker.run.run(job_id)
    with session() as db:
        assert db.get(Job, job_id).attempts == 1


def test_corrupt_input_is_failed_and_private(isolated, monkeypatch):
    from quality_platform import worker
    archive = isolated / "bad.zip"
    archive.write_bytes(b"not a ZIP")
    job_id = add_job("demo_b", archive, worker.digest(archive))
    monkeypatch.setattr(worker.storage, "get", lambda key, dest: shutil.copyfile(key, dest))
    worker.run.run(job_id)
    with session() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and job.error == "ZIP_INVALID"
        assert job.finished_at


def test_transient_storage_retries_and_recovery(isolated, monkeypatch):
    from quality_platform import worker
    archive = isolated / "data.zip"
    archive.write_bytes(b"synthetic")
    job_id = add_job("demo_b", archive, worker.digest(archive))
    monkeypatch.setattr(worker.storage, "get", lambda *_: (_ for _ in ()).throw(EndpointConnectionError(endpoint_url="redacted")))
    monkeypatch.setattr(worker.run, "retry", lambda **kw: (_ for _ in ()).throw(Retry()))
    with pytest.raises(Retry):
        worker.run.run(job_id)
    with session() as db:
        job = db.get(Job, job_id)
        assert job.status == "retrying" and job.attempts == 1
        job.status = "running"
        job.started_at = utcnow() - timedelta(days=1)
        db.commit()
    worker.recover.run()
    with session() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and job.error == "WORKER_LOST"


def test_retry_budget_survives_republished_messages(isolated, monkeypatch):
    from quality_platform import worker
    archive = isolated / "data.zip"
    archive.write_bytes(b"synthetic")
    job_id = add_job("demo_b", archive, worker.digest(archive))
    monkeypatch.setattr(worker.storage, "get", lambda *_: (_ for _ in ()).throw(EndpointConnectionError(endpoint_url="redacted")))
    monkeypatch.setattr(worker.run, "retry", lambda **kw: (_ for _ in ()).throw(Retry()))
    for _ in range(2):
        with pytest.raises(Retry):
            worker.run.run(job_id)
    worker.run.run(job_id)
    with session() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and job.attempts == 3 and job.retry_count == 2
