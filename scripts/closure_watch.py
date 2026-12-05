#!/usr/bin/env python3
"""closure_watch.py — 对账「任务节点状态」与「worker 实际活动」，列出卡住的节点。

为什么需要它：S-001 实跑暴露出节点状态与执行状态不同步（worker 日志显示已跑完，
`agt task get` 仍显示 `assigned`）。没有对账，“卡住”只能靠人偶然发现。

它是只读的：只调用 `agt get`/`agt task get` 与 `docker logs`，不改平台状态。

用法：
    python scripts/closure_watch.py                # 人类可读报告，有卡住则 exit 1
    python scripts/closure_watch.py --json         # 机器可读
    python scripts/closure_watch.py --min-age 5    # 容忍阈值（分钟），默认 10

分类：
    sleeping     节点已分配，但目标 worker 处于 Sleeping（需要 `agt worker wake`）
    turn_failed  目标 worker 最近有 turn.failed / inference.failed
    no_progress  节点 assigned 超阈值，worker 在跑但状态没动（疑似回写丢失）
    stale        主任务 planned 超阈值，Leader 没有拆节点
    undelivered  主任务没有 room，且 handoff 一直停在 queued（消息从未送达 Leader）

`agt task get` 不返回创建时间，所以「多久没动」只能靠本地基线：脚本把首次见到的
非终态任务记进状态文件（默认 `.tmp/closure_watch_state.json`，不入库），下次运行
才开始计时。首次运行只建立基线，报告里会写 `[baseline]`。

`undelivered` 需要 room 与 handoff 两个证据同时成立；判定成立时会把 Manager 在
该任务建立前后 5 分钟内的日志一并打出来，省掉手工 `docker logs`。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "agentteams-controller"
MANAGER = "agentteams-manager"
TERMINAL = {"completed", "failed", "cancelled", "canceled", "rejected", "accepted"}
ACTIVE_NODE = {"assigned", "planning", "running", "in_progress"}
FAIL_EVENTS = ("turn.failed", "inference.failed")
LOG_WINDOW = "60m"
MANAGER_EVENTS = {
    "message.received", "message.sent", "inference.begin", "inference.end",
    "tool.begin", "tool.end", "inference.failed", "turn.failed",
}
STATE_PATH = ROOT / ".tmp" / "closure_watch_state.json"


def agt_json(*args: str, timeout: int = 60) -> dict:
    proc = subprocess.run(
        ["docker", "exec", CONTROLLER, "agt", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    if proc.returncode != 0:
        raise SystemExit(f"agt {' '.join(args)} failed: {(proc.stderr or proc.stdout).strip()[:300]}")
    return json.loads(proc.stdout)


def profile() -> dict:
    import yaml

    return yaml.safe_load((ROOT / "profiles" / "chip-deep" / "profile.yaml").read_text(encoding="utf-8"))


def worker_phases() -> dict[str, str]:
    return {w["name"]: w.get("phase") for w in agt_json("get", "workers", "-o", "json")["workers"]}


def worker_failures(name: str) -> list[str]:
    """最近窗口内该 worker 的失败事件（最多 3 条）。"""
    out = subprocess.run(
        ["docker", "logs", f"agentteams-worker-{name}", "--since", LOG_WINDOW],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stdout
    found = []
    for line in out.splitlines():
        idx = line.find("{")
        if idx < 0 or '"event"' not in line:
            continue
        try:
            event = json.loads(line[idx:])
        except ValueError:
            continue
        if event.get("event") in FAIL_EVENTS:
            found.append(f"{event.get('timestamp', '')[:19]} {(event.get('error') or '')[:140]}")
    return found[-3:]


def minutes_since(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        stamp = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - stamp).total_seconds() / 60


# ---------------------------------------------------------------- 本地基线
def load_state(path: Path = STATE_PATH) -> dict:
    if not path.exists():
        return {"tasks": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {"tasks": {}}


def save_state(state: dict, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def seen_at(state: dict, task_id: str) -> tuple[float | None, bool]:
    """返回（已观测分钟数, 是否本次才建立基线）。"""
    entry = state["tasks"].get(task_id)
    if not entry:
        entry = {"first_seen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        state["tasks"][task_id] = entry
        return 0.0, True
    return minutes_since(entry.get("first_seen")), False


# ---------------------------------------------------------------- Manager 日志
def manager_events(since: str = "2h") -> list[dict]:
    proc = subprocess.run(
        ["docker", "logs", MANAGER, "--since", since],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    events: list[dict] = []
    for line in (proc.stdout or "").splitlines():
        idx = line.find("{")
        if idx < 0 or '"event"' not in line:
            continue
        try:
            events.append(json.loads(line[idx:]))
        except ValueError:
            continue
    return events


def manager_timeline(events: list[dict], anchor_iso: str | None, window: float = 5.0) -> list[str]:
    """anchor 前后 window 分钟内的 Manager 事件（时间升序）。"""
    anchor = None
    if anchor_iso:
        try:
            anchor = datetime.fromisoformat(anchor_iso.replace("Z", "+00:00"))
        except ValueError:
            anchor = None
    rows = []
    for event in events:
        if event.get("event") not in MANAGER_EVENTS:
            continue
        stamp_raw = event.get("timestamp") or ""
        try:
            stamp = datetime.fromisoformat(stamp_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if anchor and abs((stamp - anchor).total_seconds()) > window * 60:
            continue
        name = event.get("tool_name") or event.get("status") or ""
        rows.append(f"{stamp.strftime('%H:%M:%S')}Z {event['event']} {str(name)[:60]}".rstrip())
    rows.sort()
    return rows[-12:]


def localpart(uid: str | None) -> str:
    return (uid or "").lstrip("@").split(":")[0]


def classify(node: dict, phases: dict[str, str], min_age: float) -> list[str]:
    reasons: list[str] = []
    who = localpart(node.get("assignedTo"))
    age = minutes_since(node.get("assignedAt") or node.get("updatedAt") or node.get("createdAt"))
    status = (node.get("status") or "").lower()
    if who and phases.get(who) == "Sleeping":
        reasons.append("sleeping")
    if who and worker_failures(who):
        reasons.append("turn_failed")
    if status in ACTIVE_NODE and (age or 0) >= min_age and "sleeping" not in reasons:
        reasons.append("no_progress")
    return reasons


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--min-age", type=float, default=10.0, help="minutes before a node counts as stuck")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--state", type=Path, default=STATE_PATH, help=f"baseline file (default {STATE_PATH})")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    team = profile()["spec"]["team"]
    phases = worker_phases()
    listing = agt_json("get", "tasks", "-o", "json").get("tasks") or []
    state = load_state(args.state)
    events = manager_events()
    baselined: list[str] = []

    mains = {t["task_id"]: t for t in listing if not t.get("parent_task_id")}
    stuck: list[dict] = []

    for task_id, main_task in mains.items():
        status = (main_task.get("status") or "").lower()
        if status in TERMINAL:
            state["tasks"].pop(task_id, None)
            continue
        age, fresh = seen_at(state, task_id)
        if fresh:
            baselined.append(task_id)
        try:
            detail = agt_json("task", "get", task_id, "--team", team).get("task") or {}
        except SystemExit:
            continue
        handoff = ((detail.get("notifications") or {}).get("handoff") or {})
        room = detail.get("roomId")
        if not room and (handoff.get("status") or "").lower() == "queued" and (age or 0) >= args.min_age:
            stuck.append({
                "task": task_id,
                "title": (main_task.get("title") or "")[:60],
                "kind": "undelivered",
                "detail": f"main={status}, roomId=null, handoff=queued for {age:.0f}m "
                          f"(recipient {handoff.get('recipient') or '-'})",
                "timeline": manager_timeline(events, state["tasks"][task_id].get("first_seen")),
            })
            continue
        nodes = detail.get("nodes") or []
        if not nodes and status in {"planned", "created", "pending"}:
            if (age or 0) >= args.min_age:
                stuck.append({
                    "task": task_id,
                    "title": (main_task.get("title") or "")[:60],
                    "kind": "stale",
                    "detail": f"main={status}, no nodes for {age:.0f}m",
                })
            continue
        for node in nodes:
            node_status = (node.get("status") or "").lower()
            if node_status in TERMINAL:
                continue
            reasons = classify(node, phases, args.min_age)
            if reasons:
                stuck.append({
                    "task": task_id,
                    "title": (main_task.get("title") or "")[:60],
                    "node": node.get("id"),
                    "node_title": (node.get("title") or "")[:50],
                    "assignee": localpart(node.get("assignedTo")),
                    "status": node_status,
                    "kind": ",".join(reasons),
                    "errors": worker_failures(localpart(node.get("assignedTo"))),
                })

    save_state(state, args.state)

    if args.json:
        print(json.dumps({"team": team, "min_age": args.min_age,
                          "baselined": baselined, "stuck": stuck}, ensure_ascii=False, indent=2))
    else:
        if baselined:
            print(f"[baseline] recorded {len(baselined)} open task(s); "
                  f"re-run after {args.min_age:g}m to judge them")
        if not stuck:
            print(f"[ok] {team}: no stuck nodes (min-age {args.min_age:g}m)")
        else:
            print(f"[stuck] {team}: {len(stuck)} node(s)")
        for item in stuck:
            print(f"  - {item['task'][:18]} node={item.get('node', '-')[:18]} "
                  f"{item.get('assignee', '-')}: {item.get('kind')} ({item.get('status', '-')})")
            if item.get("detail"):
                print(f"    {item['detail']}")
            for row in item.get("timeline") or []:
                print(f"    · {row}")
            for err in item.get("errors") or []:
                print(f"    ! {err}")

    return 1 if stuck else 0


if __name__ == "__main__":
    raise SystemExit(main())
