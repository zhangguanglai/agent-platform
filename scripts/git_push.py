#!/usr/bin/env python3
"""Push a branch to GitHub and optionally open a pull request.

Why this exists instead of `git push`:
  - the token must never be written to `.git/config`, a remote URL, or shell history;
    embedding it in the URL also leaks it into `.git/FETCH_HEAD` on some git versions.
  - CI and humans should use the same path, so there is one place to audit.

Why `--pr`: `main` is protected (no direct pushes). The platform model is "push `ai/**`,
open a PR, a human merges". Asking a human to click through the web form on every push
just moves the work, so the script opens the PR itself and prints its number and URL.

The token is read from `GITHUB_PAT` (or `github_pat`) and injected for this single
invocation via `git -c http.https://github.com/.extraheader=...`. Git writes the
credential nowhere; `git remote -v` keeps the clean https URL.

Usage:
    python scripts/git_push.py                          # push the current branch
    python scripts/git_push.py --branch ai/foo --pr     # push and open a PR into main
    python scripts/git_push.py --branch ai/foo --pr --title "..." --body "..."
    python scripts/git_push.py --branch ai/foo --create # create the branch at HEAD first
    python scripts/git_push.py --dry-run

Required token permissions: Contents: Read and write; Workflows: Read and write (if the
repo contains .github/workflows/**); Pull requests: Read and write (for --pr).

Exit codes: 0 pushed (and PR opened if asked), 1 push/PR failed, 2 configuration problem.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

TOKEN_VARS = ("GITHUB_PAT", "github_pat")
HOST = "github.com"
API = "https://api.github.com"

HINTS = {
    "workflow scope": (
        "the token lacks the Workflows permission. A fine-grained PAT that pushes a repo "
        "containing .github/workflows/** needs Repository permissions -> Workflows: Read and write. "
        "Grant it, then re-run this script; no history rewrite is needed."
    ),
    "could not read Username": (
        "no credential reached git. Check that GITHUB_PAT is set in this shell "
        "(`Test-Path Env:GITHUB_PAT` on PowerShell) and is not empty."
    ),
    "Repository not found": (
        "the token cannot see the repo. For fine-grained PATs the repository must be "
        "explicitly selected under 'Repository access', and Contents must be Read and write."
    ),
    "protected branch": (
        "branch protection rejects direct pushes to this branch. Push an `ai/**` branch and "
        "open a PR instead: `python scripts/git_push.py --branch ai/<name> --create --pr`."
    ),
}


def read_token() -> str | None:
    for name in TOKEN_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def mask(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def remote_slug(remote: str) -> str:
    """zhangguanglai/agent-platform from the origin URL."""
    url = (git("remote", "get-url", remote).stdout or "").strip()
    match = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?$", url)
    if not match:
        raise SystemExit(f"cannot parse owner/repo from remote {remote!r} url {url!r}")
    return f"{match.group(1)}/{match.group(2)}"


def api(method: str, path: str, token: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        API + path, data=data, method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")
        try:
            return error.code, json.loads(body)
        except ValueError:
            return error.code, {"message": body[:400]}


def push(remote: str, branch: str, token: str, dry_run: bool) -> tuple[int, str]:
    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    cmd = [
        "git", "-c", f"http.https://{HOST}/.extraheader=AUTHORIZATION: basic {auth}",
        "push", remote, f"{branch}:{branch}", *(["-n"] if dry_run else []),
    ]
    print(f"[run] git push {remote} {branch}{' (dry-run)' if dry_run else ''}")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = mask((proc.stdout or "") + (proc.stderr or ""), token)
    print(out.strip()[-3000:])
    return proc.returncode, out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", help="branch to push (default: current branch)")
    parser.add_argument("--create", action="store_true", help="create --branch at HEAD before pushing")
    parser.add_argument("--pr", action="store_true", help="open a pull request after pushing")
    parser.add_argument("--base", default="main", help="PR base branch (default: main)")
    parser.add_argument("--title", default=None)
    parser.add_argument("--body", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    token = read_token()
    if not token:
        print(f"[fail] none of {TOKEN_VARS} is set in this shell", file=sys.stderr)
        return 2

    branch = args.branch or (git("rev-parse", "--abbrev-ref", "HEAD").stdout or "").strip()
    if not branch or branch == "HEAD":
        print("[fail] cannot determine the current branch (detached HEAD?)", file=sys.stderr)
        return 2

    if args.create and branch != args.base:
        head = (git("rev-parse", "--abbrev-ref", "HEAD").stdout or "").strip()
        if head != branch:
            proc = git("checkout", "-b", branch)
            if proc.returncode != 0:
                print(mask(proc.stderr, token), file=sys.stderr)
                return 1
            print(f"[ok] created local branch {branch} at HEAD")

    code, out = push(args.remote, branch, token, args.dry_run)
    if code != 0:
        lowered = out.lower()
        for needle, hint in HINTS.items():
            if needle.lower() in lowered:
                print(f"[hint] {hint}", file=sys.stderr)
                break
        print(f"[fail] git push exited {code}", file=sys.stderr)
        return 1
    print(f"[ok] pushed {args.remote}/{branch}")

    if not args.pr or args.dry_run:
        return 0

    slug = remote_slug(args.remote)
    title = args.title or f"{branch}: {len(git('log', f'{args.base}..{branch}', '--format=%s').stdout.splitlines()) or 'n'} commit(s)"
    body = args.body or "Pushed by `scripts/git_push.py`.\n\nThe platform never merges its own PRs; a human reviews and merges."
    status, payload = api("POST", f"/repos/{slug}/pulls", token,
                          {"title": title, "head": branch, "base": args.base, "body": body})
    if status == 201:
        print(f"[ok] PR #{payload['number']} opened: {payload['html_url']}")
        print(f"[next] CI will run on the PR; a human merges. `main` stays protected.")
        return 0
    if status == 422 and "already exists" in json.dumps(payload).lower():
        status2, existing = api("GET", f"/repos/{slug}/pulls?state=open&head={slug.split('/')[0]}:{branch}", token)
        if status2 == 200 and existing:
            print(f"[ok] PR already open: #{existing[0]['number']} {existing[0]['html_url']}")
            return 0
    print(f"[fail] could not open PR ({status}): {json.dumps(payload, ensure_ascii=False)[:500]}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
