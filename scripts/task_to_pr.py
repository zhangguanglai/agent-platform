#!/usr/bin/env python3
"""Turn a completed AgentTeams task into a business-repo branch + PR.

The platform stops at `agt task files` (artifacts). This closes the last mile:
pick a task's deliverables, rebuild the branch in a throwaway git worktree, run
the repo checks, and open a PR through the GitHub API.

Safety defaults:
  * dry-run unless ``--apply``;
  * never pushes to the default branch, never merges, never touches the
    business repo working copy (a git worktree is used);
  * refuses tasks whose status is not ``completed``.

Usage::

    python scripts/task_to_pr.py --task task-670b6bb8 --app chipdeep
    python scripts/task_to_pr.py --task task-670b6bb8 --app chipdeep --apply
    python scripts/task_to_pr.py --poll --app chipdeep --since-hours 12
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "agentteams-controller"
WORKTREE_ROOT = ROOT / ".tmp" / "task-to-pr"
REPORT_DIR = ROOT / "evals" / "results" / "task-to-pr"
API = "https://api.github.com"
PATCH_SUFFIXES = (".patch", ".diff")
NON_DELIVERABLE = (
    "result.md", "review.md", "recon.md", "report.md", "pre-fix-crash.txt",
    "implementation-report.md", "implementation.md", "verification-report.md",
    "test-report.md", "summary-sample.json", "baseline.md",
)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str, limit: int = 40) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:limit].rstrip("-") or "task"


def issue_number(title: str) -> int | None:
    match = re.search(r"#(\d+)", title)
    return int(match.group(1)) if match else None


def run(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True, encoding="utf-8")
    return proc.returncode, (proc.stdout + proc.stderr).strip()


# --------------------------------------------------------------------- platform


def agt(*args: str) -> str:
    proc = subprocess.run(["docker", "exec", CONTROLLER, "agt", *args],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise SystemExit(f"agt {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def task_detail(task_id: str, team: str) -> dict:
    data = json.loads(agt("task", "get", task_id, "--team", team))
    return data.get("task") or data


def node_artifacts(exec_id: str, team: str) -> list[dict]:
    raw = agt("task", "files", "list", exec_id, "--team", team) or "{}"
    return json.loads(raw).get("files") or []


def download_artifact(exec_id: str, artifact: dict, team: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = "/tmp/task-to-pr.bin"
    subprocess.run(["docker", "exec", CONTROLLER, "sh", "-c", f"rm -f {tmp}"],
                   capture_output=True)
    agt("task", "files", "get", exec_id, "--team", team,
        "--artifact", artifact["artifactId"], "--output", tmp)
    proc = subprocess.run(["docker", "cp", f"{CONTROLLER}:{tmp}", str(dest)],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise SystemExit(f"docker cp failed for {artifact['name']}: {proc.stderr.strip()}")
    return dest


def profile(app: str) -> dict:
    import yaml

    path = ROOT / "profiles" / app / "profile.yaml"
    if not path.exists():
        raise SystemExit(f"unknown app {app!r}: {path} does not exist")
    spec = ((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("spec") or {})
    repo = spec.get("repo") or (spec.get("repos") or [{}])[0]
    if not repo.get("url") or not repo.get("localPath"):
        raise SystemExit(f"profile {app!r} needs repo.url and repo.localPath")
    return {"app": app, "team": spec.get("team"), "repo": repo}


# ------------------------------------------------------------------- deliverables


def pick_deliverables(task: dict, team: str, download_dir: Path) -> tuple[list[dict], list[str]]:
    """Return (deliverables, notes).

    A deliverable is either {"kind": "patch", "path": Path, "origin": name} or
    {"kind": "file", "path": Path, "target": repo-relative name, "origin": node}.
    Patches win: when any node produced a ``.patch``/``.diff`` we ignore loose
    files (they would otherwise duplicate or contradict the patch).
    """
    notes: list[str] = []
    patches: list[dict] = []
    files: list[dict] = []
    for node in task.get("nodes") or []:
        if node.get("status") != "completed":
            notes.append(f"skip node {node.get('id')} ({node.get('status')})")
            continue
        exec_id = node.get("taskId")
        if not exec_id:
            continue
        for art in node_artifacts(exec_id, team):
            name = art["name"]
            if name.lower().endswith(PATCH_SUFFIXES):
                dest = download_artifact(exec_id, art, team, download_dir / Path(name).name)
                patches.append({"kind": "patch", "path": dest, "origin": f"{node.get('id')}/{name}"})
            elif name.rsplit("/", 1)[-1] in NON_DELIVERABLE or name.startswith(("logs/", "baseline/", "progress/")):
                continue
            elif "/" in name:
                dest = download_artifact(exec_id, art, team, download_dir / name)
                files.append({"kind": "file", "path": dest, "target": name,
                              "origin": f"{node.get('id')}/{name}"})
    if patches:
        if files:
            notes.append(f"ignored {len(files)} loose file artifact(s) because a patch exists")
        return patches, notes
    return files, notes


def prepare_worktree(repo_local: str, base: str, branch: str, worktree: Path) -> Path:
    local = Path(repo_local)
    if not local.exists():
        raise SystemExit(f"business repo not found: {local}")
    code, out = run(["git", "-C", str(local), "fetch", "origin", base])
    if code != 0:
        raise SystemExit(f"git fetch failed: {out}")
    if worktree.exists():
        run(["git", "-C", str(local), "worktree", "remove", "--force", str(worktree)])
        shutil.rmtree(worktree, ignore_errors=True)
    run(["git", "-C", str(local), "worktree", "prune"])
    code, out = run(["git", "-C", str(local), "rev-parse", "--verify", f"origin/{base}"])
    rev = f"origin/{base}"
    if code != 0:
        code, out = run(["git", "-C", str(local), "rev-parse", "--verify", base])
        rev = base
    if code != 0:
        raise SystemExit(f"base {base!r} not found: {out}")
    code, out = run(["git", "-C", str(local), "worktree", "add", "-B", branch, str(worktree), rev])
    if code != 0:
        raise SystemExit(f"git worktree add failed: {out}")
    return worktree


def apply_deliverables(worktree: Path, deliverables: list[dict]) -> list[str]:
    changed: list[str] = []
    for item in deliverables:
        if item["kind"] == "patch":
            code, out = run(["git", "-C", str(worktree), "apply", "--3way",
                             "--whitespace=nowarn", str(item["path"])])
            if code != 0:
                raise SystemExit(f"patch {item['origin']} does not apply: {out}")
        else:
            target = worktree / item["target"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item["path"], target)
    code, out = run(["git", "-C", str(worktree), "status", "--porcelain", "-uall"])
    if code != 0:
        raise SystemExit(f"git status failed: {out}")
    for line in out.splitlines():
        if not line.strip():
            continue
        rel = line[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        if rel and rel not in changed:
            changed.append(rel)
    return changed


# ------------------------------------------------------------------------- checks


def run_checks(worktree: Path, checks: list[str]) -> list[dict]:
    results = []
    for command in checks:
        code, out = run(command.split(), worktree)
        results.append({"command": command, "exit_code": code,
                        "tail": "\n".join(out.splitlines()[-8:])})
    return results


# ------------------------------------------------------------------------ github


def gh(method: str, path: str, body: dict | None = None) -> dict:
    token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT")
    if not token:
        raise SystemExit("set github_pat (or GITHUB_PAT) to talk to GitHub")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            if exc.code == 429 or exc.code >= 500:
                time.sleep(2 * (attempt + 1))
                continue
            raise SystemExit(f"HTTP {exc.code} {method} {path}: {detail}")
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 * (attempt + 1))
    return {}


def repo_slug(url: str) -> str:
    match = re.search(r"github\.com[:/](?P<slug>[^/]+/[^/]+?)(?:\.git)?$", url.strip())
    if not match:
        raise SystemExit(f"cannot derive owner/repo from {url!r}")
    return match.group("slug")


def push_branch(slug: str, base: str, branch: str, message: str,
                worktree: Path, changed: list[str]) -> str:
    if not changed:
        raise SystemExit("nothing to commit")
    base_sha = gh("GET", f"/repos/{slug}/git/ref/heads/{base}")["object"]["sha"]
    blobs = []
    for rel in changed:
        raw = (worktree / rel).read_bytes()
        blob = gh("POST", f"/repos/{slug}/git/blobs",
                  {"content": base64.b64encode(raw).decode(), "encoding": "base64"})
        blobs.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    base_tree = gh("GET", f"/repos/{slug}/git/commits/{base_sha}")["tree"]["sha"]
    tree = gh("POST", f"/repos/{slug}/git/trees", {"base_tree": base_tree, "tree": blobs})
    commit = gh("POST", f"/repos/{slug}/git/commits",
                {"message": message, "tree": tree["sha"], "parents": [base_sha]})
    try:
        gh("POST", f"/repos/{slug}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    except SystemExit as exc:
        if "already exists" not in str(exc):
            raise
        gh("PATCH", f"/repos/{slug}/git/refs/heads/{branch}",
           {"sha": commit["sha"], "force": True})
    return commit["sha"]


def open_pr(slug: str, branch: str, base: str, title: str, body: str) -> dict:
    try:
        return gh("POST", f"/repos/{slug}/pulls",
                  {"title": title, "head": branch, "base": base, "body": body})
    except SystemExit as exc:
        if "A pull request already exists" not in str(exc):
            raise
        for pr in gh("GET", f"/repos/{slug}/pulls?state=open&head={slug.split('/')[0]}:{branch}"):
            return pr
        raise


# ------------------------------------------------------------------------ closing


def close_out(args: argparse.Namespace) -> dict:
    prof = profile(args.app)
    slug = repo_slug(prof["repo"]["url"])
    base = args.base or prof["repo"].get("defaultBranch", "main")
    task = task_detail(args.task, prof["team"])
    status = task.get("status")
    title = task.get("title") or args.task
    number = issue_number(title)
    if number is None:
        raise SystemExit(f"cannot find an issue number in task title {title!r}")

    # docs/delivery-flow.md step 1: the issue must exist before a branch is cut.
    issue = gh("GET", f"/repos/{slug}/issues/{number}")
    if "pull_request" in issue:
        raise SystemExit(f"#{number} is a pull request, not an issue")
    if issue.get("state") != "open":
        print(f"warning: #{number} is {issue.get('state')}, continuing because the task is"
              f" {status}", file=sys.stderr)

    report = {"task": args.task, "app": args.app, "title": title, "status": status,
              "issue_state": issue.get("state"),
              "issue": number, "generated_at": now(), "applied": bool(args.apply)}

    if status != "completed" and not args.force:
        report["result"] = "refused: task is not completed"
        return report

    download_dir = WORKTREE_ROOT / args.task / "artifacts"
    deliverables, notes = pick_deliverables(task, prof["team"], download_dir)
    report["notes"] = notes
    report["deliverables"] = [d["origin"] for d in deliverables]
    if not deliverables:
        report["result"] = "no deliverable artifacts"
        return report

    task_id_short = args.task.split("-")[-1][:8]
    branch = args.branch or f"ai/{args.app}-{task_id_short}-{slugify(title, 32)}"
    worktree = WORKTREE_ROOT / args.task / "worktree"
    prepare_worktree(prof["repo"]["localPath"], base, branch, worktree)
    changed = apply_deliverables(worktree, deliverables)
    report["branch"] = branch
    report["changed"] = changed
    if not changed:
        report["result"] = "deliverables applied but produced no diff"
        return report

    checks = args.check or []
    results = run_checks(worktree, checks)
    report["checks"] = results
    failed = [r for r in results if r["exit_code"] != 0]
    if failed and not args.allow_check_failure:
        report["result"] = "checks failed; fix before --apply"
        return report

    if not args.apply:
        report["result"] = "dry-run: branch/PR not created"
        return report

    message = f"{args.title or title}\n\nCloses #{number}"
    sha = push_branch(slug, base, branch, message, worktree, changed)
    body = (f"Closes #{number}\n\n由 `scripts/task_to_pr.py` 从任务 `{args.task}` 的产物生成。\n\n"
            f"- 分支：`{branch}`\n- 产物：{', '.join(report['deliverables'])}\n"
            f"- 校验：{json.dumps(results, ensure_ascii=False)}")
    pr = open_pr(slug, branch, base, args.title or title, body)
    report.update({"commit": sha, "pr": pr.get("number"), "pr_url": pr.get("html_url"),
                   "result": "opened"})
    return report


def poll(args: argparse.Namespace) -> list[dict]:
    prof = profile(args.app)
    slug = repo_slug(prof["repo"]["url"])
    listed = json.loads(agt("get", "tasks", "-o", "json")).get("tasks") or []

    closed: set[int] = set()
    try:
        pulls = gh("GET", f"/repos/{slug}/pulls?state=all&per_page=100&sort=created&direction=desc")
        for pr in pulls:
            for match in re.finditer(r"Closes #(\d+)", pr.get("body") or ""):
                closed.add(int(match.group(1)))
    except SystemExit as exc:
        print(f"warning: cannot list PRs, dedupe disabled ({exc})", file=sys.stderr)

    rows = []
    seen: set[str] = set()
    for item in listed:
        if item.get("status") != "completed":
            continue
        title = item.get("title") or ""
        if item.get("main_task_id") and item.get("main_task_id") != item.get("task_id"):
            continue
        number = issue_number(title)
        if number is None or number in closed:
            continue
        task_id = item.get("task_id")
        if not task_id or task_id in seen:
            continue
        seen.add(task_id)
        rows.append({"task": task_id, "issue": number, "title": title})
    rows.sort(key=lambda row: row["issue"])
    return rows[: args.limit]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", help="main task id (task-...)")
    parser.add_argument("--app", default="chipdeep", help="profile name, e.g. chipdeep")
    parser.add_argument("--base", help="base branch (default: profile defaultBranch)")
    parser.add_argument("--branch", help="override the generated branch name")
    parser.add_argument("--title", help="override the commit/PR title")
    parser.add_argument("--check", action="append", default=[], metavar="CMD",
                        help="verification command run in the worktree (repeatable)")
    parser.add_argument("--allow-check-failure", action="store_true")
    parser.add_argument("--apply", action="store_true", help="really push the branch and open the PR")
    parser.add_argument("--force", action="store_true", help="ignore a non-completed status (manual only)")
    parser.add_argument("--poll", action="store_true", help="list recently completed tasks that need a PR")
    parser.add_argument("--since-hours", type=int, default=12)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if args.poll:
        rows = poll(args)
        for row in rows:
            print(f"{row['task']}\t{row['title']}")
        print(f"RESULT OK: {len(rows)} completed task(s) waiting for a PR")
        return 0

    if not args.task:
        parser.error("--task is required unless --poll is used")

    report = close_out(args)
    path = REPORT_DIR / f"{args.task}-{now().replace(':', '')}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"report: {path}")
    return 0 if report.get("result") in ("opened", "dry-run: branch/PR not created") else 1


if __name__ == "__main__":
    sys.exit(main())
