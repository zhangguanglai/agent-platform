"""Build AgentTeams skill packages from skills/src and keep skills/skills.lock.yaml honest.

Layout contract (AgentTeams skill package):
  - ZIP contains exactly one top-level directory, named after the skill;
  - SKILL.md sits at the root of that directory;
  - frontmatter `name` equals the directory name, kebab-case, <= 64 chars.

Usage
-----
    python scripts/build_skills.py            # rebuild skills/dist/*.zip and skills.lock.yaml
    python scripts/build_skills.py --check    # verify dist + lock match src (CI gate)
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "skills" / "src"
DIST = ROOT / "skills" / "dist"
LOCK = ROOT / "skills" / "skills.lock.yaml"

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_NAME = 64
MAX_BYTES = 64 * 1024 * 1024


def parse_frontmatter(text: str) -> dict:
    """Minimal `---` frontmatter reader; avoids a hard PyYAML dependency for this step."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[3:end]
    try:
        data = yaml.safe_load(block) or {}
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def normalized_bytes(path: Path) -> bytes:
    """File bytes with CRLF folded to LF, so hashes and packages are platform-independent.

    Why: `core.autocrlf=true` (the Windows default here) checks text files out with CRLF while
    the repository stores LF. Hashing raw working-tree bytes made the lock file match on the
    machine that generated it and fail on every Linux CI checkout. The fix is to normalize
    before hashing and before packaging, not to set a git config on each machine.
    """
    data = path.read_bytes()
    if b"\r\n" not in data:
        return data
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return data.replace(b"\r\n", b"\n")


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(normalized_bytes(path))
    return digest.hexdigest()


def discover() -> list[Path]:
    return sorted(p for p in SRC.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())


def validate_skill(skill_dir: Path) -> list[str]:
    errors: list[str] = []
    name = skill_dir.name
    if not NAME_RE.match(name):
        errors.append(f"{name}: directory name must be kebab-case")
    if len(name) > MAX_NAME:
        errors.append(f"{name}: name longer than {MAX_NAME} chars")
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    meta = parse_frontmatter(text)
    if not meta:
        errors.append(f"{name}: SKILL.md has no parseable frontmatter")
    else:
        if meta.get("name") != name:
            errors.append(f"{name}: frontmatter name {meta.get('name')!r} != directory name")
        if not str(meta.get("description") or "").strip():
            errors.append(f"{name}: frontmatter description is empty")
    for extra in skill_dir.rglob("*"):
        if extra.is_symlink():
            errors.append(f"{name}: symlink not allowed ({extra.relative_to(skill_dir)})")
    return errors


def zip_skill(skill_dir: Path) -> Path:
    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / f"{skill_dir.name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(skill_dir.rglob("*")):
            if path.is_file():
                entry = f"{skill_dir.name}/{path.relative_to(skill_dir).as_posix()}"
                # writestr with a fixed ZipInfo (1980-01-01) keeps the package byte-identical
                # across machines and checkouts; zf.write() would embed each file's mtime.
                zf.writestr(zipfile.ZipInfo(entry, date_time=(1980, 1, 1, 0, 0, 0)),
                            normalized_bytes(path), zipfile.ZIP_DEFLATED)
    if target.stat().st_size > MAX_BYTES:
        raise SystemExit(f"{target.name}: package exceeds {MAX_BYTES} bytes")
    return target


def verify_zip(skill_dir: Path, zip_path: Path) -> list[str]:
    errors: list[str] = []
    if not zip_path.is_file():
        return [f"{skill_dir.name}: missing dist/{zip_path.name}"]
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        tops = {n.split("/", 1)[0] for n in names if n}
        if tops != {skill_dir.name}:
            errors.append(f"{skill_dir.name}: zip top-level dirs must be exactly ['{skill_dir.name}'], got {sorted(tops)}")
        if f"{skill_dir.name}/SKILL.md" not in names:
            errors.append(f"{skill_dir.name}: zip missing {skill_dir.name}/SKILL.md")
        for n in names:
            if ".." in Path(n).parts:
                errors.append(f"{skill_dir.name}: zip-slip entry {n}")
    return errors


def compute_lock(skills: list[Path]) -> dict:
    return {
        "apiVersion": "agentplatform.io/v1",
        "kind": "SkillsLock",
        "metadata": {
            "name": "skills",
            "note": "由 scripts/build_skills.py 生成，勿手改；用于核对 dist 与 src 是否一致",
        },
        "spec": {
            "skills": {
                s.name: {
                    "sha256": sha256_path(s / "SKILL.md"),
                    "files": sorted(p.relative_to(s).as_posix() for p in s.rglob("*") if p.is_file()),
                }
                for s in skills
            }
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="verify only; do not write")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    skills = discover()
    if not skills:
        print("FAIL: no skills found under skills/src/")
        return 1

    errors: list[str] = []
    for skill_dir in skills:
        errors.extend(validate_skill(skill_dir))

    if args.check:
        current = yaml.safe_load(LOCK.read_text(encoding="utf-8")) if LOCK.is_file() else None
        expected = compute_lock(skills)
        if current is None:
            errors.append("skills/skills.lock.yaml: missing")
        elif (current.get("spec") or {}).get("skills") != expected["spec"]["skills"]:
            if not current.get("spec"):
                errors.append("skills/skills.lock.yaml: malformed")
            else:
                cur = (current.get("spec") or {}).get("skills") or {}
                exp = expected["spec"]["skills"]
                for name in sorted(set(cur) | set(exp)):
                    if name not in cur:
                        errors.append(f"{name}: in src but missing from skills.lock.yaml")
                    elif name not in exp:
                        errors.append(f"{name}: in skills.lock.yaml but not in src")
                    elif cur[name] != exp[name]:
                        errors.append(f"{name}: skills.lock.yaml hash/files stale (re-run build_skills.py)")
        for skill_dir in skills:
            errors.extend(verify_zip(skill_dir, DIST / f"{skill_dir.name}.zip"))
    else:
        for skill_dir in skills:
            target = zip_skill(skill_dir)
            print(f"  built dist/{target.name} ({target.stat().st_size} bytes)")
        LOCK.write_text(
            yaml.safe_dump(compute_lock(skills), allow_unicode=True, sort_keys=False, width=200),
            encoding="utf-8",
        )
        print(f"  wrote skills/skills.lock.yaml ({len(skills)} skills)")

    for err in errors:
        print(f"  [FAIL] {err}")
    if errors:
        print(f"FAIL: {len(errors)} error(s)")
        return 1
    print(f"PASS: {len(skills)} skills, dist + skills.lock.yaml in sync")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
