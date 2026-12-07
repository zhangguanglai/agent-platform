#!/usr/bin/env python3
"""closure_watch.py 的纯函数回归：不触碰平台，只喂合成事件。

覆盖 `suspended`（推理挂起）与 `no_progress`（无活动）的判定边界，避免把正常长推理
误报成卡住，也避免把挂起漏成“健康空闲”。

用法：python scripts/test_closure_watch.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import closure_watch as cw  # noqa: E402

NOW = datetime.now(timezone.utc)
ACTIVE = {
    "id": "exec-x",
    "status": "in_progress",
    "assignedTo": "@chipdeep-python-dev:matrix-local.agentteams.io:18080",
    "assignedAt": (NOW - timedelta(minutes=25)).isoformat(timespec="seconds").replace("+00:00", "Z"),
}


def ev(kind: str, minutes_ago: float) -> dict:
    stamp = (NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {"event": kind, "timestamp": stamp}


CASES = [
    ("silent after begin", [ev("inference.begin", 20)], True),
    ("begin then tool", [ev("inference.begin", 20), ev("tool.begin", 19)], False),
    ("begin within window", [ev("inference.begin", 3)], False),
    ("second begin is the one that counts",
     [ev("inference.begin", 40), ev("tool.begin", 39), ev("inference.end", 38), ev("inference.begin", 25)], True),
    ("begin then end", [ev("inference.begin", 20), ev("inference.end", 19)], False),
    ("no begin at all", [ev("tool.begin", 20)], False),
]

CLASSIFY = [
    ("silent node", [ev("inference.begin", 25)], ["suspended"]),
    ("stale activity", [ev("inference.begin", 25), ev("tool.begin", 24)], ["no_progress"]),
    ("active node", [ev("inference.begin", 25), ev("tool.begin", 2)], []),
]


def main() -> int:
    failures = 0
    for name, events, want_suspended in CASES:
        got = cw.suspension(events)
        ok = (got is not None) == want_suspended
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'} suspension/{name}: {got}")

    for name, events, want in CLASSIFY:
        reasons, _ = cw.classify(ACTIVE, {}, 10, events)
        ok = reasons == want
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'} classify/{name}: {reasons}")

    done = cw.classify({**ACTIVE, "status": "completed"}, {}, 10, [ev("inference.begin", 25)])[0]
    ok = done == []
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} classify/terminal: {done}")

    print("RESULT", "OK" if failures == 0 else f"FAILED {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
