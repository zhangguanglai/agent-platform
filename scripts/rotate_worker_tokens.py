"""Keep worker bearer tokens ahead of their expiry.

Why this exists
---------------
`agentteams-controller` mints a Kubernetes-style service-account JWT for every
worker and drops it at `/var/run/secrets/agentteams/token` (docker volume
`agentteams-worker-<name>-auth`). The token carries `exp - iat = 3600` seconds
and nothing in the stack renews it while the container lives (see HANDOFF
§6.1 item 35 for the incident).

Once the token expires, `lib/task_recovery.py` turns every recovery request
into `HTTP 401`, `matrix_bridge` keeps retrying the same pending message, and
the worker becomes dispatch-dead until someone recreates its container.

What this does
--------------
Reads each worker's token `exp`, and for tokens under `--threshold` seconds it
recreates the worker through `agt update worker --name <w> --image <current>`
(inside the controller container). Recreation is the only supported way to
mint a fresh token without touching upstream code, so this is the L3
operational workaround: cheap, reversible, and it never touches task data.

Safety
------
- Dry run by default; `--apply` is required to recreate anything.
- Skips a worker whose team has a task `in_progress` unless `--force` is given,
  because recreation interrupts the in-flight session.
- `--max-per-run` (default 2) bounds how many containers are recycled at once.
- Never prints token contents; only `exp` and the short JWT id.

Usage
-----
    python scripts/rotate_worker_tokens.py --dry-run
    python scripts/rotate_worker_tokens.py --apply --threshold 900
    python scripts/rotate_worker_tokens.py --apply --workers chipdeep-lead
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTROLLER = "agentteams-controller"
TOKEN_PATH = "/var/run/secrets/agentteams/token"


def run(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")


def list_workers() -> list[dict]:
    proc = run(["docker", "exec", CONTROLLER, "agt", "get", "workers", "-o", "json"])
    text = (proc.stdout or "").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise SystemExit(f"cannot parse `agt get workers -o json`: {text[:200]}")
    items = data.get("workers") or data.get("items") or data
    if isinstance(items, dict):
        items = items.get("items", [])
    return [w for w in items if isinstance(w, dict) and w.get("name")]


def _read_token(name: str) -> str:
    """Read the token from a running worker, else from its auth volume."""
    container = f"agentteams-worker-{name}"
    proc = run(["docker", "exec", container, "cat", TOKEN_PATH])
    token = (proc.stdout or "").strip()
    if token:
        return token
    image = container_image(name)
    if not image:
        return ""
    proc = run(
        [
            "docker", "run", "--rm",
            "-v", f"agentteams-worker-{name}-auth:/auth:ro",
            "--entrypoint", "sh", image,
            "-c", "cat /auth/token",
        ],
        timeout=180,
    )
    return (proc.stdout or "").strip()


def token_claims(name: str) -> dict | None:
    """Decode the worker token's claims without ever printing the token."""
    token = _read_token(name)
    if not token or token.count(".") != 2:
        return None
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return None


def container_image(name: str) -> str:
    proc = run(["docker", "inspect", f"agentteams-worker-{name}", "--format", "{{.Config.Image}}"])
    return (proc.stdout or "").strip()


def team_has_active_task(team: str | None) -> bool:
    """True when the team has an in_progress task (recreation would cut it off)."""
    if not team:
        return False
    proc = run(["docker", "exec", CONTROLLER, "agt", "get", "tasks", "--team", team])
    if proc.returncode != 0:
        return False
    try:
        data = json.loads((proc.stdout or "").strip() or "{}")
    except json.JSONDecodeError:
        return False
    items = data.get("items") or data.get("tasks") or []
    return any((t or {}).get("status") == "in_progress" for t in items)


def refresh(name: str, image: str) -> dict:
    before = token_claims(name)
    proc = run(
        ["docker", "exec", CONTROLLER, "agt", "update", "worker", "--name", name, "--image", image],
        timeout=300,
    )
    time.sleep(6)
    after = token_claims(name)
    return {
        "worker": name,
        "ok": proc.returncode == 0 and bool(after),
        "output": ((proc.stdout or "") + (proc.stderr or "")).strip()[:200],
        "exp_before": (before or {}).get("exp"),
        "exp_after": (after or {}).get("exp"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="actually recreate workers (default: report only)")
    parser.add_argument("--threshold", type=int, default=900, help="refresh when fewer seconds remain (default 900)")
    parser.add_argument("--workers", nargs="*", help="limit to these worker names")
    parser.add_argument("--max-per-run", type=int, default=2, help="cap on recreations per run (default 2)")
    parser.add_argument("--force", action="store_true", help="recreate even when the team has an in_progress task")
    parser.add_argument(
        "--busy-floor",
        type=int,
        default=900,
        help="with --force, still defer a busy team until this many seconds remain (default 900)",
    )
    parser.add_argument("--output", help="write the JSON report here instead of stdout only")
    args = parser.parse_args()

    now = int(time.time())
    workers = list_workers()
    if args.workers:
        wanted = set(args.workers)
        workers = [w for w in workers if w.get("name") in wanted]

    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "threshold": args.threshold, "workers": []}
    actions: list[str] = []

    for worker in workers:
        name = worker["name"]
        team = worker.get("team") or (worker.get("spec") or {}).get("team")
        claims = token_claims(name)
        if not claims:
            report["workers"].append({"worker": name, "status": "no-token"})
            continue
        remaining = int(claims.get("exp", 0)) - now
        row = {
            "worker": name,
            "team": team,
            "exp": claims.get("exp"),
            "remaining_s": remaining,
            "state": "fresh" if remaining > args.threshold else "expired" if remaining <= 0 else "expiring",
        }
        report["workers"].append(row)
        if remaining > args.threshold:
            continue
        if team_has_active_task(team) and remaining > args.busy_floor:
            row["action"] = "deferred-active-task"
            continue
        if not args.force and team_has_active_task(team):
            row["action"] = "skipped-active-task"
            continue
        actions.append(name)

    applied = []
    if args.apply:
        for name in actions[: args.max_per_run]:
            image = container_image(name)
            if not image:
                applied.append({"worker": name, "ok": False, "output": "container image not found"})
                continue
            result = refresh(name, image)
            applied.append(result)
            report["workers"] = [
                {**row, "action": "refreshed" if row["worker"] == name else row.get("action")}
                for row in report["workers"]
            ]
    else:
        for row in report["workers"]:
            if row["worker"] in actions:
                row["action"] = "would-refresh"

    report["applied"] = applied
    report["deferred"] = [n for n in actions if n not in {a["worker"] for a in applied}]
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
