#!/usr/bin/env python3
"""Push the current branch to GitHub using the token in the environment.

Why this exists instead of `git push`:
  - the token must never be written to `.git/config`, a remote URL, or shell history;
    embedding it in the URL also leaks it into `.git/FETCH_HEAD` on some git versions.
  - CI and humans should use the same path, so there is one place to audit.

The token is read from `GITHUB_PAT` (or `github_pat`) and injected for this single
invocation via `git -c http.https://github.com/.extraheader=...`. Git writes the
credential nowhere; `git remote -v` keeps the clean https URL.

Usage:
    python scripts/git_push.py [remote] [branch] [--dry-run]

Exit codes: 0 pushed/verified, 1 push failed, 2 configuration problem.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys

TOKEN_VARS = ("GITHUB_PAT", "github_pat")
HOST = "github.com"

# One-line explanations for the failures worth recognising without a search engine.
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
    "protected branch": ("branch protection rejects the push. The platform pushes ai/** branches "
                         "and opens PRs; `main` is human-merged."),
}


def read_token() -> str | None:
    for name in TOKEN_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def mask(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    positional = [a for a in argv if not a.startswith("-")]
    remote = positional[0] if positional else "origin"
    branch = positional[1] if len(positional) > 1 else None

    token = read_token()
    if not token:
        print(f"[fail] none of {TOKEN_VARS} is set in this shell", file=sys.stderr)
        return 2

    if branch is None:
        proc = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                              capture_output=True, text=True)
        branch = proc.stdout.strip() or "HEAD"

    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    cmd = [
        "git",
        "-c",
        f"http.https://{HOST}/.extraheader=AUTHORIZATION: basic {auth}",
        "push",
        remote,
        branch,
        *(["-n"] if dry_run else []),
    ]
    print(f"[run] git push {remote} {branch}{' (dry-run)' if dry_run else ''}")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = mask((proc.stdout or "") + (proc.stderr or ""), token)
    print(out.strip()[-3000:])

    if proc.returncode == 0:
        print(f"[ok] pushed {remote}/{branch}")
        return 0

    lowered = out.lower()
    for needle, hint in HINTS.items():
        if needle.lower() in lowered:
            print(f"[hint] {hint}", file=sys.stderr)
            break
    print(f"[fail] git push exited {proc.returncode}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
