"""Fail a pull request that does not obey docs/delivery-flow.md.

Rules (deliberately strict, no exceptions for humans):

1. The head branch must look like `ai/<topic>` (or a bot branch).
2. The body must reference an issue: `Closes #12`, `Fixes #12`, `Refs #12` ...
   The reference must be **outside** fenced code blocks and inline code.
   GitHub ignores closing keywords inside code, so `` `Closes #12` `` looks
   correct in review but never closes the issue (this happened twice on
   2026-12-11: PRs #89/#91 merged, issues #88/#90 stayed open).
3. Every referenced number must be a real issue (not a PR) in this repository.

The workflow passes the pull request payload through `PR_EVENT` as JSON so
multiline bodies survive untouched.

Local dry run of the pure logic (no network, no GITHUB_REPOSITORY needed):

    python .github/scripts/check_pr_issue.py --selftest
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
TOKEN = os.environ.get("GITHUB_TOKEN", "")

BOT_AUTHORS = {"dependabot[bot]", "renovate[bot]", "github-actions[bot]"}
BRANCH_PREFIX = re.compile(r"^(ai/|dependabot/|release/)")
ISSUE_REF = re.compile(
    r"\b(?:closes|close|closed|fixes|fix|fixed|resolves|resolve|resolved|refs|ref)\s+#(\d+)\b",
    re.IGNORECASE,
)
FENCE = re.compile(r"(?ms)^[ \t]*(?:```|~~~).*?^[ \t]*(?:```|~~~)[ \t]*$")
INLINE_CODE = re.compile(r"`[^`\n]*`")


def repo_slug() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def split_code(body: str) -> tuple[str, str]:
    """Return (text outside code, text inside code blocks/inline code)."""
    removed: list[str] = []

    def drop_fence(match: re.Match[str]) -> str:
        removed.append(match.group(0))
        return "\n" * match.group(0).count("\n")

    outside = FENCE.sub(drop_fence, body)

    def drop_inline(match: re.Match[str]) -> str:
        removed.append(match.group(0))
        return " "

    outside = INLINE_CODE.sub(drop_inline, outside)
    return outside, "\n".join(removed)


def find_refs(body: str) -> tuple[list[int], list[int]]:
    """(refs that GitHub will act on, refs that are only inside code)."""
    outside, inside = split_code(body)
    live = sorted({int(n) for n in ISSUE_REF.findall(outside)})
    dead = sorted({int(n) for n in ISSUE_REF.findall(inside)})
    return live, dead


def error(message: str) -> None:
    print(f"::error::{message}")
    print(f"FAIL {message}")


def fetch_issue(number: int) -> dict[str, Any] | None:
    request = urllib.request.Request(
        f"{API}/repos/{repo_slug()}/issues/{number}",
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


def selftest() -> int:
    cases = [
        ("inline code only", "`Closes #88`", [], [88]),
        ("plain line", "## 背景\nCloses #3 and Refs #4", [3, 4], []),
        ("fence only", "```\nCloses #9\n```", [], [9]),
        ("outside plus fence", "Refs #4\n```\nCloses #9\n```", [4], [9]),
        ("outside plus inline", "Closes #3\n`Refs #4`", [3], [4]),
        ("inline mention twice", "见 `` `Closes #90` `` 的写法", [], [90]),
    ]
    failed = 0
    for name, body, want_live, want_dead in cases:
        live, dead = find_refs(body)
        ok = live == want_live and dead == want_dead
        print(f"  [{'ok' if ok else 'FAIL'}]  {name}: live={live} dead={dead}")
        failed += 0 if ok else 1
    print("SELFTEST", "PASS" if not failed else f"FAIL ({failed})")
    return 0 if not failed else 1


def main() -> int:
    if "--selftest" in sys.argv[1:]:
        return selftest()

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

    # Bots (dependabot/renovate) never start from an issue: their branch name
    # and body are generated. Skipping both rules for them keeps dependency
    # PRs green without weakening the rule for humans and agents.
    refs, dead_refs = find_refs(body)
    if author in BOT_AUTHORS:
        print(f"pr-guard: {author} is a dependency bot; skipping branch/issue rules")
    elif not refs:
        if dead_refs:
            problems.append(
                "closing keyword is only inside code (inline `code` or a fence); "
                "GitHub ignores it, so the issue will never close. Remove the "
                f"backticks/fence from e.g. `Closes #{dead_refs[0]}` "
                "(docs/delivery-flow.md 第 5 步)"
            )
        else:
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
            problems.append(f"`#{ref}` does not exist in {repo_slug()}")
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
