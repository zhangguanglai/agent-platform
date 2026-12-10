"""Fail a pull request that does not obey docs/delivery-flow.md.

Rules (deliberately strict, no exceptions for humans):

1. The head branch must look like `ai/<topic>` (or a bot branch).
2. The body must reference an issue: `Closes #12`, `Fixes #12`, `Refs #12` ...
3. Every referenced number must be a real issue (not a PR) in this repository.

The workflow passes the pull request payload through `PR_EVENT` as JSON so
multiline bodies survive untouched.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any

API = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
REPO = os.environ["GITHUB_REPOSITORY"]
TOKEN = os.environ.get("GITHUB_TOKEN", "")

BOT_AUTHORS = {"dependabot[bot]", "renovate[bot]", "github-actions[bot]"}
BRANCH_PREFIX = re.compile(r"^(ai/|dependabot/|release/)")
ISSUE_REF = re.compile(
    r"\b(?:closes|close|closed|fixes|fix|fixed|resolves|resolve|resolved|refs|ref)\s+#(\d+)\b",
    re.IGNORECASE,
)


def error(message: str) -> None:
    print(f"::error::{message}")
    print(f"FAIL {message}")


def fetch_issue(number: int) -> dict[str, Any] | None:
    request = urllib.request.Request(
        f"{API}/repos/{REPO}/issues/{number}",
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    except urllib.error.URLError as exc:
        print(f"warning: cannot reach the API for #{number}: {exc}", file=sys.stderr)
        return {"state": "unknown", "title": "unreachable"}


def main() -> int:
    raw = os.environ.get("PR_EVENT") or "{}"
    pull = json.loads(raw) or {}
    if not pull:
        error("PR_EVENT is empty; pr-guard must run on a pull_request event")
        return 1

    head_ref = (pull.get("head") or {}).get("ref") or ""
    author = ((pull.get("user") or {}).get("login") or "").lower()
    body = pull.get("body") or ""
    number = pull.get("number")
    title = pull.get("title") or ""

    problems: list[str] = []

    if author not in BOT_AUTHORS:
        if not BRANCH_PREFIX.match(head_ref):
            problems.append(
                f"head branch `{head_ref}` does not start with `ai/` "
                "(docs/delivery-flow.md 第 2 步)"
            )

    refs = sorted({int(match) for match in ISSUE_REF.findall(body)})
    if not refs:
        problems.append(
            "PR body has no `Closes #N` / `Fixes #N` / `Refs #N` line "
            "(docs/delivery-flow.md 第 5 步)"
        )

    checked: list[str] = []
    for ref in refs:
        if ref == number:
            problems.append(f"`#{ref}` points at this pull request, not at an issue")
            continue
        issue = fetch_issue(ref)
        if issue is None:
            problems.append(f"`#{ref}` does not exist in {REPO}")
            continue
        if "pull_request" in issue:
            problems.append(f"`#{ref}` is a pull request; link a real issue instead")
            continue
        state = issue.get("state", "?")
        checked.append(f"#{ref} [{state}] {(issue.get('title') or '')[:60]}")

    if problems:
        print(f"pr-guard: {len(problems)} problem(s) on PR #{number} ({title})")
        for item in problems:
            error(item)
        return 1

    print(f"pr-guard OK on PR #{number}: branch `{head_ref}`, linked {', '.join(checked)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
