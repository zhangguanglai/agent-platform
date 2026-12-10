"""Archive the leftover PR-assembly worktrees, then remove them.

Each worktree is archived as text (branch, HEAD, `git status --porcelain`,
`git diff` against origin/main) before `git worktree remove --force`.
Run with --apply to actually remove; without it, only archives and reports.
"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

WORK = Path(r"D:\MyWorkspace")
ARCHIVE = WORK / "agent-platform" / ".tmp" / "wt-archive"

# (owner repo path, worktree dir name)
TARGETS = [
    ("chip-deep", "agent-platform-wt-t7"),
    ("chip-deep", "agent-platform-wt-t8"),
    ("chip-deep", "agent-platform-wt-t9"),
    ("chip-deep", "agent-platform-wt-t9s"),
    ("chip-deep", "agent-platform-wt-t10"),
    ("TradingAgents-AShare", "agent-platform-wt-ta45"),
    ("agent-platform", "agent-platform-wt-bucket"),
    ("agent-platform", "agent-platform-wt-cost"),
]


def git(repo: Path, *args: str, cwd: Path | None = None) -> str:
    proc = subprocess.run(["git", "-C", str(cwd or repo), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.stdout + (("\n[stderr] " + proc.stderr) if proc.returncode else "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for owner, name in TARGETS:
        repo = WORK / owner
        tree = WORK / name
        if not tree.exists():
            print(f"skip {name}: already gone")
            continue
        branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD", cwd=tree).strip()
        head = git(repo, "rev-parse", "HEAD", cwd=tree).strip()
        status = git(repo, "status", "--porcelain", cwd=tree)
        diff = git(repo, "diff", "origin/main", cwd=tree)

        out = ARCHIVE / f"{name}.txt"
        out.write_text(
            f"owner={owner}\nbranch={branch}\nhead={head}\n\n"
            f"--- status ---\n{status}\n--- diff vs origin/main ---\n{diff}",
            encoding="utf-8")
        print(f"{name:<26} branch={branch:<34} archive={out.name} bytes={out.stat().st_size}")

        # copy untracked files so nothing is lost even if they never reached a PR
        untracked = [line[3:] for line in status.splitlines() if line.startswith("?? ")]
        if untracked:
            target = ARCHIVE / f"{name}-untracked"
            for rel in untracked:
                src = tree / rel
                dst = target / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                elif src.is_file():
                    shutil.copy2(src, dst)
            print(f"  copied {len(untracked)} untracked path(s) -> {target.name}")

        if args.apply:
            proc = subprocess.run(
                ["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            print(f"  remove rc={proc.returncode} {proc.stderr.strip()[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
