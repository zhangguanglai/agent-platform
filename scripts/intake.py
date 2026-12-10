#!/usr/bin/env python3
"""intake.py — 把 GitHub Issues 变成平台需求入口，并维护一份可审计的 backlog。

为什么需要它：平台只有「Matrix 房间消息」一个需求入口，敏捷研发却需要一个
**backlog 记录来源**——需求进了哪、派成了哪个任务、现在什么状态。这个脚本把
三段接起来：

    GitHub Issue（打上 agent:ready 的标签）
        → backlog 记录（tasks/backlog/<app>/backlog.json + spec.md）
        → 往 Manager 房间发一条带验收要求的需求
        → 事后用 `--status` 把平台任务状态回填成 backlog 状态

它是「人受理」不是「自动派发」：只有人为打过 `agent:ready` 标签的 issue 才会被处理，
`agent:hold` 优先于 `agent:ready`。默认 dry-run，`--apply` 才写文件并发送。

用法：
    python scripts/intake.py --list                     # 看 backlog
    python scripts/intake.py --pull                     # 拉取 issue，dry-run 打印将做什么
    python scripts/intake.py --pull --apply --limit 3   # 真发（写 spec + 发给 Manager）
    python scripts/intake.py --pull --apply --quota-mode block  # Team 超配额时不派发
    python scripts/intake.py --status                   # 用 agt get tasks 回填状态
    python scripts/intake.py --new-issue tasks/requests/TASK-0004.md --apply   # 从本地稿建 issue
    python scripts/intake.py --check                    # 离线自检（不访问网络）

凭据：`github_pat`（读 issue）与 manager 容器里的 admin 账号（发 Matrix 消息），
都只在本进程内存中使用，不落盘。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import team_quota  # noqa: E402  (同目录脚本；只在派发闸门用到)

BACKLOG_ROOT = ROOT / "tasks" / "backlog"
MANAGER = "agentteams-manager"
CONTROLLER = "agentteams-controller"
READY_LABEL = "agent:ready"
HOLD_LABEL = "agent:hold"
DONE_LABEL = "agent:done"
LOCAL_LABEL = "agent:local"
MAX_SPEC_CHARS = 1600
STATES = ("queued", "dispatched", "in_progress", "done", "blocked", "dropped")


# ---------------------------------------------------------------- 基础工具
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slug(text: str, limit: int = 48) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", text).strip("-").lower()
    return (cleaned or "item")[:limit]


def profile_repo() -> tuple[str, str]:
    """优先用 `--repo` / INTAKE_REPO；否则从 profile.yaml 的 repo.url 推出 owner/name。"""
    import yaml

    env = os.environ.get("INTAKE_REPO")
    if env:
        owner, _, name = env.partition("/")
        return owner, name

    path = ROOT / "profiles" / "chip-deep" / "profile.yaml"
    try:
        url = (yaml.safe_load(path.read_text(encoding="utf-8")) or {})["spec"]["repo"]["url"]
        match = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", str(url))
        if match:
            return match.group(1), match.group(2)
    except Exception:  # noqa: BLE001 - 退回默认值比崩掉更有用
        pass
    return "zhangguanglai", "chip-deep"


def app_name() -> str:
    return os.environ.get("INTAKE_APP", "chip-deep")


def gh(path: str, token: str, retries: int = 3, timeout: int = 30) -> dict | list:
    url = path if path.startswith("https://") else "https://api.github.com" + path
    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "agent-platform-intake",
        })
        try:
            return json.load(urllib.request.urlopen(req, timeout=timeout))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise SystemExit(f"[fail] {path}: 404 (repo/label 不存在，或有权限问题)")
            last = exc
            if exc.code < 500:
                raise SystemExit(f"[fail] {path}: HTTP {exc.code} {exc.read().decode()[:200]}")
        except Exception as exc:  # noqa: BLE001 - 网络抖动重试
            last = exc
        time.sleep(2 + attempt * 3)
    raise SystemExit(f"[fail] {path}: {last}")


def fetch_issues(owner: str, name: str, label: str, token: str, limit: int) -> list[dict]:
    query = urllib.parse.urlencode({
        "labels": label, "state": "open", "sort": "updated", "direction": "desc", "per_page": min(limit, 100),
    })
    data = gh(f"/repos/{owner}/{name}/issues?{query}", token)
    issues = []
    for item in data or []:
        if "pull_request" in item:  # PR 也会出现在 issues 列表里
            continue
        issues.append(item)
    return issues[:limit]


def create_issue(owner: str, name: str, title: str, body: str, labels: list[str], token: str) -> dict:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{name}/issues",
        data=json.dumps({"title": title, "body": body, "labels": labels}).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def request_from_file(path: Path, labels: list[str]) -> tuple[str, str]:
    """本地需求稿 → (title, body)。稿件首行 `# 标题`，其余为正文。"""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("# "):
            return line[2:].strip(), "\n".join(lines[index + 1:]).strip() + "\n"
    first = next((ln for ln in lines if ln.strip()), path.stem)
    return first.strip(), text


def new_issue(args, token: str) -> int:
    owner, name = profile_repo()
    path = Path(args.new_issue)
    if not path.is_file():
        raise SystemExit(f"找不到需求稿：{path}")
    title, body = request_from_file(path, args.labels)
    task_id = issue_task_id(body)
    print(f"[new] {owner}/{name} ← {path.name}")
    print(f"  title : {title}")
    print(f"  task  : {task_id or '（正文里没有 TASK-xxxx，建议补）'}")
    print(f"  labels: {', '.join(args.labels)}")
    print(f"  body  : {len(body)} chars, 验收={'有' if '验收' in body else '缺'}")
    if not args.apply:
        print("[dry-run] 加 --apply 才会真的在 GitHub 上创建")
        return 0
    issue = create_issue(owner, name, title, body, args.labels, token)
    print(f"[ok] created #{issue['number']} {issue['html_url']} labels={[l['name'] for l in issue.get('labels', [])]}")
    return 0


# ---------------------------------------------------------------- backlog 存储
def backlog_dir(app: str) -> Path:
    return BACKLOG_ROOT / app


def load_store(app: str) -> dict:
    path = backlog_dir(app) / "backlog.json"
    if not path.exists():
        return {"app": app, "updated_at": now_iso(), "items": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_store(app: str, store: dict) -> None:
    store["updated_at"] = now_iso()
    directory = backlog_dir(app)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "backlog.json").write_text(
        json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (directory / "backlog.md").write_text(render_board(store), encoding="utf-8")


def render_board(store: dict) -> str:
    rows = sorted(store["items"].values(), key=lambda i: (i.get("state", ""), i.get("key", "")))
    lines = [
        f"# Backlog：{store.get('app', '')}",
        "",
        f"更新于 {store.get('updated_at', '-')}；来源 GitHub Issues（标签 `{READY_LABEL}`）。",
        "由 `scripts/intake.py` 生成，勿手改。",
        "",
        "| 状态 | 需求 | 任务 | 更新时间 |",
        "|:--|:--|:--|:--|",
    ]
    for item in rows:
        title = (item.get("title") or "")[:48]
        link = item.get("url") or ""
        task = item.get("task_id") or "-"
        lines.append(f"| {item.get('state', '-')} | [{title}]({link}) | `{task}` | {item.get('updated_at', '-')} |")
    if not rows:
        lines.append("| – | （空） | – | – |")
    return "\n".join(lines) + "\n"


def issue_key(owner: str, name: str, number: int) -> str:
    return f"{owner}/{name}#{number}"


def parse_sections(body: str) -> dict[str, str]:
    """GitHub issue form 渲染后是 `### 字段名` 分节；拆成 dict 方便按名字取。"""
    sections: dict[str, list[str]] = {}
    current = ""
    for line in (body or "").splitlines():
        if line.startswith("### "):
            current = line[4:].strip()
            sections.setdefault(current, [])
            continue
        if current:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def section(sections: dict[str, str], *names: str) -> str:
    for name in names:
        for key, value in sections.items():
            if name in key:
                return value
    return ""


def extract_acceptance(body: str) -> str:
    """从 issue 正文里抽「验收」小节；抽不到就明确要求补。"""
    if not body:
        return "（issue 未写验收标准，请在建任务前补齐：可执行命令 + 期望输出）"
    sections = parse_sections(body)
    acceptance = section(sections, "验收标准", "验收")
    if acceptance:
        return acceptance[:MAX_SPEC_CHARS]
    match = re.search(r"#+\s*验收[^\n]*\n(.*?)(?:\n#+\s|\Z)", body, re.S)
    if match:
        return match.group(1).strip()[:MAX_SPEC_CHARS]
    lines = [ln.strip() for ln in body.splitlines() if "验收" in ln]
    return "\n".join(lines)[:MAX_SPEC_CHARS] or "（issue 未写验收标准，请在建任务前补齐）"


def issue_task_id(body: str) -> str:
    """issue form 里的 `### 任务 ID`（形如 TASK-0004）；用于分支与目录命名。"""
    sections = parse_sections(body)
    value = section(sections, "任务 ID", "任务ID")
    match = re.search(r"TASK-\d{3,}", value or body or "")
    return match.group(0) if match else ""


def render_spec(issue: dict, owner: str, name: str, app: str) -> str:
    number = issue["number"]
    key = issue_key(owner, name, number)
    labels = ", ".join(label["name"] for label in issue.get("labels") or [])
    body = (issue.get("body") or "").strip()
    acceptance = extract_acceptance(body)
    sections = parse_sections(body)
    task_id = issue_task_id(body)
    goal = section(sections, "目标") or "（未填写）"
    scope = section(sections, "范围") or "（未填写）"
    risks = section(sections, "风险与回滚", "风险") or "（未填写）"
    return f"""# 需求：{issue.get('title', '')}

- 来源：{key} — {issue.get('html_url', '')}
- 任务 ID：{task_id or '（未指定，需在 issue 里用 TASK-xxxx 补齐）'}
- 提出者：{((issue.get('user') or {}).get('login')) or '-'}
- 标签：{labels or '-'}
- 进入时间：{now_iso()}

## 目标

{goal}

## 范围

{scope}

## 验收标准

{acceptance}

## 风险与回滚

{risks}

<details><summary>原始 issue 正文</summary>

{body or '（issue 正文为空）'}

</details>

## 边界

- 只写 `{('ai/' + task_id.lower() + '-<slug>') if task_id else 'ai/<task-id>-<slug>'}` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
"""


def spec_path(app: str, key: str) -> Path:
    owner_name, _, number = key.partition("#")
    owner, name = owner_name.split("/", 1)
    return backlog_dir(app) / f"{slug(owner)}-{slug(name)}-{number}.md"


def request_message(issue: dict, owner: str, name: str, key: str, spec_rel: str) -> str:
    body = issue.get("body") or ""
    acceptance = extract_acceptance(body)
    sections = parse_sections(body)
    task_id = issue_task_id(body)
    goal = section(sections, "目标")
    scope = section(sections, "范围")
    return (
        f"[intake] 需求来源：GitHub Issue {key} {issue.get('html_url', '')}\n"
        f"标题：{issue.get('title', '')}\n"
        f"任务 ID：{task_id or '（issue 未指定）'}\n"
        f"完整规格：{spec_rel}（宿主仓内文件；本消息只带摘要）\n\n"
        f"目标：\n{goal or '（见 spec）'}\n\n"
        f"范围：\n{scope or '（见 spec）'}\n\n"
        f"验收标准：\n{acceptance}\n\n"
        "请按上述验收建主任务并派给合适的 Worker；只读不改代码的需求请注明。"
    )


def upsert(store: dict, issue: dict, owner: str, name: str, app: str,
           skip_dispatched: bool = False) -> tuple[str, dict]:
    """返回 (动作, item)；动作 ∈ new / refresh / skip。"""
    key = issue_key(owner, name, issue["number"])
    labels = {label["name"] for label in issue.get("labels") or []}
    incoming_updated = issue.get("updated_at") or ""
    item = store["items"].get(key)

    if HOLD_LABEL in labels:
        if item and item.get("state") in ("queued", "dispatched"):
            item["state"] = "blocked"
            item["note"] = f"issue 带 {HOLD_LABEL} 标签"
            item["updated_at"] = incoming_updated
            return "refresh", item
        return "skip", item or {"key": key}

    if DONE_LABEL in labels:
        if item and item.get("state") != "done":
            item["state"] = "done"
            item["note"] = f"issue 带 {DONE_LABEL} 标签"
            item["updated_at"] = incoming_updated
            return "refresh", item
        return "skip", item or {"key": key}

    if READY_LABEL not in labels:
        return "skip", item or {"key": key}

    if skip_dispatched and item and item.get("state") in ("dispatched", "in_progress", "done"):
        return "skip", item

    if item and item.get("github_updated_at") == incoming_updated and item.get("state") in (
            "queued", "dispatched", "in_progress", "done"):
        return "skip", item

    action = "new" if not item else "refresh"
    merged = dict(item or {})
    merged.update({
        "key": key,
        "number": issue["number"],
        "title": issue.get("title") or "",
        "url": issue.get("html_url") or "",
        "state": merged.get("state") or "queued",
        "labels": sorted(labels),
        "local": LOCAL_LABEL in labels,
        "github_updated_at": incoming_updated,
        "updated_at": incoming_updated or now_iso(),
        "spec": str(spec_path(app, key).relative_to(ROOT)).replace("\\", "/"),
    })
    store["items"][key] = merged
    return action, merged


# ---------------------------------------------------------------- 发送（Matrix）
def _docker_env(container: str) -> dict[str, str]:
    proc = subprocess.run(
        ["docker", "inspect", container, "--format", "{{json .Config.Env}}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise SystemExit(f"docker inspect {container} failed: {proc.stderr.strip()[:200]}")
    env: dict[str, str] = {}
    for entry in json.loads(proc.stdout):
        name, _, value = entry.partition("=")
        env[name] = value
    return env


def manager_room() -> str:
    proc = subprocess.run(
        ["docker", "exec", CONTROLLER, "agt", "get", "managers", "-o", "json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0:
        raise SystemExit(f"agt get managers failed: {proc.stderr.strip()[:200]}")
    managers = json.loads(proc.stdout).get("managers") or []
    room = (managers[0] or {}).get("roomID") if managers else ""
    if not room:
        raise SystemExit("manager room not found")
    return room


def matrix_send(room: str, text: str) -> None:
    """Delegate to smoke_task.send: it caches the admin token and backs off on 429."""
    try:
        from smoke_task import matrix_send as send_via_admin  # same scripts/ directory
    except ImportError:  # run from elsewhere: fall back to the inline login below
        send_via_admin = None
    if send_via_admin is not None:
        send_via_admin(room, text)
        return

    env = _docker_env(MANAGER)
    base = "http://127.0.0.1:18080"
    headers = {"Host": env.get("AGENTTEAMS_MATRIX_DOMAIN", "matrix-local.agentteams.io:18080"),
               "Content-Type": "application/json"}
    login = urllib.request.Request(
        f"{base}/_matrix/client/v3/login",
        data=json.dumps({"type": "m.login.password",
                         "identifier": {"type": "m.id.user", "user": env["AGENTTEAMS_ADMIN_USER"]},
                         "password": env["AGENTTEAMS_ADMIN_PASSWORD"]}).encode(),
        headers=headers, method="POST")
    token = json.load(urllib.request.urlopen(login, timeout=30))["access_token"]
    txn = f"intake-{int(time.time() * 1000)}"
    target = f"{base}/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/send/m.room.message/{txn}"
    request = urllib.request.Request(
        target, data=json.dumps({"msgtype": "m.text", "body": text}).encode(),
        headers={**headers, "Authorization": f"Bearer {token}"}, method="PUT")
    urllib.request.urlopen(request, timeout=30)


# ---------------------------------------------------------------- 状态回填
def task_statuses() -> dict[str, str]:
    proc = subprocess.run(
        ["docker", "exec", CONTROLLER, "agt", "get", "tasks", "-o", "json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0:
        return {}
    mapping = {"completed": "done", "cancelled": "dropped", "canceled": "dropped",
               "failed": "blocked", "rejected": "blocked", "blocked": "blocked",
               "in_progress": "in_progress", "planned": "dispatched"}
    out: dict[str, str] = {}
    for task in json.loads(proc.stdout).get("tasks") or []:
        task_id = task.get("task_id") or task.get("id") or ""
        out[task_id] = mapping.get((task.get("status") or "").lower(), "dispatched")
    return out


def reconcile(store: dict, statuses: dict[str, str]) -> int:
    changed = 0
    for item in store["items"].values():
        task_id = item.get("task_id")
        if task_id and task_id in statuses:
            state = statuses[task_id]
            if state != item.get("state"):
                item["state"] = state
                item["updated_at"] = now_iso()
                changed += 1
    return changed


def link_tasks(store: dict) -> int:
    """把 backlog 条目和平台主任务对上：标题里带 issue 编号即认为同一条。"""
    proc = subprocess.run(
        ["docker", "exec", CONTROLLER, "agt", "get", "tasks", "-o", "json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if proc.returncode != 0:
        return 0
    tasks = (json.loads(proc.stdout) or {}).get("tasks") or []
    linked = 0
    for item in store["items"].values():
        if item.get("task_id"):
            continue
        marker = f"#{item.get('number')}"
        for task in tasks:
            title = task.get("title") or ""
            if marker in title:
                item["task_id"] = task.get("task_id") or task.get("id")
                item["updated_at"] = now_iso()
                linked += 1
                break
    return linked


# ---------------------------------------------------------------- 配额闸门
def quota_status(app: str, mode: str) -> bool:
    """返回是否允许派发。mode=warn 只告警；mode=block 超限/查询失败时 fail-closed。"""
    if mode == "off":
        return True
    try:
        quotas = team_quota.load_quotas()
        # intake 的 --app 可能是 `chip-deep`，profile 目录是 `chipdeep`；两种都认。
        candidates = (f"{app}-squad", f"{app.replace('-', '')}-squad")
        team = next((name for name in candidates if name in quotas), "")
        if not team:
            known = ", ".join(sorted(quotas))
            raise team_quota.QuotaError(f"no quota declared for app {app!r} (known teams: {known})")
        usage, _source = team_quota.load_usage()
        rows = team_quota.evaluate(quotas, usage)
        row = next(item for item in rows if item["team"] == team)
    except Exception as exc:  # noqa: BLE001 - 配额不可用时必须显式决定放行/拒绝
        print(f"[quota] {team}: unavailable ({exc})")
        if mode == "block":
            print("[quota] block: 数据不可用，拒绝派发（fail-closed）")
            return False
        print("[quota] warn: 数据不可用，继续派发（fail-open）")
        return True
    print(f"[quota] {team}: {row['used']:,}/{row['limit']:,} tokens "
          f"({row['ratio'] * 100:.1f}%) {row['status']}")
    if row["status"] == "OVER":
        if mode == "block":
            print("[quota] block: 已超配额，拒绝派发；调高 tokens 或等待窗口滑过后重试")
            return False
        print("[quota] warn: 已超配额，仅告警")
    return True


# ---------------------------------------------------------------- 主流程
def pull(args, token: str, owner: str, name: str) -> int:
    app = args.app
    store = load_store(app)
    issues = fetch_issues(owner, name, args.label, token, args.limit)
    print(f"[pull] {owner}/{name}: {len(issues)} issue(s) with label {args.label}")
    quota_ok = quota_status(app, getattr(args, "quota_mode", "warn"))
    room = args.room or ""
    sent = 0
    for issue in issues:
        action, item = upsert(store, issue, owner, name, app,
                              skip_dispatched=getattr(args, "skip_dispatched", False))
        key = item.get("key") or issue_key(owner, name, issue["number"])
        if action == "skip":
            item = store["items"].get(key) or item
            pending = args.apply and item.get("state") == "queued" and not item.get("dispatched_at")
            if not pending:
                print(f"  - {key} skip ({item.get('state') or 'not ready'})")
                continue
            action = "dispatch"
        directory = spec_path(app, key)
        directory.parent.mkdir(parents=True, exist_ok=True)
        directory.write_text(render_spec(issue, owner, name, app), encoding="utf-8")
        print(f"  - {key} {action}: {item.get('title', '')[:40]} → {item.get('spec')}")
        if item.get("local"):
            # 宿主侧执行的需求（比如改本仓脚本）：登记进 backlog，但永远不发给平台。
            if item.get("state") == "queued":
                item["note"] = "local: 由宿主执行，不派发给平台"
            print("    local: 不派发（宿主执行）")
            continue
        if action in ("new", "dispatch") and args.apply:
            if not quota_ok:
                item["note"] = "quota: 超限/不可用，被 --quota-mode block 拦截"
                print("    quota: blocked")
                continue
            if not room:
                room = manager_room()
            text = request_message(issue, owner, name, key, item["spec"])
            matrix_send(room, text)
            item["state"] = "dispatched"
            item["dispatched_at"] = now_iso()
            sent += 1
            print(f"    sent to manager room {room[:24]}…")
    save_store(app, store)
    print(f"[done] backlog {len(store['items'])} item(s); dispatched this run: {sent}; "
          f"{'applied' if args.apply else 'dry-run (use --apply to send)'}")
    return 0


def show_list(app: str) -> int:
    store = load_store(app)
    print(render_board(store), end="")
    return 0


def gh_comment(key: str, text: str, token: str) -> bool:
    owner_name, _, number = key.partition("#")
    owner, name = owner_name.split("/", 1)
    payload = json.dumps({"body": text}).encode()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{name}/issues/{number}/comments",
        data=payload, method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30)
        return True
    except Exception:  # noqa: BLE001 - 回写失败不应中断状态同步
        return False


def link_existing(app: str, pairs: list[str], token: str, owner: str, name: str) -> int:
    """把已经存在的平台主任务挂到 issue 上，不重新派发。

    为什么需要它：issue 可能是先 `--new-issue` 建、或人先在平台建了任务，
    之后才补登记。如果直接 `--pull --apply`，会把同一条需求再派发一次，
    产生重复主任务。`--link` 只补 backlog 记录，不发消息。
    """
    store = load_store(app)
    linked = 0
    for pair in pairs:
        number, _, task_id = pair.partition("=")
        number = number.strip().lstrip("#")
        task_id = task_id.strip()
        if not number.isdigit() or not task_id:
            print(f"[link] skip {pair!r}：格式应为 ISSUE=TASK-ID")
            continue
        issue = gh(f"/repos/{owner}/{name}/issues/{int(number)}", token)
        if not isinstance(issue, dict) or "number" not in issue:
            print(f"[link] skip #{number}：读取 issue 失败")
            continue
        key = issue_key(owner, name, int(number))
        labels = sorted({label["name"] for label in issue.get("labels") or []})
        item = dict(store["items"].get(key) or {})
        item.update({
            "key": key,
            "number": issue["number"],
            "title": issue.get("title") or "",
            "url": issue.get("html_url") or "",
            "labels": labels,
            "github_updated_at": issue.get("updated_at") or "",
            "updated_at": now_iso(),
            "spec": str(spec_path(app, key).relative_to(ROOT)).replace("\\", "/"),
            "task_id": task_id,
            "dispatched_at": item.get("dispatched_at") or now_iso(),
        })
        if item.get("state") not in ("done", "dropped", "blocked"):
            item["state"] = "in_progress"
        item.setdefault("note", "手工关联：任务已存在，未重复派发")
        store["items"][key] = item
        spec_path(app, key).parent.mkdir(parents=True, exist_ok=True)
        spec_path(app, key).write_text(render_spec(issue, owner, name, app), encoding="utf-8")
        linked += 1
        print(f"[link] {key} -> {task_id}")
    if linked:
        save_store(app, store)
    else:
        print("[link] nothing to link")
    return 0


def show_status(app: str, comment: bool = False) -> int:
    store = load_store(app)
    statuses = task_statuses()
    if not statuses:
        print("[warn] 无法读取平台任务表（controller 不可达？），只打印本地 backlog")
        print(render_board(store), end="")
        return 1
    linked = link_tasks(store)
    changed = reconcile(store, statuses)
    if comment:
        token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT") or ""
        posted = 0
        for item in store["items"].values():
            if not item.get("task_id") or item.get("notified_at"):
                continue
            text = (f"AgentPlatform 已建主任务 `{item['task_id']}`（team chipdeep-squad，"
                    f"当前状态 `{item.get('state')}`）。执行进度见平台任务看板；"
                    f"backlog 记录在 AgentPlatform 仓库 `tasks/backlog/`。")
            if token and gh_comment(item["key"], text, token):
                item["notified_at"] = now_iso()
                posted += 1
        if posted:
            print(f"[status] posted {posted} issue comment(s)")
    save_store(app, store)
    print(f"[status] linked {linked} item(s), reconciled {changed} item(s)")
    print(render_board(store), end="")
    return 0


def check() -> int:
    """离线自检：渲染、去重、门禁、验收抽取。"""
    owner, name = "zhangguanglai", "chip-deep"
    base = {
        "number": 7,
        "title": "补充路径权限边界用例",
        "html_url": "https://github.com/zhangguanglai/chip-deep/issues/7",
        "body": "## 背景\n需要覆盖 Windows 与 Linux 路径。\n\n## 验收\n```\npython -m pytest tests/test_path_authority.py -q\n```\n期望 7 passed。\n",
        "labels": [{"name": READY_LABEL}],
        "updated_at": "2026-12-06T01:00:00Z",
        "user": {"login": "zhangguanglai"},
    }
    failures = 0
    store = {"app": "test", "items": {}, "updated_at": now_iso()}

    action, item = upsert(store, base, owner, name, "test")
    ok = action == "new" and item["state"] == "queued"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} new ready issue -> queued")

    action, _ = upsert(store, base, owner, name, "test")
    ok = action == "skip"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} unchanged issue -> skip (idempotent)")

    changed = dict(base, updated_at="2026-12-06T02:00:00Z")
    action, _ = upsert(store, changed, owner, name, "test")
    ok = action == "refresh"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} edited issue -> refresh")

    held = dict(base, number=8, updated_at="2026-12-06T03:00:00Z",
                labels=[{"name": READY_LABEL}, {"name": HOLD_LABEL}])
    action, item = upsert(store, held, owner, name, "test")
    ok = action == "skip"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} hold label wins over ready")

    unlabeled = dict(base, number=9, updated_at="2026-12-06T04:00:00Z", labels=[])
    action, _ = upsert(store, unlabeled, owner, name, "test")
    ok = action == "skip"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} no ready label -> ignored")

    acceptance = extract_acceptance(base["body"])
    ok = "pytest" in acceptance and "7 passed" in acceptance
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} acceptance section extracted")

    spec = render_spec(base, owner, name, "test")
    ok = "7" in spec and "ai/<task-id>-<slug>" in spec and "验收标准" in spec
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} spec renders source/acceptance/guardrails")

    form = """### 任务 ID

TASK-0004

### 目标

清理 intraday.py 的静默异常并补失败路径测试

### 范围

chipdeep/apps/intraday.py、tests/test_intraday_static.py

### 验收标准

AC-1 python -m pytest tests/test_intraday_static.py -q -> 4 passed

### 风险与回滚

revert 单个 PR
"""
    sections = parse_sections(form)
    ok = len(sections) == 5 and sections["任务 ID"] == "TASK-0004"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} issue form sections parsed")

    ok = issue_task_id(form) == "TASK-0004"
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} task id extracted from form")

    ok = "AC-1" in extract_acceptance(form)
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} acceptance taken from form section")

    form_spec = render_spec(dict(base, body=form), owner, name, "test")
    ok = "TASK-0004" in form_spec and "ai/task-0004-" in form_spec and "风险与回滚" in form_spec
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} form spec carries task id and branch hint")

    print("RESULT", "OK" if failures == 0 else f"FAILED {failures}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app", default=app_name(), help="backlog 归属应用（默认 chip-deep）")
    parser.add_argument("--repo", default="", metavar="OWNER/NAME",
                        help="issue 所在仓（默认取 profile；配置仓自身用 zhangguanglai/agent-platform）")
    parser.add_argument("--label", default=READY_LABEL, help=f"受理标签（默认 {READY_LABEL}）")
    parser.add_argument("--limit", type=int, default=3, help="一次最多处理多少 issue（默认 3）")
    parser.add_argument(
        "--skip-dispatched",
        action="store_true",
        help="自动化轮询用：已有 dispatched/in_progress/done 记录的 issue 不再重新派发",
    )
    parser.add_argument("--room", default="", help="Manager 房间 id（默认从平台查）")
    parser.add_argument("--pull", action="store_true", help="拉取 issue 并更新 backlog（默认 dry-run）")
    parser.add_argument("--apply", action="store_true", help="真的写文件并发送给 Manager")
    parser.add_argument(
        "--quota-mode",
        choices=("off", "warn", "block"),
        default="warn",
        help="派发前的 Team token 配额闸门：warn 只告警，block 超限/查询失败不派发（默认 warn）",
    )
    parser.add_argument("--list", action="store_true", help="打印 backlog")
    parser.add_argument("--status", action="store_true", help="用平台任务表回填 backlog 状态")
    parser.add_argument("--comment", action="store_true", help="回填后把任务号回写到 GitHub issue（需 github_pat）")
    parser.add_argument("--new-issue", metavar="FILE", default="",
                        help="从本地需求稿创建 issue（首行 `# 标题`）；默认 dry-run")
    parser.add_argument("--labels", nargs="+", default=["agent-task", "agent:ready"],
                        help="创建 issue 时带的标签（默认 agent-task agent:ready）")
    parser.add_argument("--check", action="store_true", help="离线自检")
    parser.add_argument("--link", nargs="+", default=[], metavar="ISSUE=TASK",
                        help="把已存在的平台任务挂到 issue 上，不重复派发，如 7=task-abc123")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.repo:
        os.environ["INTAKE_REPO"] = args.repo
    if args.app:
        os.environ["INTAKE_APP"] = args.app

    if args.check:
        return check()
    if args.list:
        return show_list(args.app)
    if args.status:
        return show_status(args.app, comment=args.comment)
    if args.link:
        token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT")
        if not token:
            raise SystemExit("缺少 github_pat 环境变量")
        owner, name = profile_repo()
        return link_existing(args.app, args.link, token, owner, name)
    if args.new_issue:
        token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT")
        if not token:
            raise SystemExit("缺少 github_pat 环境变量")
        return new_issue(args, token)
    if args.pull:
        token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT")
        if not token:
            raise SystemExit("缺少 github_pat 环境变量")
        owner, name = profile_repo()
        return pull(args, token, owner, name)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
