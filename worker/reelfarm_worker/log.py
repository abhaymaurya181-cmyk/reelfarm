"""One JSON object per line on stdout: easy to read in kubectl logs and to ship later."""

import json
import sys
from datetime import datetime, timezone


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def event(name: str, **fields) -> None:
    from .tracing import trace_id  # late import: tracing imports nothing from here
    tid = trace_id()
    extra = {"trace_id": tid} if tid else {}
    print(json.dumps({"ts": now(), "event": name, **fields, **extra}), file=sys.stdout, flush=True)
