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
    suspended    节点在跑，但最后一次 `inference.begin` 之后既没有 `tool.begin`
                 也没有 `inference.end`，已静默超过窗口（TASK-0006 的卡法）
    no_progress  节点 assigned 超阈值，且 worker 最近没有任何活动事件（疑似回写丢失）
    stale        主任务 planned 超阈值，Leader 没有拆节点
    undelivered  主任务没有 room，且 handoff 一直停在 queued（消息从未送达 Leader）

`suspended` 与 `no_progress` 的区别是「有没有在推理」：挂起时进程活着、日志停在
`inference.begin`，重试不会自愈，只能 cancel + 重派；`no_progress` 则连事件都没有。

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
ACTIVE_EVENTS = {"inference.begin", "inference.end", "tool.begin", "tool.end"}
SUSPEND_MINUTES = 10.0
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


def parse_events(text: str) -> list[dict]:
    """从 `docker logs` 的混合输出里挑出 JSON 事件行。"""
    events: list[dict] = []
    for line in text.splitlines():
        idx = line.find("{")
        if idx < 0 or '"event"' not in line:
            continue
        try:
            events.append(json.loads(line[idx:]))
        except ValueError:
            continue
    return events


def worker_events(name: str, since: str = LOG_WINDOW) -> list[dict]:
    out = subprocess.run(
        ["docker", "logs", f"agentteams-worker-{name}", "--since", since],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stdout
    return parse_events(out or "")


def event_time(event: dict) -> datetime | None:
    raw = event.get("timestamp") or ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def worker_failures(name: str) -> list[str]:
    """最近窗口内该 worker 的失败事件（最多 3 条）。"""
    found = []
    for event in worker_events(name):
        if event.get("event") in FAIL_EVENTS:
            found.append(f"{(event.get('timestamp') or '')[:19]} {(event.get('error') or '')[:140]}")
    return found[-3:]


def suspension(events: list[dict], window: float = SUSPEND_MINUTES,
               now: datetime | None = None) -> dict | None:
    """最后一次 inference.begin 之后没有任何 tool.begin / inference.end，且已超窗口。

    这种卡法进程还活着、`agt worker status` 还是 Running，但推理不会有下文；
    重启 worker 不会自愈（TASK-0006 在 chipdeep-python-dev 上实测）。
    """
    begins = [(i, event_time(e)) for i, e in enumerate(events) if e.get("event") == "inference.begin"]
    begins = [(i, t) for i, t in begins if t]
    if not begins:
        return None
    begun_idx, begun_at = begins[-1]
    for event in events[begun_idx + 1:]:
        if event.get("event") not in {"tool.begin", "tool.end", "inference.end"}:
            continue
        stamp = event_time(event)
        if stamp and stamp >= begun_at:
            return None
    elapsed = ((now or datetime.now(timezone.utc)) - begun_at).total_seconds() / 60
    if elapsed < window:
        return None
    return {"began_at": begun_at.isoformat(timespec="seconds"), "minutes": round(elapsed, 1)}


def last_activity_minutes(events: list[dict]) -> float | None:
    """最近一次工具/推理事件距今多少分钟；没有事件则 None。"""
    stamps = [event_time(e) for e in events if e.get("event") in ACTIVE_EVENTS]
    stamps = [s for s in stamps if s]
    if not stamps:
        return None
    return (datetime.now(timezone.utc) - max(stamps)).total_seconds() / 60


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


def classify(node: dict, phases: dict[str, str], min_age: float,
             events: list[dict] | None = None,
             suspend_window: float = SUSPEND_MINUTES) -> tuple[list[str], dict | None]:
    """返回（原因列表, suspended 详情）。"""
    reasons: list[str] = []
    events = events or []
    who = localpart(node.get("assignedTo"))
    age = minutes_since(node.get("assignedAt") or node.get("updatedAt") or node.get("createdAt"))
    status = (node.get("status") or "").lower()
    if who and phases.get(who) == "Sleeping":
        reasons.append("sleeping")
    if any(e.get("event") in FAIL_EVENTS for e in events):
        reasons.append("turn_failed")
    detail = None
    if status in ACTIVE_NODE and "sleeping" not in reasons:
        stuck_for = suspension(events, suspend_window)
        if stuck_for:
            reasons.append("suspended")
            detail = stuck_for
        elif (age or 0) >= min_age:
            quiet = last_activity_minutes(events)
            if quiet is None or quiet >= min_age:
                reasons.append("no_progress")
    return reasons, detail


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--min-age", type=float, default=10.0, help="minutes before a node counts as stuck")
    parser.add_argument("--suspend-window", type=float, default=SUSPEND_MINUTES,
                        help=f"minutes of silence after inference.begin before reporting suspended (default {SUSPEND_MINUTES:g})")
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
    event_cache: dict[str, list[dict]] = {}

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
            who = localpart(node.get("assignedTo"))
            if who not in event_cache:
                event_cache[who] = worker_events(who) if who else []
            reasons, suspend_detail = classify(
                node, phases, args.min_age, event_cache.get(who), args.suspend_window)
            if reasons:
                item = {
                    "task": task_id,
                    "title": (main_task.get("title") or "")[:60],
                    "node": node.get("id"),
                    "node_title": (node.get("title") or "")[:50],
                    "assignee": who,
                    "status": node_status,
                    "kind": ",".join(reasons),
                    "errors": worker_failures(who) if who else [],
                }
                if suspend_detail:
                    item["detail"] = (f"quiet since {suspend_detail['began_at']} "
                                      f"({suspend_detail['minutes']:.0f}m after inference.begin, no tool call)")
                stuck.append(item)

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
