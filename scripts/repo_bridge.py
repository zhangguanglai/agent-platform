#!/usr/bin/env python3
"""Hand a worker's code changes back to the real repository (option A+).

The worker edits its own copy at `/workspace/<repo>` and cannot reach GitHub.
This script pulls the diff out of the worker, checks it against the repo guard
rails (paths, size), applies it to a throwaway worktree of the host repository,
commits it on an `ai/**` branch and optionally pushes + opens a PR.

Usage:
    python scripts/repo_bridge.py --worker chipdeep-python-dev --task TASK-0006 --slug bridge-demo
    python scripts/repo_bridge.py --worker chipdeep-python-dev --task TASK-0006 --slug bridge-demo --apply --pr

Dry-run is the default: it extracts the patch, prints the stat and runs the guards.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOST_REPO = Path(r"D:\MyWorkspace\chip-deep")
DEFAULT_WORKER_REPO = "/workspace/chip-deep"
WORKER_PREFIX = "agentteams-worker-"

MAX_FILES = 3
MAX_LINES = 400
FORBIDDEN = re.compile(r"(^|/)(data/|\.env|.*\.db$|.*\.sqlite$|secrets/)")
SECRET = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|BEGIN (RSA|OPENSSH) PRIVATE KEY)")


class Checks:
    def __init__(self) -> None:
        self.errors = 0

    def ok(self, msg: str) -> None:
        print(f"  [PASS] {msg}")

    def fail(self, msg: str) -> None:
        self.errors += 1
        print(f"  [FAIL] {msg}")


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 300) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, timeout=timeout)


def docker(*args: str, timeout: int = 300) -> subprocess.CompletedProcess[bytes]:
    return run(["docker", *args], timeout=timeout)


def extract_patch(worker: str, repo: str, check: Checks) -> bytes:
    script = (
        f"cd {repo} && git add -A -N >/dev/null 2>&1; "
        # 基线优先用 repo_sync 记录的快照 SHA：worker 工作区可能检出的是一条
        # 长期分支（如 ai/task-0003-*），直接 diff origin/main 会把分支历史里
        # 与本次任务无关的提交一起算进补丁。
        f"base=$(cat /workspace/.repo-sync/{Path(repo).name}.head 2>/dev/null || true); "
        f"if [ -z \"$base\" ] || ! git cat-file -e \"$base^{{commit}}\" 2>/dev/null; then "
        f"base=$(git rev-parse --verify -q origin/main || git rev-parse HEAD); fi; "
        'git diff "$base" --binary --no-color'
    )
    res = docker("exec", worker, "sh", "-c", script, timeout=180)
    if res.returncode != 0:
        check.fail(f"diff failed: {res.stderr.decode('utf-8', 'replace')[:200]}")
        return b""
    return res.stdout


def guard(patch: bytes, check: Checks) -> list[str]:
    text = patch.decode("utf-8", "replace")
    files = re.findall(r"^diff --git a/(\S+) b/(\S+)", text, re.M)
    added = sum(1 for line in text.splitlines() if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in text.splitlines() if line.startswith("-") and not line.startswith("---"))
    changed = len(files)
    if changed == 0:
        check.fail("patch touches no files")
    elif changed > MAX_FILES:
        check.fail(f"patch touches {changed} files (limit {MAX_FILES})")
    else:
        check.ok(f"{changed} file(s), +{added}/-{removed} lines")
    if added + removed > MAX_LINES:
        check.fail(f"patch is {added + removed} changed lines (limit {MAX_LINES})")
    for _, target in files:
        if FORBIDDEN.search(target):
            check.fail(f"forbidden path in patch: {target}")
    if SECRET.search(text):
        check.fail("patch looks like it contains a secret")
    return [t for _, t in files]


def host_git(host: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess[bytes]:
    return run(["git", "-C", str(host), *args], timeout=timeout)


def prepare_worktree(host: Path, base: str, worktree: Path, check: Checks) -> bool:
    if worktree.exists():
        shutil.rmtree(worktree, ignore_errors=True)
    worktree.parent.mkdir(parents=True, exist_ok=True)
    res = host_git(host, "worktree", "add", "--detach", str(worktree), base)
    if res.returncode != 0:
        check.fail(f"worktree add failed: {res.stderr.decode('utf-8', 'replace')[:200]}")
        return False
    check.ok(f"worktree {worktree} at {base[:8]}")
    return True


def commit(worktree: Path, branch: str, message: str, patch_file: Path, check: Checks) -> bool:
    apply_res = host_git(worktree, "apply", "--binary", "--check", str(patch_file))
    if apply_res.returncode != 0:
        check.fail(f"patch does not apply: {apply_res.stderr.decode('utf-8', 'replace')[:300]}")
        return False
    host_git(worktree, "apply", "--binary", str(patch_file))
    host_git(worktree, "checkout", "-B", branch)
    host_git(worktree, "add", "-A")
    res = host_git(worktree, "commit", "-m", message)
    if res.returncode != 0:
        check.fail(f"commit failed: {res.stderr.decode('utf-8', 'replace')[:200]}")
        return False
    sha = host_git(worktree, "rev-parse", "--short", "HEAD").stdout.decode().strip()
    check.ok(f"commit {sha} on {branch}")
    return True


def push(worktree: Path, host: Path, branch: str, check: Checks) -> bool:
    token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT")
    if not token:
        check.fail("github_pat is not set")
        return False
    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    head = f"AUTHORIZATION: basic {auth}"
    res = run(["git", "-C", str(worktree), "-c", f"http.https://github.com/.extraheader={head}",
               "push", "origin", f"HEAD:refs/heads/{branch}"], timeout=300)
    if res.returncode != 0:
        print(res.stderr.decode("utf-8", "replace")[-300:])
        check.fail("push failed")
        return False
    check.ok(f"pushed {branch}")
    return True


def open_pr(host: Path, branch: str, base: str, title: str, body: str, check: Checks) -> bool:
    token = os.environ.get("github_pat") or os.environ.get("GITHUB_PAT")
    url = host_git(host, "remote", "get-url", "origin").stdout.decode().strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", url)
    if not m:
        check.fail(f"cannot parse remote {url}")
        return False
    slug = f"{m.group(1)}/{m.group(2)}"
    payload = json.dumps({"title": title, "head": branch, "base": base, "body": body}).encode()
    req = urllib_request(slug, payload, token)
    if req is None:
        check.fail("PR creation failed")
        return False
    check.ok(f"PR #{req['number']}: {req['html_url']}")
    return True


def urllib_request(slug: str, payload: bytes, token: str, retries: int = 3):
    import urllib.error
    import urllib.request

    url = f"https://api.github.com/repos/{slug}/pulls"
    for attempt in range(retries):
        req = urllib.request.Request(url, data=payload, method="POST", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "User-Agent": "agent-platform", "Accept": "application/vnd.github+json"})
        try:
            return json.load(urllib.request.urlopen(req, timeout=45))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode()[:300]
            if exc.code == 422 and "already exists" in body:
                print("  [note] PR already exists for this branch")
                return {"number": 0, "html_url": "(existing)"}
            if exc.code < 500:
                print(f"  [http {exc.code}] {body}")
                return None
        except Exception:
            pass
        time.sleep(3 + attempt * 4)
    return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Hand a worker diff back to the real repository.")
    ap.add_argument("--worker", required=True, help="worker name, e.g. chipdeep-python-dev")
    ap.add_argument("--task", required=True, help="task id, e.g. TASK-0006")
    ap.add_argument("--slug", default="", help="branch suffix; default from --task")
    ap.add_argument("--host-repo", default=str(DEFAULT_HOST_REPO))
    ap.add_argument("--worker-repo", default=DEFAULT_WORKER_REPO)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--apply", action="store_true", help="apply + commit (default: dry-run)")
    ap.add_argument("--pr", action="store_true", help="push + open PR (implies --apply)")
    ap.add_argument("--title", default="")
    args = ap.parse_args(argv)

    host = Path(args.host_repo)
    worker = args.worker if args.worker.startswith(WORKER_PREFIX) else WORKER_PREFIX + args.worker
    slug = args.slug or args.task.lower().replace("_", "-")
    branch = f"ai/{args.task.lower()}-{slug}"
    check = Checks()

    if not host.is_dir():
        print(f"[FAIL] host repo not found: {host}")
        return 1

    patch = extract_patch(worker, args.worker_repo, check)
    if check.errors:
        return 1
    print(f"patch {len(patch)} bytes from {worker}:{args.worker_repo}")

    tmp = ROOT / ".tmp" / "bridge"
    tmp.mkdir(parents=True, exist_ok=True)
    patch_file = tmp / f"{args.task}.patch"
    patch_file.write_bytes(patch)
    print(f"patch saved to {patch_file}")

    files = guard(patch, check)
    for f in files:
        print(f"  file: {f}")
    if check.errors:
        print("\nRESULT FAIL: guards rejected the patch")
        return 1
    if not args.apply and not args.pr:
        print("\nDRY-RUN ok. Re-run with --apply --pr to commit and open a PR.")
        return 0

    worktree = tmp / "worktree"
    if not prepare_worktree(host, args.base, worktree, check):
        return 1
    message = f"{args.task}: {args.title or slug.replace('-', ' ')}"
    if not commit(worktree, branch, message, patch_file, check):
        return 1

    pr_url = ""
    if args.pr:
        if not push(worktree, host, branch, check):
            return 1
        title = args.title or f"{args.task}: {slug.replace('-', ' ')}"
        body = (
            f"Automated hand-off from worker `{worker}` for {args.task}.\n\n"
            f"Files: {', '.join(files)}\n\n"
            "Generated by `scripts/repo_bridge.py`; a human reviews and merges."
        )
        if open_pr(host, branch, args.base.split("/")[-1], title, body, check):
            pr_url = "opened"

    evidence = {
        "task": args.task,
        "worker": worker,
        "branch": branch,
        "files": files,
        "patch_bytes": len(patch),
        "pr": pr_url,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    out = ROOT / "evals" / "results" / f"bridge-{args.task}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nevidence {out}")

    if check.errors:
        print(f"RESULT FAIL: {check.errors} error(s)")
        return 1
    print(f"RESULT OK: {branch} ready")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
