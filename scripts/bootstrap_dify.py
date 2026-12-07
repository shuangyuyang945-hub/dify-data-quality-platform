"""Initialize only the dedicated local Dify instance and import the two workflows.

Secrets stay in memory or ignored local files; never print credentials/DSL bodies.
"""
import base64
import json
import secrets
from contextlib import closing
from pathlib import Path

import httpx
import yaml

from quality_platform.settings import settings

ROOT = Path(__file__).resolve().parents[1]
private = ROOT / ".local/dify-admin.json"
base = "http://127.0.0.1:18081"


def console():
    client = httpx.Client(base_url=base, trust_env=False, timeout=120)
    status = client.get("/console/api/setup")
    status.raise_for_status()
    if status.json()["step"] == "not_started":
        if not private.exists():
            with private.open("x", encoding="utf-8") as output:
                json.dump({"email": "platform-admin@example.com", "password": "Aa1!" + secrets.token_urlsafe(24)}, output)
        identity = json.loads(private.read_text())
        result = client.post("/console/api/setup", json={**identity, "name": "Platform Admin", "language": "zh-Hans"})
        if result.status_code != 201:
            raise RuntimeError(f"DIFY_SETUP_HTTP_{result.status_code}")
    if not private.exists():
        raise RuntimeError("EXISTING_DIFY_REQUIRES_OWNER_LOGIN")
    identity = json.loads(private.read_text())
    response = client.post("/console/api/login", json={"email": identity["email"],
        "password": base64.b64encode(identity["password"].encode()).decode(), "remember_me": True})
    if response.status_code != 200 or response.json().get("result") != "success":
        raise RuntimeError(f"DIFY_LOGIN_HTTP_{response.status_code}")
    for cookie in client.cookies.jar:
        if "csrf" in cookie.name.lower():
            client.headers["X-CSRF-Token"] = cookie.value
    return client


def main():
    configured = ROOT / ".local/dify-apps.json"
    if configured.exists():
        raise RuntimeError("APPS_ALREADY_IMPORTED: refusing to create duplicates")
    evidence = {}
    with closing(console()) as client:
        for name in ["submit", "query"]:
            doc = yaml.safe_load((ROOT / "dify" / f"{name}.yml").read_text(encoding="utf-8"))
            for variable in doc["workflow"]["environment_variables"]:
                if variable["name"] == "API_TOKEN":
                    variable["value"] = settings().api_key.get_secret_value()
            response = client.post("/console/api/apps/imports", json={"mode": "yaml-content",
                "yaml_content": yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)})
            if response.status_code >= 400:
                # Error details may contain submitted DSL secrets; save privately only.
                (ROOT / ".local/dify-import-error.json").write_text(response.text)
                raise RuntimeError(f"DIFY_IMPORT_HTTP_{response.status_code}")
            result = response.json()
            if result["status"] not in ("completed", "completed-with-warnings"):
                raise RuntimeError("DIFY_IMPORT_INCOMPLETE")
            app_id = result["app_id"]
            publish = client.post(f"/console/api/apps/{app_id}/workflows/publish", json={})
            if publish.status_code != 200:
                (ROOT / ".local/dify-publish-error.json").write_text(publish.text)
                raise RuntimeError(f"DIFY_PUBLISH_HTTP_{publish.status_code}")
            evidence[name] = {"app_id": app_id, "imported": True, "published": True}
            print(name, "imported and published")
    configured.write_text(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
