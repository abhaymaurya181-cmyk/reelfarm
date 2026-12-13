"""One JSON object per line on stdout: easy to read in kubectl logs and to ship later."""

import json
import sys
from datetime import datetime, timezone


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def event(name: str, **fields) -> None:
    print(json.dumps({"ts": now(), "event": name, **fields}), file=sys.stdout, flush=True)
