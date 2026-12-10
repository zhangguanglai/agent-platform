"""Audit recent pull requests against docs/delivery-flow.md.

Checks every PR in the last `--limit` pull requests of one or more repos:

* head branch starts with `ai/` (bots and `dependabot/*`, `release/*` excepted);
* body links at least one issue (`Closes/Fixes/Refs #N`);
* each linked number is a real issue, not a pull request.

Exit code 1 when anything is off, so it can run as a scheduled check.
Reads the token from the `github_pat` environment variable.

Usage:

    python scripts/flow_audit.py
    python scripts/flow_audit.py --repo zhangguanglai/chip-deep --limit 40
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

API = "https://api.github.com"
BOT_AUTHORS = {"dependabot[bot]", "renovate[bot]", "github-actions[bot]"}
BRANCH_PREFIX = re.compile(r"^(ai/|dependabot/|release/)")
ISSUE_REF = re.compile(
    r"\b(?:closes|close|closed|fixes|fix|fixed|resolves|resolve|resolved|refs|ref)\s+#(\d+)\b",
    re.IGNORECASE,
)
DEFAULT_REPOS = ["zhangguanglai/agent-platform", "zhangguanglai/chip-deep",
                 "zhangguanglai/trading_agents"]


def api(path: str) -> Any:
    token = os.environ.get("github_pat") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("set github_pat (or GITHUB_TOKEN) before running flow_audit.py")

    # curl.exe is used first: on this host urllib hits intermittent TLS EOFs.
    curl = shutil.which("curl")
    if curl:
        proc = subprocess.run(
            [curl, "-s", "-f", "--retry", "3", "--retry-all-errors", "--retry-delay", "2",
             "-H", "Authorization: Bearer " + token,
             "-H", "Accept: application/vnd.github+json",
             "-H", "X-GitHub-Api-Version: 2022-11-28",
             API + path],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 22:  # curl -f: HTTP error
            raise urllib.error.HTTPError(API + path, 404, "not found", None, None)
        if proc.returncode != 0:
            raise SystemExit(f"curl failed ({proc.returncode}) on {path}: {proc.stderr[:200]}")
        return json.loads(proc.stdout)

    request = urllib.request.Request(
        API + path,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))



def audit_repo(slug: str, limit: int) -> list[dict[str, Any]]:
    pulls = api(f"/repos/{slug}/pulls?state=all&per_page={limit}&sort=created&direction=desc")
    rows: list[dict[str, Any]] = []
    for pull in pulls:
        author = ((pull.get("user") or {}).get("login") or "").lower()
        head = ((pull.get("head") or {}).get("ref") or "")
        body = pull.get("body") or ""
        refs = sorted({int(match) for match in ISSUE_REF.findall(body)})
        problems: list[str] = []

        if author not in BOT_AUTHORS and not BRANCH_PREFIX.match(head):
            problems.append(f"branch `{head}` is not ai/*")
        if not refs:
            problems.append("no issue reference in body")
        for ref in refs:
            if ref == pull.get("number"):
                problems.append(f"#{ref} is this PR")
                continue
            try:
                issue = api(f"/repos/{slug}/issues/{ref}")
            except urllib.error.HTTPError:
                problems.append(f"#{ref} does not exist")
                continue
            if "pull_request" in issue:
                problems.append(f"#{ref} is a pull request, not an issue")

        rows.append({
            "repo": slug,
            "number": pull.get("number"),
            "title": (pull.get("title") or "")[:50],
            "author": author,
            "branch": head,
            "refs": refs,
            "merged": bool(pull.get("merged_at")),
            "problems": problems,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", action="append", default=[])
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    repos = args.repo or DEFAULT_REPOS
    rows: list[dict[str, Any]] = []
    for slug in repos:
        try:
            rows.extend(audit_repo(slug, args.limit))
        except urllib.error.HTTPError as exc:
            print(f"warning: cannot read {slug}: {exc}", file=sys.stderr)

    print(f"{'repo':<28} {'pr':>5} {'merged':<6} {'refs':<10} problems")
    bad = 0
    for row in sorted(rows, key=lambda item: (item["repo"], item["number"])):
        flag = "OK" if not row["problems"] else "FAIL"
        if row["problems"]:
            bad += 1
        print(f"{row['repo']:<28} #{row['number']:<4} "
              f"{'yes' if row['merged'] else 'no':<6} "
              f"{','.join('#' + str(r) for r in row['refs']) or '-':<10} "
              f"{flag} {'; '.join(row['problems'])}")

    print(f"\nRESULT {'OK' if bad == 0 else 'FAIL'}: {len(rows)} PR(s), {bad} violating")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
