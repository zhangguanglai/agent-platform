#!/usr/bin/env python3
"""Keep task sandboxes seeded with the business repo (A+ workspace bridge).

Problem: DSH runs a task node inside `<agent>/shared/tasks/<exec-id>/workspace`, and that
directory is the sandbox root. A repo copied to `/workspace/<name>` is invisible to the
agent, so nodes that need the code submit BLOCKED ("no such directory").

This watcher polls running workers for new `shared/tasks/<exec>/workspace` directories and
seeds each one with a fresh copy of the repo (plus `./.pylibs` pytest when asked), before
the node gets far enough to conclude the repo is missing.

Usage:
    python scripts/watch_task_sandbox.py --pytest --max-seconds 3600
    python scripts/watch_task_sandbox.py --once          # seed what exists right now
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

import repo_sync as rs

ROOT = Path(__file__).resolve().parents[1]


def exec_ids(worker: str) -> list[str]:
    agent = rs.agent_name(worker)
    listed = rs.docker("exec", worker, "sh", "-c",
                       f"ls {rs.AGENT_FS}/{agent}/shared/tasks 2>/dev/null")
    return [line.strip() for line in (listed.stdout or "").splitlines() if line.strip().startswith("exec-")]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Seed task sandboxes with the business repo.")
    parser.add_argument("--repo", default=r"D:\MyWorkspace\chip-deep")
    parser.add_argument("--name", default="")
    parser.add_argument("--workers", default="all")
    parser.add_argument("--pytest", action="store_true", help="also install pytest into ./.pylibs")
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--max-seconds", type=float, default=0, help="0 = run until Ctrl+C")
    parser.add_argument("--once", action="store_true", help="seed existing sandboxes and exit")
    parser.add_argument("--skip-existing", action="store_true",
                        help="treat a sandbox that already has .repo-sync/<name>.head as seeded")
    args = parser.parse_args(argv)

    repo = Path(args.repo)
    if not repo.is_dir():
        print(f"[FAIL] repo not found: {repo}")
        return 1
    name = args.name or repo.name

    targets = rs.workers() if args.workers == "all" else [
        f"{rs.WORKER_PREFIX}{w}" if not w.startswith(rs.WORKER_PREFIX) else w
        for w in args.workers.split(",")
    ]
    if not targets:
        print("[FAIL] no worker containers found")
        return 1

    tarball = rs.pack_repo(repo, name, rs.DEFAULT_EXCLUDES)
    print(f"packed {name}: {tarball.stat().st_size / (1024 * 1024):.1f} MB -> {tarball}")

    wheels = ROOT / ".tmp" / "wheels"
    if args.pytest and not wheels.is_dir():
        print(f"[FAIL] wheels not found: {wheels}")
        return 1

    started = time.time()
    seeded: set[tuple[str, str]] = set()
    check = rs.Checks()
    try:
        while True:
            for worker in targets:
                for exec_id in exec_ids(worker):
                    key = (worker, exec_id)
                    if key in seeded:
                        continue
                    if args.skip_existing and rs.docker(
                        "exec", worker, "sh", "-c",
                        f"test -f {rs.exec_workspace(worker, exec_id)}/.repo-sync/{name}.head",
                    ).returncode == 0:
                        seeded.add(key)
                        continue
                    before_errors = check.errors
                    check.ok(f"new sandbox {exec_id[:16]} on {worker}")
                    rs.sync_exec(check, worker, tarball, name, exec_id,
                                 wheels if args.pytest else None)
                    if check.errors == before_errors:
                        seeded.add(key)
                    else:
                        print(f"  [retry] {exec_id[:16]} on {worker}: seeding failed, will retry")
            if args.once:
                break
            if args.max_seconds and time.time() - started > args.max_seconds:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nstopped by user")
    finally:
        shutil.rmtree(tarball.parent, ignore_errors=True)

    print(f"\nRESULT {'FAIL' if check.errors else 'OK'}: seeded {len(seeded)} sandbox(es)")
    return 0 if check.errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
