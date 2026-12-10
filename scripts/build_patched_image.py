"""从上游镜像 + patches/ 里的一片补丁构建 L2 镜像。

用法：
    python scripts/build_patched_image.py                 # 构建并打印 image id
    python scripts/build_patched_image.py --check         # 只做补丁与语法校验
    python scripts/build_patched_image.py --tag my:tag

为什么不把上游源码整份放进仓库：补丁一旦上游化就应删除（ADR-0002 的到期规则），
仓库里只保留「相对某个上游 digest 的差异」，构建时再把两者合成。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATCH_DIR = ROOT / "patches"
IMAGE_DIR = ROOT / "images" / "harness-deepseek-p1"
CONTEXT = ROOT / ".tmp" / "buildctx"
TARGET_PATH = "opt/agentteams/scripts/matrix_bridge.py"
SYSTEM_PROMPT_PATH = "opt/agentteams/dsh/node_modules/@deepseek-ai/dsh-system-prompt/lib/index.js"
SYSTEM_PROMPT_MARKER = "dsh-system-prompt"
DEFAULT_BASE = "higress-registry.cn-hangzhou.cr.aliyuncs.com/agentteams/agentteams-harness-deepseek:v1.2.9"
DEFAULT_TAG = "agentteams-harness-deepseek:v1.2.9-p1"


class Report:
    def __init__(self) -> None:
        self.errors = 0

    def ok(self, msg: str) -> None:
        print(f"  [ok] {msg}")

    def fail(self, msg: str) -> None:
        self.errors += 1
        print(f"  [FAIL] {msg}")


def force_rmtree(path: Path) -> None:
    """Windows 上 git 的对象文件是只读的，直接 rmtree 会 PermissionError。"""
    import os
    import stat

    def on_error(func, target, exc):
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=on_error)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    # 不要 text=True：Windows 默认按 GBK 解码容器输出会抛 UnicodeDecodeError
    return subprocess.run(cmd, capture_output=True, **kw)


def text_of(data: bytes) -> str:
    return (data or b"").decode("utf-8", "replace")


def extract_base(report: Report, base: str, out: Path) -> bool:
    res = run(["docker", "run", "--rm", "--entrypoint", "cat", base, "/" + TARGET_PATH])
    if res.returncode != 0 or not res.stdout:
        report.fail(f"read {TARGET_PATH} from {base}: {text_of(res.stderr).strip()[:200]}")
        return False
    content = text_of(res.stdout)
    # Guard against Windows text mode translating line endings a second time.
    out.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    report.ok(f"base file {len(content)} bytes from {base}")
    return True


SELECTED: list[str] = []


def patches() -> list[Path]:
    found = sorted(PATCH_DIR.glob("*.patch"))
    if SELECTED:
        found = [item for item in found if any(item.name == name or item.name.startswith(name) for name in SELECTED)]
    return found


def apply_patch(report: Report, orig: Path, patched: Path, selected: list[Path] | None = None) -> bool:
    work = CONTEXT / "src"
    force_rmtree(work)
    target = work / TARGET_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    # The upstream file uses CRLF; normalize so the patch context and the built file agree.
    target.write_text(orig.read_text(encoding="utf-8").replace("\r\n", "\n"), encoding="utf-8")
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                ["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "base"]):
        run(cmd, cwd=str(work))
    for patch in (selected if selected is not None else patches()):
        res = run(["git", "apply", "--unsafe-paths", "-p1", str(patch)], cwd=str(work))
        if res.returncode != 0:
            report.fail(f"git apply {patch.name}: {text_of(res.stderr).strip()[:300]}")
            return False
        report.ok(f"applied {patch.name}")
    patched.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
    report.ok(f"patched file: {len(patched.read_text(encoding='utf-8').splitlines())} lines")
    return True


def syntax(report: Report, patched: Path) -> bool:
    res = run([sys.executable, "-c", f"import ast;ast.parse(open(r'{patched}',encoding='utf-8').read())"])
    if res.returncode != 0:
        report.fail(f"syntax: {text_of(res.stderr).strip()[:300]}")
        return False
    report.ok("syntax ok")
    return True


def contains_fix(patched: Path) -> bool:
    text = patched.read_text(encoding="utf-8")
    return ('if mode == "verify":' in text and "matrix.verify_abandoned" in text
            and "STALE_EXECUTIONS" in text and "matrix.stale_execution_skipped" in text
            and 'and "terminal" not in message' in text
            and 'for source in ordered:' in text)


def split_targets(names: list[Path]) -> tuple[list[Path], list[Path]]:
    """补丁按文件名分流：带 dsh-system-prompt 的给渲染器，其余给 matrix_bridge。"""
    bridge: list[Path] = []
    prompt: list[Path] = []
    for patch in names:
        (prompt if SYSTEM_PROMPT_MARKER in patch.name else bridge).append(patch)
    return bridge, prompt


def extract_file(report: Report, base: str, rel: str, out: Path, label: str) -> bool:
    res = run(["docker", "run", "--rm", "--entrypoint", "cat", base, "/" + rel])
    if res.returncode != 0 or not res.stdout:
        report.fail(f"read {rel} from {base}: {text_of(res.stderr).strip()[:200]}")
        return False
    out.write_text(text_of(res.stdout).replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    report.ok(f"{label} {len(text_of(res.stdout))} bytes from {base}")
    return True


def apply_patches(report: Report, orig: Path, rel: str, patches: list[Path], out: Path) -> bool:
    work = CONTEXT / ("src-" + rel.replace("/", "_"))
    force_rmtree(work)
    target = work / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(orig.read_text(encoding="utf-8").replace("\r\n", "\n"), encoding="utf-8")
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                ["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "base"]):
        run(cmd, cwd=str(work))
    for patch in patches:
        res = run(["git", "apply", "--unsafe-paths", "-p1", str(patch)], cwd=str(work))
        if res.returncode != 0:
            report.fail(f"git apply {patch.name}: {text_of(res.stderr).strip()[:300]}")
            return False
        report.ok(f"applied {patch.name}")
    out.write_text(target.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    return True


def node_syntax(report: Report, base: str, file: Path) -> bool:
    res = run(["docker", "run", "--rm", "-v", f"{file.parent}:/ctx:ro", base, "node", "--check", f"/ctx/{file.name}"])
    if res.returncode != 0:
        report.fail(f"node --check: {text_of(res.stderr).strip()[:300]}")
        return False
    report.ok("node --check ok")
    return True


def contains_prompt_fix(file: Path) -> bool:
    text = file.read_text(encoding="utf-8")
    return "malformed prompt variable reference at" not in text and "按字面量保留" in text



def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--tag", default=DEFAULT_TAG)
    ap.add_argument("--patch", action="append", default=[],
                    help="只应用这些补丁（文件名或前缀，可重复）；默认全部")
    ap.add_argument("--check", action="store_true", help="只校验补丁与语法，不构建镜像")
    args = ap.parse_args(argv)
    SELECTED[:] = args.patch

    report = Report()
    CONTEXT.mkdir(parents=True, exist_ok=True)
    orig = CONTEXT / "matrix_bridge.orig.py"
    patched = CONTEXT / "matrix_bridge.py"

    bridge_patches, prompt_patches = split_targets(patches())
    print(f"base {args.base}  (bridge patches {len(bridge_patches)}, renderer patches {len(prompt_patches)})")
    if not extract_base(report, args.base, orig):
        return 1
    if not apply_patch(report, orig, patched, bridge_patches):
        return 1
    if not syntax(report, patched):
        return 1
    if not contains_fix(patched):
        report.fail("patched file does not contain the verify branch")
        return 1
    report.ok("verify branch present")

    prompt_orig = CONTEXT / "index.orig.js"
    prompt_patched = CONTEXT / "index.js"
    if prompt_patches:
        if not extract_file(report, args.base, SYSTEM_PROMPT_PATH, prompt_orig, "prompt renderer"):
            return 1
        if not apply_patches(report, prompt_orig, SYSTEM_PROMPT_PATH, prompt_patches, prompt_patched):
            return 1
        if not contains_prompt_fix(prompt_patched):
            report.fail("patched renderer does not contain the literal-braces branch")
            return 1
        report.ok("renderer literal-braces branch present")

    if args.check:
        print(f"RESULT: {'OK' if report.errors == 0 else 'FAILED'} (check only)")
        return 0 if report.errors == 0 else 1

    shutil.copyfile(IMAGE_DIR / "Dockerfile", CONTEXT / "Dockerfile")
    print(f"build {args.tag}")
    res = run(["docker", "build", "--build-arg", f"BASE={args.base}", "-t", args.tag, str(CONTEXT)],
              timeout=900)
    if res.returncode != 0:
        print(text_of(res.stdout)[-2000:])
        print(text_of(res.stderr)[-2000:])
        report.fail("docker build failed")
        return 1
    inspect = run(["docker", "image", "inspect", "--format",
                   "{{.Id}} {{index .Config.Labels \"org.opencontainers.image.version\"}}", args.tag])
    image_id = text_of(inspect.stdout).strip()
    digest = image_id.split()[0].replace("sha256:", "")
    report.ok(f"built {args.tag} -> {image_id}")
    print(f"IMAGE_ID={image_id.split()[0]}")
    print(f"IMAGE_DIGEST=sha256:{digest}")
    for patch in patches():
        print(f"PATCH_SHA256 {patch.name} sha256:{hashlib.sha256(patch.read_bytes()).hexdigest()}")
    print(f"RESULT: {'OK' if report.errors == 0 else 'FAILED'}")
    return 0 if report.errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
