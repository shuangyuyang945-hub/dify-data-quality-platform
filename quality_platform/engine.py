"""Stable interface around two independently frozen calculation implementations."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .frozen import demo_a, demo_b

RULES = Path(__file__).parent / "rules"
REGIONS = {
    "demo_a": ("合成分区", "合成规则 A", demo_a),
    "demo_b": ("合成分区", "合成规则 B", demo_b),
}


class CheckError(ValueError):
    pass


def rule_info(region: str) -> dict:
    if region not in REGIONS:
        raise CheckError("UNKNOWN_REGION")
    raw = (RULES / f"{region}-v1.json").read_bytes()
    return {"region": region, "name": REGIONS[region][1], "version": "v1",
            "sha256": hashlib.sha256(raw).hexdigest(), "config": json.loads(raw)}


def check(path: Path, layer: str, region: str) -> dict:
    info = rule_info(region)
    first, second, module = REGIONS[region]
    try:
        frame = module.load_frame(path, layer)
        if frame.empty:
            raise CheckError("EMPTY_LAYER")
        for field, expected in (("YJNYQ", first), ("EJNYQ", second)):
            if field not in frame or not frame[field].astype("string").str.strip().eq(expected).fillna(False).all():
                raise CheckError("REGION_MISMATCH")
        return module.run_checks(frame, info["config"])
    except SystemExit as exc:
        # Legacy code uses SystemExit for schema/rule validation; never kill a worker.
        raise CheckError("SCHEMA_OR_RULE_INVALID") from exc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--region", choices=REGIONS, required=True)
    parser.add_argument("--layer", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = check(args.input, args.layer, args.region)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
