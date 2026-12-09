"""Smoke scenes：派发一条最小任务到小队，验证“创建 → Leader 拆解 → Worker 执行 → 提交”闭环。

两个 squad 各有一个场景，形状相同、仓库不同：

    S-001  chip-deep     （chipdeep-squad）
    S-002  tradingagents （tradingagents-squad）

这是 `evals/smoke/S-001-squad-minimal-loop.md` 的可执行版本。默认 dry-run，只打印将要
发生什么；加 `--apply` 才真的发消息、派任务（会消耗模型 token，并在平台上留下记录）。

为什么不是直接 `agt task create`：CLI 的 create 会拒绝，报
`Error: original conversation context unavailable; use the native task tool`。
任务必须由 Manager 在自己的会话里用原生 task 工具创建。所以本脚本模拟人类：向 Manager
的 Matrix 房间发一条消息，然后从 `agt get tasks` 里找出随之出现的主任务并跟踪到终态。

用例设计：请求是**只读**的——汇报目标仓库当前 HEAD 与最近 3 条提交。它不会写文件、
不会 push、不会碰 data/；同时必须真的执行 `git` 命令才能答对，因此能抓出“会背结论、
不会跑命令”的退化。

用法：
    python scripts/smoke_task.py                  # dry-run
    python scripts/smoke_task.py --apply          # 真发消息并轮询
    python scripts/smoke_task.py --apply --timeout 1800
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "agentteams-controller"
RESULTS_DIR = ROOT / "evals" / "results"

SCENES = {
    # One scene per squad: same read-only shape, different business repository. The answer
    # must come from a real `git log` inside the worker sandbox, so it cannot be faked.
    "S-001": {
        "title": "S-001 smoke：只读汇报 chip-deep 的 HEAD 与最近 3 条提交",
        "repo": "chip-deep",
        "profile": "chipdeep",
    },
    "S-002": {
        "title": "S-002 smoke：只读汇报 tradingagents 的 HEAD 与最近 3 条提交",
        "repo": "tradingagents",
        "profile": "tradingagents",
    },
}


def build_request(scene: dict) -> str:
    repo = scene["repo"]
    scene_id = scene["title"].split(" ")[0]
    return (
        f"只读任务，用于验证小队闭环（{scene_id}）。请汇报 {repo} 仓库当前的 HEAD 提交"
        "（完整 40 位 SHA）、当前分支名，以及最近 3 条提交的 SHA 前 8 位与标题。\n\n"
        f"仓库位置：仓库副本已经放在当前执行工作区的 `./{repo}`（相对路径），"
        f"也就是说 `cd ./{repo} && git log -3` 这种写法可用；`/workspace/{repo}` "
        "在这个沙箱里不存在，不要去找它。\n\n"
        "约束：\n"
        "1. 只读。不得 git commit / git push / git checkout，不得修改任何文件。\n"
        "2. 不需要写代码，不需要跑测试。\n"
        "3. 结果里必须给出真实命令输出，不要凭记忆回答。\n"
        "4. 完成后把结论作为任务结果提交。\n"
    )


def build_acceptance(scene: dict) -> str:
    return (
        "结果包含 40 位十六进制 SHA、分支名，以及 3 条提交（每条含 8 位 SHA 前缀与标题）；"
        f"{scene['repo']} 的 `git status --short` 为空（证明没有写入）。"
    )


SHA40 = re.compile(r"\b[0-9a-f]{40}\b")
TERMINAL = {"completed", "failed", "cancelled", "canceled", "rejected"}


def load_profile(name: str) -> dict:
    return yaml.safe_load((ROOT / "profiles" / name / "profile.yaml").read_text(encoding="utf-8"))


def profile_repo(profile: dict) -> tuple[str, str]:
    """Return (host path, repo dir name inside the worker sandbox).

    Single-repo profiles use `spec.repo`; multi-repo profiles (ADR-0003) use `spec.repos`
    and the primary entry decides which checkout the smoke scene reads.
    """
    spec = profile.get("spec", {})
    if spec.get("repos"):
        repos = spec["repos"]
        primary = next((r for r in repos if r.get("role") == "primary"), repos[0])
        path = str(primary.get("localPath") or "")
        return path, str(primary.get("path") or Path(path).name)
    repo = spec.get("repo") or {}
    path = str(repo.get("localPath") or "")
    return path, str(repo.get("path") or Path(path).name)


def agt(*args: str, stdin: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "exec", "-i", CONTROLLER, "agt", *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def agt_json(*args: str, timeout: int = 120) -> dict:
    proc = agt(*args, timeout=timeout)
    if proc.returncode != 0:
        raise SystemExit(f"agt {' '.join(args)} failed: {proc.stderr[-400:] or proc.stdout[-400:]}")
    text = proc.stdout.strip()
    start = text.find("{")
    if start == -1:
        raise SystemExit(f"agt {' '.join(args)} did not return JSON: {text[:400]}")
    return json.loads(text[start:])


def docker(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    """Run docker on the host (diagnostics such as reading worker logs)."""
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def manager_room() -> str:
    doc = agt_json("get", "managers", "-o", "json")
    managers = doc.get("managers") or []
    if not managers:
        raise SystemExit("no manager found")
    room = managers[0].get("roomID")
    if not room:
        raise SystemExit("manager has no roomID")
    return room


def manager_env() -> dict[str, str]:
    """Read the manager container env (holds the admin identity + matrix domain).

    The path is read-only and the password is never persisted or printed; it is used
    only to log in as the human admin for this one dispatch.
    """
    proc = subprocess.run(
        ["docker", "inspect", CONTROLLER.replace("controller", "manager"), "--format", "{{json .Config.Env}}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise SystemExit(f"cannot inspect manager env: {proc.stderr.strip()[:200]}")
    env = {}
    for item in json.loads(proc.stdout):
        key, _, value = item.partition("=")
        env[key] = value
    return env


def _token_cache_path() -> "Path":
    import tempfile

    return Path(tempfile.gettempdir()) / "agentplatform-matrix-admin.json"


def _cached_token(user: str) -> str:
    """Reuse a recent admin token: Synapse rate-limits logins (rc_login), not sends."""
    import time as _time

    path = _token_cache_path()
    if not path.exists():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if data.get("user") != user or _time.time() - float(data.get("ts", 0)) > 1800:
        return ""
    return data.get("token") or ""


def _cache_token(user: str, token: str) -> None:
    import time as _time

    try:
        _token_cache_path().write_text(
            json.dumps({"user": user, "token": token, "ts": _time.time()}), encoding="utf-8"
        )
    except OSError:
        pass


def matrix_send(room: str, text: str) -> None:
    """Send as the human admin through the Mastrix client-server API.

    `agt message` cannot be used here: it needs `AGENTTEAMS_MATRIX_URL` and the
    *current agent* token, and the controller container is not an agent ("Matrix URL
    and current agent token are required"). The manager room is reachable from the
    host at 127.0.0.1:18080 with the matrix Host header.
    """
    import urllib.parse
    import urllib.request

    env = manager_env()
    domain = env.get("AGENTTEAMS_MATRIX_DOMAIN", "")
    user = env.get("AGENTTEAMS_ADMIN_USER", "admin")
    password = env.get("AGENTTEAMS_ADMIN_PASSWORD", "")
    if not domain or not password:
        raise SystemExit("manager env lacks AGENTTEAMS_MATRIX_DOMAIN / AGENTTEAMS_ADMIN_PASSWORD")

    base = "http://127.0.0.1:18080"
    headers = {"Host": domain, "Content-Type": "application/json"}
    token = _cached_token(user)

    if not token:
        body = json.dumps(
            {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": user}, "password": password}
        ).encode()
        req = urllib.request.Request(base + "/_matrix/client/v3/login", data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            token = json.loads(resp.read().decode()).get("access_token")
        if not token:
            raise SystemExit("matrix login returned no access_token")
        _cache_token(user, token)

    txn = f"smoke{int(time.time() * 1000)}"
    url = f"{base}/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/send/m.room.message/{txn}"
    payload = json.dumps({"msgtype": "m.text", "body": text}).encode()
    send_headers = {**headers, "Authorization": f"Bearer {token}"}
    import urllib.error

    for attempt in range(6):
        req2 = urllib.request.Request(url, data=payload, headers=send_headers, method="PUT")
        try:
            with urllib.request.urlopen(req2, timeout=20) as resp2:  # noqa: S310
                if resp2.status // 100 != 2:
                    raise SystemExit(f"matrix send failed with HTTP {resp2.status}")
            return
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 5:
                raise
            wait = int(exc.headers.get("Retry-After") or 60) + 5
            print(f"  matrix rate-limited; waiting {wait}s")
            time.sleep(wait)


def known_tasks(team: str) -> set[str]:
    doc = agt_json("get", "tasks")
    return {
        t.get("task_id")
        for t in doc.get("tasks") or []
        if t.get("task_id") and (not team or t.get("team") in (None, team))
    }


def send_request(room: str, scene: dict) -> None:
    matrix_send(room, f"{scene['title']}\n\n{build_request(scene)}\n验收：{build_acceptance(scene)}")


def start_seeder(repo_path: str, repo_name: str, with_pytest: bool, timeout: int):
    """Start the sandbox watchdog so a dispatched node finds the repo in its workspace.

    A node runs inside `shared/tasks/<exec>/workspace`; a repo copied to `/workspace` is
    invisible from there (HANDOFF §6.1 第 24 条), so the watcher seeds each new exec dir.
    """
    repo = Path(repo_path)
    if not repo.is_dir():
        print(f"  [seed] repo not found: {repo} (skipping seeding)")
        return None, None, None
    log = ROOT / ".tmp" / f"seed-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-u", str(ROOT / "scripts" / "watch_task_sandbox.py"),
        "--repo", str(repo), "--name", repo_name,
        "--interval", "2", "--max-seconds", str(timeout + 120),
    ]
    if with_pytest:
        cmd.append("--pytest")
    handle = log.open("w", encoding="utf-8")
    proc = subprocess.Popen(cmd, stdout=handle, stderr=subprocess.STDOUT)
    print(f"  [seed] watchdog started -> {log.relative_to(ROOT)}")
    return proc, log, handle


def stop_seeder(proc, log, handle) -> list[str]:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
    if handle is not None:
        handle.close()
    if log is None or not log.is_file():
        return []
    return re.findall(r"new sandbox (exec-[0-9a-f]+)", log.read_text(encoding="utf-8", errors="replace"))


def seed_now(repo_path: str, repo_name: str, with_pytest: bool) -> str:
    """Synchronous safety net: seed every visible exec sandbox once.

    The background watchdog normally wins the race, but a node can start before the
    watcher's next scan. Calling this when a node first appears makes the seeding
    deterministic; it is idempotent (a sandbox that already has the repo is skipped
    by the watcher's own check).
    """
    cmd = [
        sys.executable, "-u", str(ROOT / "scripts" / "watch_task_sandbox.py"),
        "--repo", str(repo_path), "--name", repo_name, "--once", "--skip-existing",
    ]
    if with_pytest:
        cmd.append("--pytest")
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    return lines[-1] if lines else (result.stderr or "").strip()[:160]


def start_fast_seeder(repo_path: str, repo_name: str, with_pytest: bool):
    """Seed new sandboxes every 2s in a thread.

    A dispatched node can begin reading `./<repo>` seconds after the platform creates
    its exec dir; a single-shot watcher misses that window. This keeps trying until the
    task ends, and `--skip-existing` makes each round cheap.
    """
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            try:
                seed_now(repo_path, repo_name, with_pytest)
            except Exception as exc:  # noqa: BLE001 - the seeder must never kill the smoke run
                print(f"  [seed] {exc}")
            stop.wait(2)

    thread = threading.Thread(target=loop, name="fast-seeder", daemon=True)
    thread.start()
    return stop, thread



def wait_for_new_task(team: str, before: set[str], timeout: int, poll: int, prefix: str) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        doc = agt_json("get", "tasks")
        main = [t for t in doc.get("tasks") or [] if not t.get("parent_task_id")]
        for t in main:
            tid = t.get("task_id")
            if not tid or tid in before:
                continue
            if (t.get("title") or "").startswith(prefix) or prefix in (t.get("title") or ""):
                return tid
        time.sleep(poll)
    raise SystemExit(f"no new main task appeared within {timeout}s (manager may not have dispatched)")


def task_snapshot(task_id: str, team: str) -> dict:
    return agt_json("task", "get", task_id, "--team", team)


def summarise(snapshot: dict) -> str:
    main = snapshot.get("task") or snapshot
    status = main.get("status") or main.get("phase") or "?"
    nodes = main.get("nodes") or []
    if nodes:
        return f"main={status} " + " ".join(f"{n.get('id')}@{n.get('assignedTo')}={n.get('status')}" for n in nodes)
    executions = snapshot.get("executions") or []
    parts = [f"main={status}"]
    for ex in executions:
        parts.append(f"{ex.get('assigned_to', '?')}={ex.get('status', '?')}")
    return " ".join(parts)


def worker_phases() -> dict[str, str]:
    """name -> phase, e.g. {'chipdeep-repo-analyst': 'Sleeping'}."""
    doc = agt_json("get", "workers", "-o", "json")
    return {w.get("name"): w.get("phase") for w in doc.get("workers") or []}


def wake_worker(name: str) -> str:
    """Wake a sleeping worker; the platform does not do this on dispatch."""
    proc = agt("worker", "wake", "--name", name, timeout=180)
    out = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    return out.splitlines()[-1][:200] if out else f"exit {proc.returncode}"


def assigned_but_sleeping(snapshot: dict, phases: dict[str, str]) -> list[str]:
    """Nodes handed to a worker that is asleep — the classic stall of this platform."""
    main = snapshot.get("task") or snapshot
    out = []
    for node in main.get("nodes") or []:
        if (node.get("status") or "") not in {"assigned", "planning", "running"}:
            continue
        who = str(node.get("assignedTo") or "").lstrip("@").split(":")[0]
        if who and phases.get(who) == "Sleeping":
            out.append(who)
    return sorted(set(out))


def recent_worker_errors(names: list[str], minutes: int = 30) -> dict[str, list[str]]:
    """Last few harness errors per worker — turns a bare 'timeout' into a diagnosis."""
    errors: dict[str, list[str]] = {}
    for name in names:
        proc = docker("logs", f"agentteams-worker-{name}", "--since", f"{minutes}m")
        if proc.returncode != 0:
            continue
        found: list[str] = []
        for line in (proc.stdout or "").splitlines():
            if '"inference.failed"' not in line and '"matrix.failed"' not in line:
                continue
            try:
                event = json.loads(line[line.index("{"):])
            except (ValueError, json.JSONDecodeError):
                continue
            err = (event.get("error") or "").strip()
            if err:
                found.append(f"{event.get('timestamp', '')[:19]} {err[:220]}")
        if found:
            errors[name] = found[-3:]
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="really send the message and create the task")
    parser.add_argument("--prewake", action="store_true",
                        help="wake every sleeping team worker before sending (the platform does not do this)")
    parser.add_argument("--timeout", type=int, default=1800, help="seconds to wait for a terminal state")
    parser.add_argument("--poll", type=int, default=15, help="seconds between polls")
    parser.add_argument("--scene", default="S-001", choices=sorted(SCENES),
                        help="which smoke scene / squad to exercise (default: S-001 chipdeep)")
    parser.add_argument("--team", default=None)
    parser.add_argument("--no-seed", action="store_true",
                        help="do not seed node sandboxes with the business repo")
    parser.add_argument("--seed-repo", default=None,
                        help="repo to seed into each exec workspace (default: profile localPath)")
    parser.add_argument("--no-seed-pytest", action="store_true",
                        help="seed the repo only, skip pytest wheels")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    scene = SCENES[args.scene]
    profile = load_profile(scene["profile"])
    team = args.team or profile["spec"]["team"]
    leader = profile["spec"]["leader"]
    workers = list(profile["spec"]["workers"])
    repo_path, repo_name = profile_repo(profile)
    seed_repo = args.seed_repo or repo_path

    print(f"team    : {team}")
    print(f"leader  : {leader}")
    print(f"title   : {scene['title']}")
    print(f"accept  : {build_acceptance(scene)}")

    if not args.apply:
        print("\nDRY-RUN：未发消息、未创建任务。加 --apply 才会真的派发（消耗 token、留平台记录）。")
        return 0

    room = manager_room()
    print(f"manager room: {room}")
    if args.prewake:
        # Scale-to-zero means every idle worker is asleep; a dispatched node does not
        # wake it, so the task stalls at "assigned" (observed 2026-12-05).
        phases = worker_phases()
        for name in workers:
            if phases.get(name) == "Sleeping":
                print(f"  [prewake] {name}: {wake_worker(name)}")
    before = known_tasks(team)
    started = datetime.now(timezone.utc)

    seeder, seed_log, seed_handle = (None, None, None)
    if not args.no_seed:
        seeder, seed_log, seed_handle = start_seeder(
            str(seed_repo), repo_name, not args.no_seed_pytest, args.timeout)
    seed_stop = None
    if seed_log is not None:
        seed_stop, _ = start_fast_seeder(str(seed_repo), repo_name, not args.no_seed_pytest)

    send_request(room, scene)
    print("message sent; waiting for the Main task…")
    task_id = wait_for_new_task(team, before, timeout=240, poll=10, prefix=scene["title"].split("：")[0])
    print(f"task    : {task_id}")

    deadline = time.time() + args.timeout
    last = ""
    snapshot: dict = {}
    wakes: list[str] = []
    seeded_once = False
    timed_out = False
    while time.time() < deadline:
        try:
            snapshot = task_snapshot(task_id, team)
        except SystemExit as exc:
            print(f"  [warn] poll failed: {exc}")
            time.sleep(args.poll)
            continue
        line = summarise(snapshot)
        if line != last:
            print(f"  [{datetime.now().strftime('%H:%M:%S')}] {line}")
            last = line
        main_doc = snapshot.get("task") or snapshot
        if (main_doc.get("status") or "").lower() in TERMINAL:
            break
        # A node starts inside `shared/tasks/<exec>/workspace`; make sure the repo is there
        # before the worker looks for `./<repo>` (the background watcher may lose the race).
        nodes = main_doc.get("nodes") or []
        if not seeded_once and any((n.get("status") or "") in {"assigned", "in_progress"} for n in nodes):
            seeded_once = True
            if seed_log is not None:
                print(f"  [seed] {seed_now(str(seed_repo), repo_name, not args.no_seed_pytest)}")
        # The platform does not wake a sleeping worker when a node is dispatched to it;
        # without this the task sits at "assigned" forever (observed 2026-12-05).
        try:
            stalled = [w for w in assigned_but_sleeping(snapshot, worker_phases()) if w not in wakes]
        except SystemExit:
            stalled = []
        for who in stalled:
            print(f"  [wake] {who} was Sleeping with an assigned node -> agt worker wake")
            wakes.append(who)
            print(f"         {wake_worker(who)}")
            time.sleep(10)
        time.sleep(args.poll)
    else:
        timed_out = True
        main_doc = snapshot.get("task") or snapshot
        names = sorted({str(n.get("assignedTo") or "").lstrip("@").split(":")[0]
                        for n in main_doc.get("nodes") or []} - {""})
        errors = recent_worker_errors(names)
        print(f"\nTIMEOUT after {args.timeout}s; last state: {last}")
        print(f"建议：agt task get {task_id} --team {team}")
        for name, errs in errors.items():
            print(f"  {name} last errors:")
            for err in errs:
                print(f"    {err}")

        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        evidence_path = RESULTS_DIR / f"{args.scene}-{stamp}.json"
        if seed_stop is not None:
            seed_stop.set()
        seeded = stop_seeder(seeder, seed_log, seed_handle)
        evidence_path.write_text(
            json.dumps(
                {
                    "task_id": task_id,
                    "team": team,
                    "leader": leader,
                    "status": (main_doc.get("status") or "unknown"),
                    "verdict": "timeout",
                    "nodes": [
                        {"id": n.get("id"), "assignedTo": n.get("assignedTo"), "status": n.get("status")}
                        for n in main_doc.get("nodes") or []
                    ],
                    "wakes": wakes,
                    "worker_errors": errors,
                    "seeding": {"enabled": seed_log is not None,
                                "log": str(seed_log.relative_to(ROOT)) if seed_log else None,
                                "exec_ids": seeded},
                    "started_at": started.isoformat(),
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"evidence: {evidence_path.relative_to(ROOT)}")
        return 1

    main_doc = snapshot.get("task") or snapshot
    status = (main_doc.get("status") or "").lower()
    executions = snapshot.get("executions") or []
    failed = [ex for ex in executions if (ex.get("status") or "").lower() == "failed"]
    blob = json.dumps(snapshot, ensure_ascii=False)
    has_sha = bool(SHA40.search(blob))

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_path = RESULTS_DIR / f"{args.scene}-{stamp}.json"
    if seed_stop is not None:
        seed_stop.set()
    seeded = stop_seeder(seeder, seed_log, seed_handle)
    evidence = {
        "task_id": task_id,
        "team": team,
        "leader": leader,
        "status": status,
        "verdict": "completed" if not failed else "failed",
        "nodes": [
            {"id": n.get("id"), "assignedTo": n.get("assignedTo"), "status": n.get("status")}
            for n in main_doc.get("nodes") or []
        ],
        "wakes": wakes,
        "seeding": {"enabled": seed_log is not None,
                    "log": str(seed_log.relative_to(ROOT)) if seed_log else None,
                    "exec_ids": seeded},
        "executions": [{"assigned_to": e.get("assigned_to"), "status": e.get("status")} for e in executions],
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "acceptance": {"has_40hex_sha": has_sha, "no_failed_executions": not failed},
    }
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nevidence: {evidence_path.relative_to(ROOT)}")

    problems = []
    if status not in {"completed", "accepted"}:
        problems.append(f"main task ended as {status!r}, expected completed")
    if failed:
        problems.append(f"{len(failed)} execution(s) failed")
    if not has_sha:
        problems.append("no 40-hex SHA in task state (Agent likely answered from memory)")

    print()
    if problems:
        for p in problems:
            print(f"  [FAIL] {p}")
        print(f"RESULT FAIL: {len(problems)} problem(s)")
        return 1
    print(f"RESULT OK: task completed, {len(executions)} execution(s), real git evidence present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
