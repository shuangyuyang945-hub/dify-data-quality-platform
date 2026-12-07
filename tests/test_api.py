import io
import zipfile
from uuid import uuid4

import pytest
from quality_platform.db import Input, Job, session
from quality_platform.settings import settings


def test_auth_validation_rules_and_errors(api_client):
    client = api_client
    assert client.get("/health/live").status_code == 200
    assert client.get("/rules", headers={"Authorization": "Bearer bad"}).status_code == 401
    assert {x["region"] for x in client.get("/rules").json()} == {"demo_a", "demo_b"}
    bad = client.post("/jobs", json={"input_id": "private-path", "region": "other", "layer": "x"})
    assert bad.status_code == 422 and "private-path" not in bad.text
    assert client.get(f"/jobs/{uuid4()}").status_code == 404
    assert client.post("/jobs", json={"input_id": str(uuid4()), "region": "demo_b", "layer": "units"}).status_code == 404
    assert client.post("/inputs/shared", json={"root_id": "unknown", "relative_path": "x.gdb"}).status_code == 422


def test_upload_and_persistent_job(api_client, monkeypatch):
    from quality_platform import api
    saved = {}
    monkeypatch.setattr(api.storage, "put", lambda path, key, mime: saved.update({key: path.read_bytes()}))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sample.gdb/gdb", "synthetic")
    upload = api_client.post("/inputs/upload", files={"file": ("sample.zip", buf.getvalue())})
    assert upload.status_code == 201 and saved
    job = api_client.post("/jobs", json={"input_id": upload.json()["input_id"], "region": "demo_b", "layer": "units"})
    assert job.status_code == 202
    job_id = job.json()["job_id"]
    assert api_client.get(f"/jobs/{job_id}").json()["status"] == "queued"
    assert api_client.get(f"/jobs/{job_id}/results").status_code == 409
    assert api_client.post(f"/jobs/{job_id}/retry").status_code == 409
    # New SQLAlchemy session proves durable read, not an in-process task dictionary.
    with session() as db:
        db.get(Job, job_id).status = "failed"
        db.commit()
    assert api_client.post(f"/jobs/{job_id}/retry").status_code == 202


def test_upload_limits(api_client, monkeypatch):
    assert api_client.post("/inputs/upload", files={"file": ("x.exe", b"x")}).status_code == 422
    assert api_client.post("/inputs/upload", files={"file": ("x.zip", b"bad")}).status_code == 422
    monkeypatch.setattr(settings(), "max_upload_bytes", 2)
    assert api_client.post("/inputs/upload", files={"file": ("x.zip", b"long")}).status_code == 413


def test_queue_failure_is_durable(api_client, monkeypatch):
    from quality_platform import api
    source_id = str(uuid4())
    with session() as db:
        db.add(Input(id=source_id, kind="zip", locator={"object_key": "synthetic"}))
        db.commit()
    monkeypatch.setattr(api, "enqueue", lambda _: (_ for _ in ()).throw(ConnectionError()))
    result = api_client.post("/jobs", json={"input_id": source_id, "region": "demo_a", "layer": "units"})
    assert result.status_code == 202 and result.json()["message"] == "QUEUE_DELAYED_AUTO_RECOVERY"
    state = api_client.get('/jobs/' + result.json()["job_id"]).json()
    assert state["status"] == "queued"
    assert state["events"][0]["status"] == "queued"
