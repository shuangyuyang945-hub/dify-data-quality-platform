import hashlib
import json
from pathlib import Path

import pytest

from quality_platform.engine import CheckError, REGIONS, check, rule_info
from conftest import make_gdb, synthetic_frame


def test_frozen_sources_unmodified():
    root = Path(__file__).parents[1]
    manifest = json.loads((root / "quality_platform/rules/frozen-sha256.json").read_text())
    for path, digest in manifest.items():
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("region", REGIONS)
def test_gdb_and_dataframe_exact_result(tmp_path, region):
    data = make_gdb(tmp_path / "sample.gdb", region)
    actual = check(data, "units", region)
    module = REGIONS[region][2]
    original = module.run_checks(module.load_frame(data, "units"), rule_info(region)["config"])
    assert actual == original
    assert actual["汇总"][0]["数值"] == 1
    with pytest.raises(CheckError, match="REGION_MISMATCH"):
        check(data, "units", "demo_b" if region == "demo_a" else "demo_a")


def test_unknown_region():
    with pytest.raises(CheckError, match="UNKNOWN_REGION"):
        rule_info("other")
