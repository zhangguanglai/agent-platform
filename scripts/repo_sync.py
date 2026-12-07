#!/usr/bin/env python3
"""Sync a business repository into worker containers (option A of the workspace runbook).

Workers are Linux containers with no host bind mount and no egress, so they cannot
see `D:\\MyWorkspace\\chip-deep` and cannot `git clone`. This script packs a copy of
the repository on the host (excluding data/caches) and copies it into each worker.

Two destinations are supported:

- `--dest /workspace` (default): the container-level copy, used by tools that run as
  the container root (repo_bridge reads the worker copy from there).
- `--exec <exec-id>`: the **task sandbox**. DSH runs a node inside
  `<agent>/shared/tasks/<exec-id>/workspace`, and that directory is the sandbox root,
  so a repo at `/workspace/<name>` is invisible to the agent. This mode locates the
  worker that owns the execution and seeds `.../workspace/<name>` (plus `./.pylibs`
  when `--pytest` is given), which is what a task node can actually read.

The copy is per-container: it survives `sleep`/`wake`, but NOT a rebuild
(apply / image change). Re-run this script after any rebuild.

Usage:
    python scripts/repo_sync.py --repo D:\\MyWorkspace\\chip-deep --workers all --pytest
    python scripts/repo_sync.py --workers chipdeep-repo-analyst --status
    python scripts/repo_sync.py --exec exec-e77072bd3b3922aa35598ab095a36360 --pytest

Hard constraints: this never writes into the host repository and never touches
`data/`, token files or databases.
"""

from __future__ import annotations

import argparse
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXCLUDES = (
    "data",
    "backups",
    "releases",
    ".tmp",
    ".memsearch",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "*.db",
    "*.sqlite",
)
WORKER_PREFIX = "agentteams-worker-"
PYLIBS = "/opt/pylibs"
AGENT_FS = "/root/agentteams-fs/agents"
DEFAULT_DEPS = ("pytest",)


class Checks:
    def __init__(self) -> None:
        self.errors = 0

    def ok(self, msg: str) -> None:
        print(f"  [PASS] {msg}")

    def fail(self, msg: str) -> None:
        self.errors += 1
        print(f"  [FAIL] {msg}")


def docker(*args: str, stdin: bytes | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        input=None,
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )


def workers() -> list[str]:
    out = docker("ps", "--format", "{{.Names}}")
    return [n.strip() for n in out.stdout.splitlines() if n.strip().startswith(WORKER_PREFIX)]


def pack_repo(repo: Path, name: str, excludes: tuple[str, ...]) -> Path:
    out = Path(tempfile.mkdtemp(prefix="repo-sync-")) / f"{name}.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        for path in sorted(repo.iterdir()):
            if path.name in excludes or any(path.match(p) for p in excludes):
                continue
            tar.add(path, arcname=f"{name}/{path.name}", filter=_skip_heavy)
    return out


def _skip_heavy(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
    parts = set(info.name.split("/"))
    if parts & {"data", "backups", "releases", ".tmp",
                "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"}:
        return None
    if info.name.endswith((".db", ".sqlite")):
        return None
    return info


def sync_worker(check: Checks, worker: str, tarball: Path, name: str, dest: str) -> None:
    remote = f"/tmp/{name}.tar.gz"
    cp = docker("cp", str(tarball), f"{worker}:{remote}")
    if cp.returncode != 0:
        check.fail(f"{worker}: copy failed: {cp.stderr.strip()[:200]}")
        return
    script = (
        f"rm -rf {dest}/{name} && mkdir -p {dest} && tar -xzf {remote} -C {dest} && rm -f {remote} && "
        f"chmod -R u+w {dest}/{name} && "
        # the host checkout is CRLF (core.autocrlf), the blobs are LF; restoring from
        # the index makes the copy clean instead of 159 phantom modifications.
        f"git -C {dest}/{name} config core.autocrlf false && "
        f"git -C {dest}/{name} reset --hard HEAD >/dev/null 2>&1 || true && "
        # 记录同步时刻的 HEAD，repo_bridge 用它当 diff 基线，避免把工作区检出
        # 分支上既有的提交混进任务的补丁。
        f"mkdir -p /workspace/.repo-sync && "
        f"git -C {dest}/{name} rev-parse HEAD > /workspace/.repo-sync/{name}.head"
    )
    ex = docker("exec", worker, "sh", "-c", script, timeout=300)
    if ex.returncode != 0:
        check.fail(f"{worker}: extract failed: {ex.stderr.strip()[:200]}")
        return
    check.ok(f"{worker}: {name} -> {dest}/{name}")


def install_pytest(check: Checks, worker: str, wheels: Path,
                   deps: tuple[str, ...] = DEFAULT_DEPS) -> None:
    remote = "/tmp/wheels"
    docker("exec", worker, "sh", "-c", f"rm -rf {remote}")
    cp = docker("cp", str(wheels), f"{worker}:{remote}")
    if cp.returncode != 0:
        check.fail(f"{worker}: wheels copy failed")
        return
    cmd = (
        f"python -m pip install --no-index --find-links {remote} "
        f"--target {PYLIBS} {' '.join(deps)} -q 2>&1 | tail -3"
    )
    ex = docker("exec", worker, "sh", "-c", cmd, timeout=300)
    if ex.returncode != 0:
        check.fail(f"{worker}: deps install failed: {ex.stdout.strip()[:200]}")
        return
    check.ok(f"{worker}: {' '.join(deps)} -> {PYLIBS}")


def agent_name(worker: str) -> str:
    return worker[len(WORKER_PREFIX):] if worker.startswith(WORKER_PREFIX) else worker


def exec_workspace(worker: str, exec_id: str) -> str:
    return f"{AGENT_FS}/{agent_name(worker)}/shared/tasks/{exec_id}/workspace"


def locate_exec(check: Checks, exec_id: str, targets: list[str]) -> str | None:
    """Find the worker container that owns a task execution sandbox."""
    for worker in targets:
        probe = docker("exec", worker, "sh", "-c",
                       f"test -d {AGENT_FS}/{agent_name(worker)}/shared/tasks/{exec_id} && echo yes")
        if probe.returncode == 0 and "yes" in probe.stdout:
            return worker
    check.fail(f"execution {exec_id} not found on any of: {', '.join(targets)}")
    return None


def sync_exec(check: Checks, worker: str, tarball: Path, name: str, exec_id: str,
               wheels: Path | None = None, deps: tuple[str, ...] = DEFAULT_DEPS) -> None:
    """Seed the task sandbox (`shared/tasks/<exec>/workspace`) with the repo copy."""
    workspace = exec_workspace(worker, exec_id)
    remote = f"/tmp/{name}-{exec_id[:8]}.tar.gz"
    cp = docker("cp", str(tarball), f"{worker}:{remote}")
    if cp.returncode != 0:
        check.fail(f"{worker}: copy failed: {cp.stderr.strip()[:200]}")
        return
    script = (
        f"mkdir -p {workspace} && "
        f"rm -rf {workspace}/{name} && tar -xzf {remote} -C {workspace} && rm -f {remote} && "
        f"chmod -R u+w {workspace}/{name} && "
        f"git -C {workspace}/{name} config core.autocrlf false && "
        f"git -C {workspace}/{name} reset --hard HEAD >/dev/null 2>&1 || true; "
        f"mkdir -p {workspace}/.repo-sync /workspace/.repo-sync; "
        f"head=$(git -C {workspace}/{name} rev-parse HEAD) && "
        f"printf '%s\\n' \"$head\" > {workspace}/.repo-sync/{name}.head && "
        f"printf '%s\\n' \"$head\" > /workspace/.repo-sync/{name}.head && echo \"$head\""
    )
    ex = docker("exec", worker, "sh", "-c", script, timeout=300)
    if ex.returncode != 0:
        check.fail(f"{worker}: exec sync failed: {ex.stderr.strip()[:200]}")
        return
    head = (ex.stdout or "").strip().splitlines()[-1][:12] if ex.stdout.strip() else "?"
    check.ok(f"{worker}: {name} -> {workspace}/{name} @ {head}")

    if wheels is None:
        return
    remote_wheels = f"{workspace}/.wheels"
    docker("exec", worker, "sh", "-c", f"rm -rf {remote_wheels}")
    cp = docker("cp", str(wheels), f"{worker}:{remote_wheels}")
    if cp.returncode != 0:
        check.fail(f"{worker}: wheels copy failed")
        return
    cmd = (
        f"python -m pip install --no-index --find-links {remote_wheels} "
        f"--target {workspace}/.pylibs {' '.join(deps)} -q 2>&1 | tail -2; rm -rf {remote_wheels}"
    )
    ex = docker("exec", worker, "sh", "-c", cmd, timeout=300)
    if ex.returncode != 0:
        check.fail(f"{worker}: deps install failed: {ex.stdout.strip()[:200]}")
        return
    check.ok(f"{worker}: {' '.join(deps)} -> {workspace}/.pylibs (PYTHONPATH=./.pylibs)")


def status(check: Checks, worker: str, name: str, dest: str) -> None:
    cmd = (
        f"cd {dest}/{name} 2>/dev/null && git rev-parse --short HEAD 2>/dev/null; "
        f"PYTHONPATH={PYLIBS} python -m pytest --version 2>&1 | head -1"
    )
    ex = docker("exec", worker, "sh", "-c", cmd)
    lines = [line for line in ex.stdout.splitlines() if line.strip()]
    if len(lines) >= 2:
        check.ok(f"{worker}: {lines[0].strip()} · {lines[-1].strip()}")
    else:
        check.fail(f"{worker}: missing repo or pytest ({ex.stdout.strip()[:120]})")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Sync a business repo into worker containers.")
    parser.add_argument("--repo", default=r"D:\MyWorkspace\chip-deep")
    parser.add_argument("--name", default="")
    parser.add_argument("--dest", default="/workspace")
    parser.add_argument("--workers", default="all")
    parser.add_argument("--exec", dest="exec_ids", default="",
                        help="task execution id(s), comma separated; seeds the node sandbox")
    parser.add_argument("--pytest", action="store_true", help="install test deps from .tmp/wheels")
    parser.add_argument("--deps", default="",
                        help="comma separated packages to install from .tmp/wheels (default: pytest)")
    parser.add_argument("--status", action="store_true", help="only report repo/pytest state")
    parser.add_argument("--keep", action="store_true", help="keep the packed tarball")
    args = parser.parse_args(argv)

    repo = Path(args.repo)
    name = args.name or repo.name
    check = Checks()

    targets = workers() if args.workers == "all" else [
        f"{WORKER_PREFIX}{w}" if not w.startswith(WORKER_PREFIX) else w
        for w in args.workers.split(",")
    ]

    if not targets:
        print("[FAIL] no worker containers found")
        return 1

    if args.status:
        for worker in targets:
            status(check, worker, name, args.dest)
        return 0 if check.errors == 0 else 1

    if not repo.is_dir():
        print(f"[FAIL] repo not found: {repo}")
        return 1

    tarball = pack_repo(repo, name, DEFAULT_EXCLUDES)
    size_mb = tarball.stat().st_size / (1024 * 1024)
    print(f"packed {name}: {size_mb:.1f} MB (data/, caches and db files excluded)")

    wheels = ROOT / ".tmp" / "wheels"
    deps = tuple(part.strip() for part in args.deps.split(",") if part.strip()) or DEFAULT_DEPS
    if args.pytest and not wheels.is_dir():
        print(f"[FAIL] wheels not found: {wheels} (run: python -m pip download {' '.join(deps)} -d .tmp/wheels)")
        return 1

    started = time.time()
    if args.exec_ids:
        for exec_id in [part.strip() for part in args.exec_ids.split(",") if part.strip()]:
            worker = locate_exec(check, exec_id, targets)
            if worker is None:
                continue
            sync_exec(check, worker, tarball, name, exec_id, wheels if args.pytest else None, deps)
    else:
        for worker in targets:
            sync_worker(check, worker, tarball, name, args.dest)
            status(check, worker, name, args.dest)
            if args.pytest:
                install_pytest(check, worker, wheels, deps)
                status(check, worker, name, args.dest)

    if not args.keep:
        shutil.rmtree(tarball.parent, ignore_errors=True)

    elapsed = time.time() - started
    if check.errors:
        print(f"\nRESULT FAIL: {check.errors} error(s) in {elapsed:.1f}s")
        return 1
    print(f"\nRESULT OK: {name} synced to {len(targets)} worker(s) in {elapsed:.1f}s")
    print("note: the copy lives in the container; re-run after any rebuild (apply / image change).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
