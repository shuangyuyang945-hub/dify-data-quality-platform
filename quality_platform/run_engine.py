"""Private subprocess boundary: emit safe error codes, never source content."""
import json
import sys
from pathlib import Path

from .engine import CheckError, check

try:
    result = check(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
except CheckError as exc:
    result = {"error": str(exc)}
except Exception:
    result = {"error": "DATA_READ_OR_CHECK_FAILED"}
Path(sys.argv[4]).write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf-8")
