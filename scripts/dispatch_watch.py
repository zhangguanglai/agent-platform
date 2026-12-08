"""Dispatch watchdog: find tasks that are stuck before any room/DAG exists.

Why this exists
---------------
The platform has no trigger for `agent:ready` issues (see runbooks/intake-automation.md).
Even after a human runs `intake.py --pull --apply`, the Manager may create the main
task and then nothing happens: the Leader is asleep, or its DSH turn is rejected, so
the task sits in `planned` with `room_id=null` forever. Nothing detects that.

This script reads the task list, finds main tasks that claim to be planned/assigned
but have no room and no children after N minutes, and (with --apply) wakes the
assigned worker once. It always writes an evidence file so the failure is auditable.

Exit codes: 0 = nothing stuck, 3 = stuck tasks found (useful for scheduled alerting).

Usage:
  python scripts/dispatch_watch.py                    # report only
  python scripts/dispatch_watch.py --minutes 5 --apply
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTROLLER = "agentteams-controller"


def docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True)


def agt(*args: str) -> subprocess.CompletedProcess:
    return docker("exec", CONTROLLER, "agt", *args)


def tasks() -> list[dict]:
    proc = agt("get", "tasks", "-o", "json")
    if proc.returncode != 0:
        raise SystemExit("agt get tasks failed: " + proc.stderr.decode("utf-8", "replace")[-300:])
    data = json.loads(proc.stdout.decode("utf-8-sig"))
    return data.get("tasks", []) if isinstance(data, dict) else data


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def short_name(assigned: str | None) -> str | None:
    if not assigned:
        return None
    return assigned.split(":")[0].lstrip("@")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=10)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    rows = tasks()
    now = datetime.now(timezone.utc)
    mains = [row for row in rows if row.get("task_kind") == "main"]
    children = {}
    for row in rows:
        if row.get("task_kind") != "main" and row.get("main_task_id"):
            children.setdefault(row["main_task_id"], []).append(row)

    stuck = []
    for task in mains:
        if task.get("status") not in {"planned", "assigned"}:
            continue
        created = parse_time(task.get("created_at") or task.get("createdAt"))
        age = (now - created).total_seconds() / 60 if created else None
        if age is not None and age < args.minutes:
            continue
        if children.get(task["task_id"]):
            continue
        stuck.append(
            {
                "task_id": task["task_id"],
                "title": task.get("title"),
                "status": task.get("status"),
                "assigned": task.get("assigned_to") or task.get("assignedTo"),
                "room": bool(task.get("room_id")),
                "age_min": round(age, 1) if age is not None else None,
                "created_at": task.get("created_at") or task.get("createdAt"),
            }
        )

    for row in stuck:
        print(f"STUCK {row['task_id']} {row['status']} age={row['age_min']}m assigned={row['assigned']} title={row['title']}")
        name = short_name(row["assigned"])
        if args.apply and name:
            for phase in ("sleep", "wake"):
                proc = agt("worker", phase, "--name", name)
                print(f"  worker {phase} {name} rc={proc.returncode}")
            row["woke"] = True

    out = ROOT / "evals" / "results" / f"dispatch-watch-{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "generated_at": now.isoformat().replace("+00:00", "Z"),
                "minutes": args.minutes,
                "apply": args.apply,
                "mains": len(mains),
                "stuck": stuck,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"evidence -> {out.relative_to(ROOT)}")
    return 3 if stuck else 0


if __name__ == "__main__":
    sys.exit(main())
