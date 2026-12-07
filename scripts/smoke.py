"""Exercise actual services with visibly synthetic FileGDB data, never county data."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from conftest import make_gdb, zip_gdb
from quality_platform.engine import check
from quality_platform.settings import settings

parser = argparse.ArgumentParser()
parser.add_argument("--base-url", required=True)
args = parser.parse_args()
run_id = str(uuid4())
out = ROOT / ".local" / ("smoke-" + run_id)
out.mkdir(parents=True)
shared = ROOT / ".local" / "shared"
shared.mkdir(parents=True, exist_ok=True)
evidence = {"kind": "SYNTHETIC_SERVICE_E2E", "cases": []}
auth = {"Authorization": "Bearer " + settings().api_key.get_secret_value()}


def request(client, method, path, **kwargs):
    result = client.request(method, path, **kwargs)
    result.raise_for_status()
    return result.json()


def wait_job(client, job_id):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        state = request(client, "GET", "/jobs/" + job_id)
        if state["status"] in ("succeeded", "failed"):
            return state
        time.sleep(1)
    raise RuntimeError("SMOKE_JOB_TIMEOUT")


with httpx.Client(base_url=args.base_url, headers=auth, timeout=120, trust_env=False) as client:
    assert request(client, "GET", "/health/ready")["status"] == "ready"
    for region in ["demo_b", "demo_a"]:
        data = make_gdb(shared / f"synthetic-{region}-{run_id}.gdb", region)
        baseline = check(data, "units", region)
        for mode in ["zip", "shared"]:
            started = time.monotonic()
            if mode == "zip":
                source = request(client, "POST", "/inputs/upload", files={"file": ("synthetic.zip", zip_gdb(data), "application/zip")})
            else:
                source = request(client, "POST", "/inputs/shared", json={"root_id": "default", "relative_path": data.name})
            job = request(client, "POST", "/jobs", json={"input_id": source["input_id"], "region": region, "layer": "units"})
            state = wait_job(client, job["job_id"])
            assert state["status"] == "succeeded", state["error"]
            links = request(client, "GET", f'/jobs/{job["job_id"]}/results')
            for fmt, info in links["files"].items():
                response = httpx.get(info["url"], timeout=60, trust_env=False)
                response.raise_for_status()
                assert hashlib.sha256(response.content).hexdigest() == info["sha256"]
                destination = out / f"{region}-{mode}.{fmt}"
                destination.write_bytes(response.content)
                if fmt == "json":
                    assert response.json() == baseline
            evidence["cases"].append({"region": region, "mode": mode, "job_id": job["job_id"],
                "status": "succeeded", "seconds": time.monotonic() - started,
                "worker_seconds": state["elapsed_seconds"], "baseline_equal": True,
                "result_sha256": {fmt: x["sha256"] for fmt, x in links["files"].items()}})
        # Reuse valid registered input to test a failure without altering source data.
        job = request(client, "POST", "/jobs", json={"input_id": source["input_id"], "region": region, "layer": "missing-layer"})
        state = wait_job(client, job["job_id"])
        assert state["status"] == "failed" and state["error"]
        assert client.get(f'/jobs/{job["job_id"]}/results').status_code == 409
        evidence["cases"].append({"region": region, "mode": "missing-layer", "status": "failed", "error": state["error"]})
    assert client.post("/inputs/shared", json={"root_id": "default", "relative_path": "../outside.gdb"}).status_code == 422
    assert client.get("/rules", headers={"Authorization": "Bearer bad"}).status_code == 401
(out / "evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
print(json.dumps(evidence, indent=2))
