import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


def synthetic_frame(region):
    from quality_platform.engine import REGIONS, rule_info
    config = rule_info(region)["config"]
    module = REGIONS[region][2]
    row = {key: 1 for key in config["required_fields"]}
    row.update(YJNYQ=REGIONS[region][0], EJNYQ=REGIONS[region][1], TZ="合成土种",
               PXZQMC="合成省", CXZQMC="合成市", XZQMC="合成县", TXZQMC="合成镇", XZCMC="合成村",
               GDPCMJ=100.0, YXTCHD=80.0, TRRZ=1.2, OM=20.0, AP=20.0, AK=150.0, PH=6.5, HBGD=1000.0, GCHD=20.0)
    for raw, spec in config["memberships"].items():
        if spec["type"] == "concept":
            row[raw] = next(iter(spec["mapping"]))
        row[spec["membership_field"]] = module.membership(row[raw], spec)
    row["PJZHZS"] = sum(row[field] * weight for field, weight in config["weights"].items())
    row["ZLDJ"] = next(t["grade"] for t in config["grade_thresholds"] if t["lower"] is None or row["PJZHZS"] >= t["lower"])
    return pd.DataFrame([row])


def make_gdb(path, region):
    import pyogrio.raw
    frame = synthetic_frame(region)
    pyogrio.raw.write(path, None, [frame[col].to_numpy() for col in frame], list(frame.columns),
                      layer="units", driver="OpenFileGDB", layer_options={"TARGET_ARCGIS_VERSION": "ARCGIS_PRO_3_2_OR_LATER"})
    return path


def zip_gdb(path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zipped:
        for file in path.rglob("*"):
            if file.is_file():
                zipped.write(file, str(file.relative_to(path.parent)))
    return buf.getvalue()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    from quality_platform import db
    from quality_platform.settings import settings
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.sqlite'}")
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    settings.cache_clear()
    db.engine.cache_clear()
    db.Base.metadata.create_all(db.engine())
    yield tmp_path
    db.engine().dispose()
    db.engine.cache_clear()
    settings.cache_clear()


@pytest.fixture
def api_client(isolated, monkeypatch):
    from fastapi.testclient import TestClient
    from quality_platform import api
    from quality_platform.settings import settings
    monkeypatch.setattr(api, "enqueue", lambda _: None)
    with TestClient(api.app) as client:
        client.headers["Authorization"] = "Bearer " + settings().api_key.get_secret_value()
        yield client
