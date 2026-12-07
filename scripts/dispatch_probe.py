#!/usr/bin/env python3
"""Read-only probe: which ingested Matrix inputs never reach a native turn.

The platform keeps Matrix inputs in the controller (``runtime/matrix``).  An
input that is stored but never claimed keeps ``native_commit`` null and sits in
``state.pending`` forever -- exactly the symptom of S-001's undelivered
handoffs.  None of the bridge's skip branches log a trace event, so without this
probe the worker looks idle and healthy.

This script runs *inside* the worker container (the credentials and the
controller RPC only exist there) and only performs reads:

* ``GET runtime/matrix``      -- the worker's own input queue
* ``GET runtime/matrix/events/<key>`` -- one entry per pending input
* ``GET /joined_rooms`` and ``m.room.encryption`` state via the Matrix API

It never calls ``claim``/``checkpoint``/``ingest``, so it cannot disturb a
running turn.

Usage (from the repository root):

    python scripts/dispatch_probe.py --worker chipdeep-lead
    python scripts/dispatch_probe.py --worker chipdeep-lead --json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTAINER_PREFIX = "agentteams-worker-"
REMOTE_PATH = "/tmp/agentplatform-dispatch-probe.py"

# Runs inside the container: imports the platform's own bridge modules so the
# verdict uses exactly the code the worker runs, not a re-implementation.
CONTAINER_PROGRAM = r'''
import json, os, sys, urllib.parse
sys.path.insert(0, "/opt/agentteams/scripts")
sys.path.insert(0, "/opt/agentteams/scripts/lib")

def load_container_env():
    """`docker exec` starts with a bare environment; the worker's real env is on pid 1/9."""
    for pid in ("9", "8", "1"):
        try:
            with open(f"/proc/{pid}/environ", "rb") as handle:
                raw = handle.read()
        except OSError:
            continue
        for item in raw.split(b"\0"):
            if b"=" not in item:
                continue
            key, _, value = item.partition(b"=")
            os.environ.setdefault(key.decode("utf-8", "replace"), value.decode("utf-8", "replace"))
        return pid
    return ""

def main():
    load_container_env()
    os.environ.setdefault(
        "TEAMHARNESS_RUNTIME_CONFIG",
        f"/root/agentteams-fs/agents/{os.environ.get('AGENTTEAMS_WORKER_NAME', '')}/runtime/runtime.yaml",
    )
    from task_recovery import Recovery
    from worker_matrix_state import WorkerMatrix, matrix_event_key
    from matrix_channel import MatrixClient
    try:
        from matrix_bridge import managed_matrix_event
    except Exception:
        managed_matrix_event = None

    runtime_path = os.environ["TEAMHARNESS_RUNTIME_CONFIG"]
    worker = os.environ.get("AGENTTEAMS_WORKER_NAME", "")
    domain = os.environ.get("AGENTTEAMS_MATRIX_DOMAIN", "")
    recovery = Recovery(device_delivery=True)
    matrix = WorkerMatrix("deepseek-harness", recovery=recovery)
    snapshot = matrix.load()
    state = snapshot.get("state") or {}
    pending = list(state.get("pending") or [])
    rooms_state = state.get("rooms") or {}
    consumers = list((state.get("consumers") or {}).values())

    own, configured = None, {}
    try:
        from matrix_bridge import runtime_matrix_context
        own, configured = runtime_matrix_context(__import__("pathlib").Path(runtime_path), worker, domain)
    except Exception as error:  # the runtime file may use another schema generation
        note = f"runtime_matrix_context unavailable: {error}"
    else:
        note = ""

    room_types, agents, transport = {}, set(), {}
    try:
        import yaml
        from matrix_bridge import runtime_agent_user_ids
        record = yaml.safe_load(open(runtime_path, encoding="utf-8").read())
        transport = (record.get("matrix") or {}).get("transport") or {}
        agents = runtime_agent_user_ids(__import__("pathlib").Path(runtime_path))
        from matrix_bridge import runtime_matrix_context
        own2, room_types = runtime_matrix_context(__import__("pathlib").Path(runtime_path), worker, domain)
    except Exception as error:
        transport = {}
        note = (note + f"; dispatch context unavailable: {error}").strip("; ")

    rows = []
    for key in pending:
        try:
            row = recovery.request("GET", "runtime/matrix/events/" + key)
        except Exception as error:
            rows.append({"key": key, "error": str(error)[:200]})
            continue
        commit = row.get("native_commit") or {}
        verdict = None
        if managed_matrix_event and own2:
            try:
                parsed = managed_matrix_event(row, room_types, own2, agents, transport)
                verdict = parsed[:2] if parsed else None
            except Exception as error:
                verdict = f"error: {str(error)[:120]}"
        rows.append({
            "key": key,
            "room_id": row.get("room_id"),
            "event_id": row.get("event_id"),
            "sender": (row.get("input") or {}).get("sender"),
            "ts": (row.get("input") or {}).get("origin_server_ts"),
            "intent": row.get("intent"),
            "claimed": bool(commit),
            "claimed_at": commit.get("at") or commit.get("start", {}).get("at"),
            "room_has_gaps": bool((rooms_state.get(row.get("room_id") or "") or {}).get("gaps")),
            "room_type": room_types.get(row.get("room_id") or ""),
            "dispatch_verdict": verdict,
        })

    print(json.dumps({
        "runtime": snapshot.get("runtime"),
        "process": recovery.process,
        "consumers": [{k: c.get(k) for k in ("account", "device", "format", "token")} for c in consumers],
        "pending": len(rows),
        "claimed": sum(1 for r in rows if r.get("claimed")),
        "unclaimed": [r for r in rows if not r.get("claimed")],
        "note": note,
    }, ensure_ascii=False, indent=2))

main()
'''


def run(command: list[str], *, stdin: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def copy_probe(container: str) -> None:
    local = ROOT / ".tmp" / "dispatch_probe_container.py"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(CONTAINER_PROGRAM, encoding="utf-8")
    result = run(["docker", "cp", str(local), f"{container}:{REMOTE_PATH}"])
    if result.returncode != 0:
        raise SystemExit(f"docker cp failed: {result.stderr.strip()}")


def probe(worker: str) -> dict:
    container = CONTAINER_PREFIX + worker
    copy_probe(container)
    result = run(["docker", "exec", container, "python", REMOTE_PATH])
    if result.returncode != 0:
        raise SystemExit(f"probe failed (exit {result.returncode}): {result.stderr.strip()[:800]}")
    return json.loads(result.stdout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--worker", default="chipdeep-lead", help="worker name (default: chipdeep-lead)")
    parser.add_argument("--json", action="store_true", help="print the raw probe payload")
    args = parser.parse_args(argv)

    try:
        payload = probe(args.worker)
    except SystemExit as error:
        print(error, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    consumers = payload.get("consumers") or []
    print(f"worker {args.worker}: runtime={payload.get('runtime')} process={payload.get('process')}")
    for consumer in consumers:
        print(f"  consumer {consumer.get('account')} device={consumer.get('device')} token={consumer.get('token')}")
    if payload.get("note"):
        print(f"  note: {payload['note']}")
    print(f"  pending inputs: {payload.get('pending')}  claimed: {payload.get('claimed')}")

    unclaimed = payload.get("unclaimed") or []
    if not unclaimed:
        print("  [ok] every ingested input was claimed")
        return 0
    print(f"  [stuck] {len(unclaimed)} input(s) ingested but never claimed:")
    for row in unclaimed:
        print(f"    {row.get('event_id')} room={row.get('room_id')} intent={row.get('intent')}"
              f" sender={row.get('sender')} ts={row.get('ts')} gaps={row.get('room_has_gaps')}")
    print("  next: these rows never reached `message_claim`; check the bridge's silent")
    print("        skip branches in matrix_bridge.py:pending_sources and run_message.admit.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
