"""Archive leftover PR-assembly worktrees, then optionally remove them.

Each worktree is archived as text (branch, HEAD, `git status --porcelain`,
`git diff` against origin/main, plus copies of untracked files) before
`git worktree remove --force` — which is the only correct way to drop a
worktree, because the registration lives in the *owner* repo's
`.git/worktrees/<name>`, not in agent-platform.

Usage:
    python scripts/cleanup_worktrees.py                     # archive the known leftovers (dry run)
    python scripts/cleanup_worktrees.py --apply             # archive + remove them
    python scripts/cleanup_worktrees.py agent-platform-quota --apply   # any worktree dir by name
"""

import argparse
import shutil
import subprocess
from pathlib import Path

WORK = Path(r"D:\MyWorkspace")
ARCHIVE = WORK / "agent-platform" / ".tmp" / "wt-archive"

# (owner repo dir name, worktree dir name) — the leftovers found on 2026-12-10
KNOWN = [
    ("chip-deep", "agent-platform-wt-t7"),
    ("chip-deep", "agent-platform-wt-t8"),
    ("chip-deep", "agent-platform-wt-t9"),
    ("chip-deep", "agent-platform-wt-t9s"),
    ("chip-deep", "agent-platform-wt-t10"),
    ("TradingAgents-AShare", "agent-platform-wt-ta45"),
    ("agent-platform", "agent-platform-wt-bucket"),
    ("agent-platform", "agent-platform-wt-cost"),
]


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(cwd), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.stdout + (("\n[stderr] " + proc.stderr) if proc.returncode else "")


def owner_of(tree: Path) -> Path | None:
    """Resolve the repo that owns this worktree via its gitdir indirection."""
    dotgit = tree / ".git"
    if dotgit.is_file():
        for line in dotgit.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("gitdir:"):
                # .../<owner>/.git/worktrees/<name>
                parts = Path(line.split(":", 1)[1].strip()).parts
                if ".git" in parts:
                    idx = len(parts) - 1 - parts[::-1].index(".git")
                    return Path(*parts[:idx])
    elif dotgit.is_dir():
        return tree
    return None


def clean(tree: Path, owner: Path | None, apply: bool) -> int:
    name = tree.name
    if not tree.exists():
        print(f"skip {name}: already gone")
        return 0
    owner = owner or owner_of(tree)
    if owner is None:
        print(f"skip {name}: not a git worktree (no .git indirection)")
        return 1

    branch = git(tree, "rev-parse", "--abbrev-ref", "HEAD").strip()
    head = git(tree, "rev-parse", "HEAD").strip()
    status = git(tree, "status", "--porcelain")
    diff = git(tree, "diff", "origin/main")

    ARCHIVE.mkdir(parents=True, exist_ok=True)
    out = ARCHIVE / f"{name}.txt"
    out.write_text(
        f"owner={owner}\nbranch={branch}\nhead={head}\n\n"
        f"--- status ---\n{status}\n--- diff vs origin/main ---\n{diff}",
        encoding="utf-8")
    print(f"{name:<26} owner={owner.name:<22} branch={branch:<34} archive={out.name}")

    untracked = [line[3:] for line in status.splitlines() if line.startswith("?? ")]
    if untracked:
        target = ARCHIVE / f"{name}-untracked"
        for rel in untracked:
            src, dst = tree / rel, target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            elif src.is_file():
                shutil.copy2(src, dst)
        print(f"  copied {len(untracked)} untracked path(s) -> {target.name}")

    if apply:
        proc = subprocess.run(["git", "-C", str(owner), "worktree", "remove", "--force", str(tree)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(f"  remove rc={proc.returncode} {proc.stderr.strip()[:120]}")
        return proc.returncode
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="worktree dir names under D:\\MyWorkspace")
    parser.add_argument("--apply", action="store_true", help="actually remove (default: archive only)")
    args = parser.parse_args()

    targets = [(WORK / owner, WORK / name) for owner, name in KNOWN]
    for name in args.names:
        tree = WORK / name
        targets.append((owner_of(tree) if tree.exists() else None, tree))

    rc = 0
    for owner, tree in targets:
        rc |= clean(tree, owner, args.apply)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
