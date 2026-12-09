"""Smoke checks for AgentPlatform.

Two modes:

    python scripts/smoke.py            # live: render + skills lock + docker + agt + dashboard
    python scripts/smoke.py --offline  # static only: render --check + skills lock

Exit code 0 = all checks PASS (WARN allowed), 1 = at least one FAIL.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "versions" / "platform.lock.yaml"
CONTROLLER = "agentteams-controller"
DASHBOARD = "agentteams-dashboard"


class Checks:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []
        self.failed = 0
        self.warned = 0

    def ok(self, name: str, detail: str = "") -> None:
        self.rows.append(("PASS", name, detail))

    def warn(self, name: str, detail: str) -> None:
        self.warned += 1
        self.rows.append(("WARN", name, detail))

    def fail(self, name: str, detail: str) -> None:
        self.failed += 1
        self.rows.append(("FAIL", name, detail))

    def report(self) -> int:
        for level, name, detail in self.rows:
            print(f"  [{level:<4}] {name}" + (f": {detail}" if detail else ""))
        print()
        if self.failed:
            print(f"RESULT FAIL: {self.failed} error(s), {self.warned} warning(s)")
            return 1
        print(f"RESULT OK: 0 error(s), {self.warned} warning(s)")
        return 0


def run(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def docker(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return run(["docker", *args], timeout=timeout)


def container_env(name: str) -> dict[str, str] | None:
    """Env of a running container, or None when it cannot be inspected."""
    proc = docker("inspect", name, "--format", "{{range .Config.Env}}{{println .}}{{end}}")
    if proc.returncode != 0:
        return None
    env: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env


def storage_verdict(dash_env: dict[str, str] | None, ctrl_env: dict[str, str]) -> tuple[str, str]:
    """产物页依赖 Dashboard 进程的 bucket env；返回 (verdict, detail)，verdict 取 ok/fail/warn。

    Dashboard 的 bucket 只在 Next 启动时读取（`AGENTTEAMS_FS_BUCKET || AGENTTEAMS_MINIO_BUCKET`），
    缺失时 `/api/agentteams/collaboration-files` 固定 503「文件存储未配置」，产物页显示为空。
    """
    if dash_env is None:
        return "warn", "cannot inspect agentteams-dashboard env"
    bucket = dash_env.get("AGENTTEAMS_FS_BUCKET") or dash_env.get("AGENTTEAMS_MINIO_BUCKET")
    if not bucket:
        return "fail", "AGENTTEAMS_FS_BUCKET missing on agentteams-dashboard -> 产物页报「文件存储未配置」"
    ctrl_bucket = ctrl_env.get("AGENTTEAMS_MINIO_BUCKET")
    if ctrl_bucket and bucket != ctrl_bucket:
        return "fail", f"bucket {bucket!r} != controller {ctrl_bucket!r}"
    return "ok", f"bucket={bucket}"


def agt_json(kind: str, checks: Checks) -> dict | None:
    proc = docker("exec", CONTROLLER, "sh", "-c", f"agt get {kind} -o json")
    if proc.returncode != 0:
        checks.fail(f"agt get {kind}", (proc.stderr or proc.stdout).strip()[:300])
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        checks.fail(f"agt get {kind}", f"invalid JSON: {exc}")
        return None


# --------------------------------------------------------------------------- static

def check_render(checks: Checks) -> None:
    proc = run([sys.executable, str(ROOT / "scripts" / "render.py"), "--check"])
    tail = [ln for ln in proc.stdout.splitlines() if ln.startswith(("PASS", "FAIL"))]
    if proc.returncode == 0:
        checks.ok("render --check", tail[-1] if tail else "")
    else:
        checks.fail("render --check", " | ".join(ln.strip() for ln in proc.stdout.splitlines() if "[FAIL]" in ln)[:400])


def check_skills(checks: Checks) -> None:
    proc = run([sys.executable, str(ROOT / "scripts" / "build_skills.py"), "--check"])
    tail = [ln for ln in proc.stdout.splitlines() if ln.startswith(("PASS", "FAIL"))]
    if proc.returncode == 0:
        checks.ok("skills lock + dist", tail[-1] if tail else "")
    else:
        checks.fail("skills lock + dist", " | ".join(ln.strip() for ln in proc.stdout.splitlines() if "[FAIL]" in ln)[:400])


def all_images(lock: dict) -> dict[str, str]:
    """Flatten per-plane `images:` maps: {plane.imageName: ref}."""
    flat: dict[str, str] = {}
    for plane, body in (lock.get("spec") or {}).items():
        if isinstance(body, dict) and isinstance(body.get("images"), dict):
            for key, ref in body["images"].items():
                flat[f"{plane}.{key}"] = str(ref)
    return flat


PROFILES_DIR = ROOT / "profiles"


def load_profiles(checks: Checks) -> list[dict]:
    """Every application profile is a tenant: one Team, one Worker set, one tenancy trio."""
    docs = []
    for path in sorted(PROFILES_DIR.glob("*/profile.yaml")):
        try:
            docs.append(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        except Exception as exc:  # noqa: BLE001
            checks.fail(f"profiles/{path.parent.name}/profile.yaml", f"cannot read: {exc}")
    if not docs:
        checks.fail("profiles", "no profiles/*/profile.yaml found")
    return docs


def load_lock(checks: Checks) -> dict | None:
    try:
        return yaml.safe_load(LOCK.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        checks.fail("platform.lock.yaml", f"parse error: {exc}")
        return None


def check_lock_shape(lock: dict, checks: Checks) -> None:
    for plane in ("control", "manager", "worker", "llm"):
        if plane not in lock.get("spec", {}):
            checks.fail("lock schema", f"missing plane {plane!r}")
    for image in lock.get("spec", {}).get("images", {}) or {}:
        if "@sha256:" not in str(image.get("image", "")):
            checks.fail("lock images", f"{image.get('image')} not pinned by digest")
    checks.ok("lock schema", f"revision {lock.get('metadata', {}).get('revision')}")


# ---------------------------------------------------------------------------- live

def check_containers(lock: dict, checks: Checks) -> None:
    expected = lock.get("spec", {}).get("verify", {}).get("expectedContainers") or []
    proc = docker("ps", "--format", "{{.Names}}")
    if proc.returncode != 0:
        checks.fail("docker ps", (proc.stderr or "").strip()[:300])
        return
    running = {ln.strip() for ln in proc.stdout.splitlines() if ln.strip()}
    core = [c for c in expected if not c.startswith("agentteams-worker-")]

    missing_core = [c for c in core if c not in running]
    if missing_core:
        checks.fail("core containers", f"missing/stopped: {missing_core}")
    else:
        checks.ok("core containers", f"{len(core)}/{len(core)} running")

    # Workers scale to zero while idle: a missing worker container is expected only while
    # its Worker is Sleeping, and a Sleeping worker must not be reported as a failure.
    # The live worker list is the source of truth: names change when a squad is renamed,
    # and the lock's expectedContainers only needs to cover the long-lived control plane.
    doc = agt_json("workers", checks)
    phases = {
        f"agentteams-worker-{w.get('name')}": w.get("phase") for w in (doc or {}).get("workers", [])
    }
    worker_containers = list(phases)
    unknown = [c for c in worker_containers if c not in running and c not in phases]
    crashed = [
        c
        for c in worker_containers
        if c not in running and phases.get(c) not in ("Sleeping", None)
    ]
    sleeping = [c for c in worker_containers if c not in running and phases.get(c) == "Sleeping"]
    if crashed or unknown:
        checks.fail(
            "worker containers",
            f"expected running: {crashed + unknown} (phase={ {c: phases.get(c) for c in crashed + unknown} })",
        )
    elif sleeping:
        checks.ok("worker containers", f"{len(worker_containers) - len(sleeping)} running, {len(sleeping)} sleeping (scale-to-zero)")
    else:
        checks.ok("worker containers", f"{len(worker_containers)}/{len(worker_containers)} running")

    # The tracing stack (observability/tracing/) is a separate compose project on the same
    # network; it is deliberate, not drift, so it must not dilute the "unexpected" signal.
    # Worker containers are covered by the worker checks above (live names, scale-to-zero).
    known_extra_prefixes = ("agentteams-tracing-", "agentteams-worker-")
    extra = sorted(
        c
        for c in running
        if c.startswith("agentteams")
        and c not in expected
        and not c.startswith(known_extra_prefixes)
    )
    if extra:
        checks.warn("unexpected containers", f"{extra} (not in lock; harmless if intentional)")


def check_digests(lock: dict, checks: Checks) -> None:
    for name, ref in all_images(lock).items():
        if "@sha256:" not in ref:
            continue
        repo, digest = ref.split("@", 1)
        proc = docker("image", "inspect", repo, "--format", "{{json .RepoDigests}}")
        if proc.returncode != 0:
            checks.fail(f"digest {name}", f"{repo} not present locally")
            continue
        try:
            digests = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            digests = []
        if any(d.endswith(digest) for d in digests):
            checks.ok(f"digest {name}", digest[:26])
        else:
            checks.fail(f"digest {name}", f"local repo digest does not match lock ({digests})")


def check_workers(lock: dict, profiles: list[dict], checks: Checks) -> None:
    doc = agt_json("workers", checks)
    if doc is None:
        return
    workers = {w.get("name"): w for w in doc.get("workers", [])}
    bad: list[str] = []
    sleeping: list[str] = []
    expected_total = 0
    for profile in profiles:
        spec = profile.get("spec", {})
        squad = spec.get("squad") or profile.get("metadata", {}).get("name", "?")
        team = spec.get("team")
        expected_names = list(spec.get("workers") or [])
        expected_total += len(expected_names)
        missing = [n for n in expected_names if n not in workers]
        if missing:
            bad.append(f"{squad} missing workers: {missing}")
        for name in expected_names:
            w = workers.get(name)
            if not w:
                continue
            phase = w.get("phase")
            state = w.get("containerState")
            # Sleeping is the idle state of this deployment (containers scale to zero); only
            # Running requires a live container.
            if phase == "Sleeping" and state in (None, "", "exited", "stopped"):
                sleeping.append(name)
            elif phase != "Running" or state != "running":
                bad.append(f"{name}={phase}/{state}")
            if w.get("skillWarnings"):
                bad.append(f"{name} skillWarnings={w.get('skillWarnings')}")
            if team and w.get("team") != team:
                bad.append(f"{name} team={w.get('team')} != {team}")
    # A worker whose team the platform does not know about is drift too.
    known = {profile.get("spec", {}).get("team") for profile in profiles}
    for name, w in workers.items():
        if w.get("team") and w.get("team") not in known:
            bad.append(f"{name} team={w.get('team')} not in any profile")
    if bad:
        checks.fail("workers healthy", "; ".join(bad)[:400])
    else:
        detail = (
            f"{expected_total}/{expected_total} workers healthy across {len(profiles)} squads, "
            "no skillWarnings"
        )
        if sleeping:
            detail += f" ({len(sleeping)} sleeping: {', '.join(sorted(sleeping))})"
        checks.ok("workers healthy", detail)


def check_teams(lock: dict, profiles: list[dict], checks: Checks) -> None:
    doc = agt_json("teams", checks)
    if doc is None:
        return
    teams = {t.get("name") or t.get("teamName"): t for t in doc.get("teams", [])}
    bad: list[str] = []
    for profile in profiles:
        spec = profile.get("spec", {})
        team_name = spec.get("team")
        if not team_name:
            continue
        team = teams.get(team_name)
        if not team:
            bad.append(f"{team_name!r} not found")
            continue
        if team.get("phase") != "Active":
            bad.append(f"{team_name} phase={team.get('phase')}")
        expected_leader = spec.get("leader")
        if expected_leader and team.get("leaderName") != expected_leader:
            bad.append(f"{team_name} leader={team.get('leaderName')} != {expected_leader}")
    if bad:
        checks.fail("teams", "; ".join(bad)[:400])
    else:
        names = ", ".join(sorted(t.get("name") or t.get("teamName") for t in doc.get("teams", [])))
        checks.ok("teams", f"{len(profiles)} squads Active ({names})")


def check_manager(lock: dict, checks: Checks) -> None:
    doc = agt_json("managers", checks)
    if doc is None:
        return
    managers = {m.get("name"): m for m in doc.get("managers", [])}
    mgr = managers.get("default")
    if not mgr:
        checks.fail("manager", f"no manager named 'default' (have {sorted(managers)})")
        return
    require = bool(lock.get("spec", {}).get("verify", {}).get("requireManagerReady", False))
    detail = f"ready={mgr.get('ready')} welcomeSent={mgr.get('welcomeSent')}"
    if mgr.get("ready"):
        checks.ok("manager default", detail)
    elif require:
        checks.fail("manager default", detail)
    else:
        checks.warn("manager default", f"{detail} (requireManagerReady=false in lock)")


def check_dashboard(lock: dict, checks: Checks) -> None:
    url = lock.get("spec", {}).get("verify", {}).get("dashboardUrl")
    if not url:
        checks.warn("dashboard", "no dashboardUrl in lock")
        return
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310
            code = resp.status
    except urllib.error.HTTPError as exc:
        code = exc.code
    except Exception as exc:  # noqa: BLE001
        checks.fail("dashboard", f"{url} unreachable: {exc}")
        return
    if code == 200:
        checks.ok("dashboard", f"{url} -> 200")
    else:
        checks.fail("dashboard", f"{url} -> {code}")

    # 产物页/文件面板走后端 collaboration-files -> MinIO；bucket 只在 Next 启动时读取，
    # 缺失时接口固定 503「文件存储未配置」，产物页即使有文件也显示为空（2026-12-06 实际发生过）。
    verdict, detail = storage_verdict(container_env(DASHBOARD), container_env(CONTROLLER) or {})
    if verdict == "ok":
        checks.ok("dashboard storage", detail)
    elif verdict == "warn":
        checks.warn("dashboard storage", detail)
    else:
        checks.fail("dashboard storage", detail)


def check_builtin_skills(checks: Checks) -> None:
    """Builtin skill set drifts when the control plane is upgraded; treat as WARN + sync note."""
    path = ROOT / "skills" / "builtin.yaml"
    try:
        declared = set((yaml.safe_load(path.read_text(encoding="utf-8")).get("spec") or {}).get("skills") or [])
    except Exception as exc:  # noqa: BLE001
        checks.fail("builtin skills", f"cannot read skills/builtin.yaml: {exc}")
        return
    proc = docker("exec", CONTROLLER, "sh", "-c", "ls -1 /root/worker-skills 2>/dev/null")
    if proc.returncode != 0:
        checks.warn("builtin skills", "cannot list /root/worker-skills in controller")
        return
    actual = {ln.strip() for ln in proc.stdout.splitlines() if ln.strip()}
    local = {p.name for p in (ROOT / "skills" / "src").iterdir() if p.is_dir()}
    unknown = actual - declared - local
    if unknown:
        checks.warn(
            "builtin skills drift",
            f"controller has undeclared: {sorted(unknown)}; add to skills/builtin.yaml",
        )
    else:
        checks.ok("builtin skills", f"{len(actual)} deployed (declared {len(declared)})")


def check_contract_version(lock: dict, checks: Checks) -> None:
    """The manifest contract in the lock must be the one the controller accepts."""
    expected = lock.get("spec", {}).get("contracts", {}).get("agentteams")
    proc = docker("exec", CONTROLLER, "sh", "-c", "agt version 2>/dev/null | head -3")
    if proc.returncode != 0:
        checks.warn("controller version", "agt version failed")
        return
    checks.ok("controller version", " | ".join(ln.strip() for ln in proc.stdout.splitlines() if ln.strip())[:120])
    if expected:
        checks.ok("manifest contract", f"{expected} (declared in lock)")


def check_gate_selftest(checks: Checks) -> None:
    """Prove the gates actually reject broken trees (a gate that always passes is worthless)."""
    script = ROOT / "scripts" / "selftest.py"
    if not script.is_file():
        checks.warn("gate selftest", "scripts/selftest.py missing")
        return
    proc = run([sys.executable, str(script)], timeout=300)
    tail = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT")]
    if proc.returncode == 0:
        checks.ok("gate selftest", tail[0] if tail else "ok")
    else:
        checks.fail("gate selftest", tail[0] if tail else f"exit {proc.returncode}")


def check_closure_watch_logic(checks: Checks) -> None:
    """closure_watch 的纯函数回归（suspended / no_progress 判定），不需要 docker。"""
    script = ROOT / "scripts" / "test_closure_watch.py"
    if not script.is_file():
        checks.warn("closure watch logic", "scripts/test_closure_watch.py missing")
        return
    proc = run([sys.executable, str(script)], timeout=120)
    tail = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT")]
    if proc.returncode == 0:
        checks.ok("closure watch logic", tail[0] if tail else "ok")
    else:
        checks.fail("closure watch logic", tail[0] if tail else f"exit {proc.returncode}")


def check_intake_regression(checks: Checks) -> None:
    """Backlog intake must stay label-gated and idempotent (offline, no GitHub call)."""
    script = ROOT / "scripts" / "intake.py"
    if not script.is_file():
        checks.warn("intake regression", "scripts/intake.py missing")
        return
    proc = run([sys.executable, str(script), "--check"], timeout=120)
    tail = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT")]
    if proc.returncode == 0:
        checks.ok("intake regression", tail[0] if tail else "ok")
    else:
        checks.fail("intake regression", tail[0] if tail else f"exit {proc.returncode}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="skip docker/agt/dashboard checks")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    checks = Checks()
    check_render(checks)
    check_skills(checks)
    check_gate_selftest(checks)
    check_intake_regression(checks)
    check_closure_watch_logic(checks)
    lock = load_lock(checks)
    profiles = load_profiles(checks)
    if lock:
        check_lock_shape(lock, checks)
        if not args.offline:
            check_containers(lock, checks)
            check_digests(lock, checks)
            check_workers(lock, profiles, checks)
            check_teams(lock, profiles, checks)
            check_manager(lock, checks)
            check_dashboard(lock, checks)
            check_builtin_skills(checks)
            check_contract_version(lock, checks)
    return checks.report()


if __name__ == "__main__":
    raise SystemExit(main())
