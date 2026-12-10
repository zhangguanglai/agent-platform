"""Negative tests for the platform gates.

A gate that always passes is worthless. This script copies the workspace to a
temp root, breaks it in one specific way per case, and asserts the gate actually
FAILS with the expected message.

Usage:
    python scripts/selftest.py            # run all cases
    python scripts/selftest.py -k skill   # filter by name substring
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COPY = ("profiles", "skills", "versions", "scripts")


def make_root(tmp: Path) -> Path:
    """Copy the workspace pieces the gates need into a throwaway root."""
    for name in COPY:
        shutil.copytree(ROOT / name, tmp / name)
    return tmp


def run_gate(root: Path, script: str, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / script), *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, proc.stdout + proc.stderr


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def dump(path: Path, doc: dict) -> None:
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")


# ---------------------------------------------------------------- mutations


def mutate_duplicate_worker(root: Path) -> None:
    src = root / "profiles" / "chipdeep" / "workers" / "chipdeep-verifier.yaml"
    dst = root / "profiles" / "chipdeep" / "workers" / "chipdeep-verifier-copy.yaml"
    doc = load(src)
    doc["metadata"]["name"] = "chipdeep-verifier"  # same name as the original
    dump(dst, doc)


def mutate_cross_profile_worker_name(root: Path) -> None:
    """Reuse another app's Worker name. Names are global on the platform."""
    src = root / "profiles" / "tradingagents" / "workers" / "tradingagents-verifier.yaml"
    doc = load(src)
    doc["metadata"]["name"] = "chipdeep-verifier"  # chipdeep already owns this name
    dump(root / "profiles" / "tradingagents" / "workers" / "chipdeep-verifier.yaml", doc)


def mutate_leader_missing(root: Path) -> None:
    """Point the team at a leader that does not exist as a Worker."""
    path = root / "profiles" / "chipdeep" / "team.yaml"
    doc = load(path)
    for member in doc["spec"]["workerMembers"]:
        if member.get("role") == "team_leader":
            member["name"] = "ghost-leader"
    dump(path, doc)


def mutate_unknown_skill(root: Path) -> None:
    path = root / "profiles" / "chipdeep" / "workers" / "chipdeep-python-dev.yaml"
    doc = load(path)
    doc["spec"]["skills"] = list(doc["spec"].get("skills") or []) + ["no-such-skill"]
    dump(path, doc)


def mutate_unpinned_image(root: Path) -> None:
    path = root / "versions" / "platform.lock.yaml"
    doc = load(path)
    doc["spec"]["control"]["images"]["controller"] = "repo/agentteams-embedded:v1.2.9"
    dump(path, doc)


def mutate_skill_frontmatter(root: Path) -> None:
    path = root / "skills" / "src" / "chipdeep-pr-review" / "SKILL.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("name: chipdeep-pr-review", "name: wrong-name", 1),
        encoding="utf-8",
    )


def mutate_empty_identity(root: Path) -> None:
    path = root / "profiles" / "chipdeep" / "workers" / "chipdeep-repo-analyst.yaml"
    doc = load(path)
    doc["spec"]["identity"] = "   "
    dump(path, doc)


def _two_repos(root: Path) -> dict:
    """Turn chip-deep into a two-repo profile (ADR-0003 shape)."""
    path = root / "profiles" / "chipdeep" / "profile.yaml"
    doc = load(path)
    spec = doc["spec"]
    spec["repos"] = [
        {"id": "backend", "role": "primary", "url": "https://github.com/x/backend.git",
         "localPath": str(root), "defaultBranch": "main", "branchPattern": "ai/<task-id>-<slug>"},
        {"id": "web", "role": "secondary", "url": "https://github.com/x/web.git",
         "localPath": str(root), "defaultBranch": "main", "branchPattern": "ai/<task-id>-<slug>"},
    ]
    spec.pop("repo", None)
    return doc


def mutate_duplicate_repo_id(root: Path) -> None:
    doc = _two_repos(root)
    doc["spec"]["repos"][1]["id"] = "backend"
    dump(root / "profiles" / "chipdeep" / "profile.yaml", doc)


def mutate_repo_branch_pattern(root: Path) -> None:
    doc = _two_repos(root)
    doc["spec"]["repos"][0]["branchPattern"] = "feature/<slug>"
    dump(root / "profiles" / "chipdeep" / "profile.yaml", doc)


def mutate_zero_quota(root: Path) -> None:
    """Team quota must be a positive token budget."""
    path = root / "profiles" / "chipdeep" / "profile.yaml"
    doc = load(path)
    doc["spec"]["tenancy"]["quota"]["tokens"] = 0
    dump(path, doc)


def mutate_missing_quota(root: Path) -> None:
    """Every tenant must declare a Team token quota."""
    path = root / "profiles" / "chipdeep" / "profile.yaml"
    doc = load(path)
    doc["spec"]["tenancy"].pop("quota", None)
    dump(path, doc)


def mutate_team_name(root: Path) -> None:
    """Team name must be <squad>-squad."""
    path = root / "profiles" / "chipdeep" / "profile.yaml"
    doc = load(path)
    doc["spec"]["team"] = "chipdeep"
    dump(path, doc)


def mutate_worker_role(root: Path) -> None:
    """Role must come from the allowlist in docs/naming.md."""
    base = root / "profiles" / "chipdeep"
    src = base / "workers" / "chipdeep-verifier.yaml"
    dst = base / "workers" / "chipdeep-qa.yaml"
    doc = load(src)
    doc["metadata"]["name"] = "chipdeep-qa"
    dump(dst, doc)
    src.unlink()
    prof_path = base / "profile.yaml"
    prof = load(prof_path)
    prof["spec"]["workers"] = ["chipdeep-qa" if w == "chipdeep-verifier" else w for w in prof["spec"]["workers"]]
    dump(prof_path, prof)
    team_path = base / "team.yaml"
    team = load(team_path)
    for member in team["spec"]["workerMembers"]:
        if member.get("name") == "chipdeep-verifier":
            member["name"] = "chipdeep-qa"
    dump(team_path, team)


CASES = [
    ("render.py", "duplicate worker name", mutate_duplicate_worker, "duplicate"),
    ("render.py", "worker name reused across profiles", mutate_cross_profile_worker_name, "already used by profile"),
    ("render.py", "team name outside the standard", mutate_team_name, "naming: spec.team"),
    ("render.py", "worker role outside the allowlist", mutate_worker_role, "not in the allowlist"),
    ("render.py", "team leader not in workers", mutate_leader_missing, "team_leader"),
    ("render.py", "unknown skill reference", mutate_unknown_skill, "unknown skill"),
    ("render.py", "image not pinned by digest", mutate_unpinned_image, "digest-pinned"),
    ("render.py", "empty identity", mutate_empty_identity, "identity"),
    ("render.py", "duplicate repo id", mutate_duplicate_repo_id, "duplicate repo id"),
    ("render.py", "repo branch pattern outside ai/", mutate_repo_branch_pattern, "branchPattern"),
    ("render.py", "team quota missing", mutate_missing_quota, "missing spec.tenancy.quota"),
    ("render.py", "team quota tokens not positive", mutate_zero_quota, "tenancy.quota.tokens"),
    ("build_skills.py", "skill frontmatter name mismatch", mutate_skill_frontmatter, "frontmatter name"),
]


def check_secret_pattern() -> list[str]:
    """The CI secret regex must catch real keys but not Task IDs.

    `task-64ec0d88...` contains the substring `sk-`. The first version of the CI
    regex (`sk-[A-Za-z0-9]{20,}`) therefore flagged every committed evidence file
    and broke the build. A boundary is part of the contract, so assert both sides.
    """
    import re

    workflow = (ROOT / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
    match = re.search(r"git grep -nIE '([^']+)'", workflow)
    if not match:
        return ["cannot find the secret-scan pattern in .github/workflows/validate.yml"]
    pattern = re.compile(match.group(1))

    errors: list[str] = []
    # 假密钥必须拼接构造：写成字面量会被 CI 的 secret scan 自己抓到（已发生过一次）。
    must_match = [
        "key=" + "sk-" + "a" * 32,
        "token " + "ghp_" + "b" * 32,
        "AKIA" + "IOSFODNN7EXAMPLE",
        "-----BEGIN RSA " + "PRIVATE KEY-----",
    ]
    must_not_match = [
        "task-64ec0d8857e2943f3aba30e02af624b1",
        "task-5da75cb0e8856c8565a635d5891bcee3",
        "assigned-to chipdeep-repo-analyst",
    ]
    for sample in must_match:
        if not pattern.search(sample):
            errors.append(f"secret scan misses a real secret: {sample[:12]}...")
    for sample in must_not_match:
        if pattern.search(sample):
            errors.append(f"secret scan false-positive on: {sample}")
    return errors


def check_team_quota(root: Path) -> list[str]:
    """The over-quota fixture must be reported and fail the command."""
    fixture = root / "scripts" / "fixtures" / "quota-usage-over.json"
    code, out = run_gate(root, "team_quota.py", "--usage-file", str(fixture))
    errors: list[str] = []
    if code != 1:
        errors.append(f"team_quota.py over fixture must exit 1, got {code}")
    if "OVER" not in out:
        errors.append("team_quota.py did not mark the over-quota team")
    if "chipdeep-squad" not in out:
        errors.append("team_quota.py output lost the team name")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-k", "--filter", default="", help="only run cases whose name contains this")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    cases = [c for c in CASES if args.filter in c[1]]
    if not cases:
        print(f"FAIL: no case matched {args.filter!r}")
        return 1

    failures = 0
    with tempfile.TemporaryDirectory(prefix="agentplatform-selftest-") as tmpdir:
        base = Path(tmpdir)
        # 1. baseline must pass, otherwise every later assertion is meaningless
        clean = make_root(base / "clean")
        code, out = run_gate(clean, "render.py", "--check")
        if code != 0:
            print("[FAIL] baseline render.py --check should pass")
            print(out[-800:])
            return 1
        code, out = run_gate(clean, "build_skills.py", "--check")
        if code not in (0, 1) or "PASS" not in out:
            print("[FAIL] baseline build_skills.py --check should pass (skills.lock.yaml copied)")
            print(out[-800:])
            return 1
        print("  [PASS] baseline: gates pass on the unmodified tree")

        # 2. non-mutating contract checks (CI regex behaviour)
        property_checks = 0
        if "secret" in args.filter or not args.filter:
            errors = check_secret_pattern()
            if errors:
                for error in errors:
                    print(f"[FAIL] {error}")
                failures += len(errors)
            else:
                print("  [PASS] secret scan: catches keys, ignores task IDs")
                property_checks = 1

        if "quota" in args.filter or not args.filter:
            errors = check_team_quota(clean)
            if errors:
                for error in errors:
                    print(f"[FAIL] {error}")
                failures += len(errors)
            else:
                print("  [PASS] team quota: over-limit fixture is reported")
                property_checks += 1

        # 3. each mutation must be caught by the right gate with the right reason
        for index, (script, name, mutate, expect) in enumerate(cases):
            root = make_root(base / f"case{index}")
            mutate(root)
            code, out = run_gate(root, script, "--check")
            if code == 0:
                print(f"  [FAIL] {name}: {script} accepted a broken tree")
                failures += 1
                continue
            if expect not in out:
                print(f"  [FAIL] {name}: {script} failed but for another reason (wanted {expect!r})")
                print("        " + " | ".join(ln.strip() for ln in out.splitlines() if "[FAIL]" in ln)[:300])
                failures += 1
                continue
            print(f"  [PASS] {name}: caught by {script}")

    print()
    if failures:
        print(f"RESULT FAIL: {failures} gate(s) did not catch a defect")
        return 1
    print(f"RESULT OK: {len(cases) + 1 + property_checks} gate behaviour checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
