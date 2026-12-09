#!/usr/bin/env python
"""Reset a Worker's local Matrix consumer state to recover a poisoned session.

Symptom this repairs (see runbooks/agentteams-dsh.md and HANDOFF item 40):
a Worker keeps logging

    matrix.failed ... (HTTP 409) worker runtime state changed
    matrix.poisoned_abandon_failed ... backfill or verify the room's
    missing history before new inference

and never processes new messages again, even after the container is
recreated. The durable cause is the local consumer snapshot: it pins
`consumers`/`rooms`/`pending` from a *previous* runtime start, so every
recovery attempt conflicts with the Controller's current execution record
and the bridge never advances.

Clearing those three collections (keeping schema_version/kind/member_prefix/
active_start) makes the bridge register a new native consumer, which
re-syncs the room and resolves the history gate. Verified on 2026-12-09:
chipdeep-lead processed a probe message 60s after the reset, exit_code 0.

Usage:
    python scripts/reset_matrix_state.py --worker chipdeep-lead --dry-run
    python scripts/reset_matrix_state.py --worker tradingagents-verifier --apply

The backup of the replaced snapshot is written under
evals/results/recovery/<worker>-state-<utc>.json before any change.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import subprocess
import sys

STATE = "/root/agentteams-fs/agents/{name}/runtime/matrix/state.json"
CLEARED = ("pending", "consumers", "rooms")


def sh(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise SystemExit("command failed: %s\n%s\n%s" % (" ".join(args), result.stdout, result.stderr))
    return result


def container(worker: str) -> str:
    names = sh(["docker", "ps", "--filter", "name=agentteams-worker-%s" % worker, "--format", "{{.Names}}"]).stdout.split()
    exact = [n for n in names if n == "agentteams-worker-%s" % worker]
    if not exact:
        raise SystemExit("container for worker %r not running" % worker)
    return exact[0]


def read_state(box: str, worker: str) -> dict:
    raw = sh(["docker", "exec", box, "cat", STATE.format(name=worker)]).stdout
    start = raw.find("{")
    if start < 0:
        raise SystemExit("state file is not JSON: %s" % raw[:200])
    return json.loads(raw[start:])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--worker", required=True, help="Worker name, e.g. chipdeep-lead")
    parser.add_argument("--apply", action="store_true", help="write the reset snapshot and restart")
    parser.add_argument("--no-restart", action="store_true", help="with --apply, skip the container restart")
    parser.add_argument("--dry-run", action="store_true", help="describe what would change (default)")
    args = parser.parse_args()

    box = container(args.worker)
    state = read_state(box, args.worker)
    summary = {key: len(state.get(key) or []) for key in CLEARED}
    print("worker   : %s (%s)" % (args.worker, box))
    print("active   : %s" % json.dumps(state.get("active_start"), ensure_ascii=False))
    print("clear    : " + ", ".join("%s=%d" % (k, v) for k, v in summary.items()))
    if args.dry_run or not args.apply:
        print("dry-run  : no change written (pass --apply)")
        return 0

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = pathlib.Path("evals/results/recovery")
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / ("%s-state-%s.json" % (args.worker, stamp))
    backup.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print("backup   : %s" % backup)

    reset = {key: state.get(key) for key in ("schema_version", "kind", "member_prefix", "active_start")}
    for key in CLEARED:
        reset[key] = [] if key == "pending" else {}
    local = pathlib.Path("evals/results/recovery") / ("%s-state-%s.reset.json" % (args.worker, stamp))
    local.write_text(json.dumps(reset, ensure_ascii=False), encoding="utf-8")
    sh(["docker", "cp", str(local), "%s:%s" % (box, STATE.format(name=args.worker))])
    print("written  : %s" % STATE.format(name=args.worker))

    if not args.no_restart:
        sh(["docker", "restart", box])
        print("restart  : %s" % box)
    print("done     : watch `docker logs %s` for runtime.ready and inference.begin" % box)
    return 0


if __name__ == "__main__":
    sys.exit(main())
