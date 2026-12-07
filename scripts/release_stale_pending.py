"""释放 Worker 的陈旧 pending 输入（⑤ 的运维手段）。

背景：`matrix_bridge.py` 对 `execution.state` 已终态、却仍留在
`runtime/matrix/state.json` 的 `pending` 里的输入，会每 5 秒重试一次，
表现为「健康但什么都不发生」。控制器没有回收接口（只有 GET），
所以只能从文件层清队列。

做法（只动 chipdeep-lead 一个 Worker 时约 40 秒）：

1. `agt worker sleep` 让容器停下（bridge 不再写队列）；
2. `docker cp` 取出 `state.json`，落到 `.tmp/backups/` 备份；
3. 把 `pending` 置空（**事件文件、results、consumer 游标全部保留**）；
4. 写回，`agt worker wake`；
5. 唤醒后新消息即可正常 claim → resume。

默认 dry-run，只报告会做什么；`--apply` 才执行。

用法：
    python scripts/release_stale_pending.py                 # 看所有 Worker 的 pending 规模
    python scripts/release_stale_pending.py --worker chipdeep-lead --apply
    python scripts/release_stale_pending.py --all --apply
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "agentteams-controller"
STATE_PATH = "/root/agentteams-fs/agents/{worker}/runtime/matrix/state.json"
BACKUP_DIR = ROOT / ".tmp" / "backups"


def run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def agt(*args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return run(["docker", "exec", CONTROLLER, "agt", *args], timeout=timeout)


def workers() -> list[str]:
    proc = agt("get", "workers", "-o", "json")
    if proc.returncode != 0:
        raise SystemExit(f"agt get workers failed: {proc.stderr.strip()[:200]}")
    data = json.loads(proc.stdout)
    return [w["name"] for w in data.get("workers", [])]


def phase_of(name: str) -> str:
    proc = agt("get", "workers", "-o", "json")
    if proc.returncode != 0:
        return "?"
    for w in json.loads(proc.stdout).get("workers", []):
        if w.get("name") == name:
            return str(w.get("phase") or "?")
    return "?"


def read_state(name: str) -> dict | None:
    tmp = ROOT / ".tmp" / f"matrix-state-{name}-read.json"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    proc = run(["docker", "cp", f"{container(name)}:{STATE_PATH.format(worker=name)}", str(tmp)])
    if proc.returncode != 0 or not tmp.exists():
        return None
    try:
        return json.loads(tmp.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def container(name: str) -> str:
    return f"agentteams-worker-{name}"


def sleep_worker(name: str) -> bool:
    proc = agt("worker", "sleep", "--name", name)
    if proc.returncode != 0:
        print(f"  [fail] sleep {name}: {proc.stderr.strip()[:120]}")
        return False
    for _ in range(30):
        if phase_of(name) == "Sleeping":
            return True
        time.sleep(1)
    return True


def wake_worker(name: str) -> None:
    agt("worker", "wake", "--name", name, timeout=300)


def wait_ready(name: str, seconds: int = 90) -> str:
    deadline = time.time() + seconds
    while time.time() < deadline:
        p = phase_of(name)
        if p == "Running":
            return p
        time.sleep(2)
    return phase_of(name)


def plan_one(name: str) -> dict:
    state = read_state(name)
    if state is None:
        return {"worker": name, "error": "cannot read state.json"}
    pending = state.get("pending") or []
    return {"worker": name, "pending": len(pending), "pending_keys": pending}


def apply_one(name: str) -> dict:
    info = plan_one(name)
    if "error" in info:
        return info
    if info["pending"] == 0:
        return {**info, "action": "nothing to release"}

    state = read_state(name)
    assert state is not None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    backup = BACKUP_DIR / f"matrix-state-{name}-{stamp}.json"
    backup.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    if not sleep_worker(name):
        return {**info, "error": "worker did not go to sleep"}
    try:
        state["pending"] = []
        tmp = ROOT / ".tmp" / f"matrix-state-{name}.json"
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        proc = run(["docker", "cp", str(tmp), f"{container(name)}:{STATE_PATH.format(worker=name)}"])
        if proc.returncode != 0:
            return {**info, "error": f"write back failed: {proc.stderr.strip()[:120]}"}
    finally:
        wake_worker(name)
        phase = wait_ready(name)
    return {
        **info,
        "action": "released",
        "backup": str(backup.relative_to(ROOT)),
        "phase_after_wake": phase,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--worker", help="worker name; default all")
    parser.add_argument("--all", action="store_true", help="operate on every worker")
    parser.add_argument("--apply", action="store_true", help="actually release (default is dry-run)")
    args = parser.parse_args(argv)

    names = workers()
    if args.worker:
        if args.worker not in names:
            print(f"unknown worker {args.worker}; known: {', '.join(names)}")
            return 2
        targets = [args.worker]
    else:
        targets = names

    print(f"workers: {', '.join(names)}")
    print(f"mode: {'apply' if args.apply else 'dry-run'}")
    failures = 0
    for name in targets:
        info = apply_one(name) if args.apply else plan_one(name)
        line = f"{name}: " + (f"pending={info['pending']}" if "pending" in info else info.get("error", "?"))
        if info.get("action"):
            line += f" -> {info['action']}"
        if info.get("backup"):
            line += f" (backup {info['backup']})"
        print(line)
        if "error" in info:
            failures += 1
    if not args.apply:
        print("dry-run: nothing changed. Re-run with --apply to release.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
