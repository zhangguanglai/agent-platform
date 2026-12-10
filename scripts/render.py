"""Render application profiles into applyable AgentTeams manifests.

Usage
-----
    python scripts/render.py --check                 # validate only (CI gate)
    python scripts/render.py --app chip-deep         # write build/chipdeep/agentteams.yaml
    python scripts/render.py --list                  # list profiles

Design notes
------------
``agt apply`` has no ``--dry-run`` and no ``--prune``, and it is order sensitive:
Worker must exist before the Team that references it, and the Human references the
Team.  The rendered artifact therefore always emits documents in the fixed order
Worker* -> Team -> Human, with every Worker ordered as declared in profile.yaml.

The version lock (``versions/platform.lock.yaml``) is authoritative for which model
and runtime a Worker may use, and for the upstream API contract.  Profiles may not
silently drift from it: a mismatch is an error, never a warning.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class LiteralStr(str):
    """A string that always renders as a YAML ``|`` block.

    PyYAML falls back to a quoted one-line scalar as soon as a multi-line string has a
    continuation line that starts with whitespace (we hit this when injecting
    ``spec.runConstraints`` into ``identity``).  Quoted is valid YAML but unreadable in
    review, so the injected text keeps block style explicitly.
    """


yaml.SafeDumper.add_representer(
    LiteralStr,
    lambda dumper, data: dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|"),
)

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "versions" / "platform.lock.yaml"
PROFILES_DIR = ROOT / "profiles"
SKILLS_SRC = ROOT / "skills" / "src"
BUILTIN_SKILLS_PATH = ROOT / "skills" / "builtin.yaml"
BUILD_DIR = ROOT / "build"

REQUIRED_PROFILE_KEYS = (
    "appId",
    "team",
    "runtime",
    "model",
    "tenancy",
    "leader",
    "workers",
)
TENANCY_KEYS = ("matrixSpace", "gatewayConsumer", "minioPrefix")

# 命名规范（docs/naming.md v1，ADR-0004）：squad id 无连字符，worker = <squad>-<role>。
# squad 名是全局命名空间的最左段，连字符只出现在 role 里，第一个 '-' 即归属边界。
SQUAD_RE = re.compile(r"^[a-z][a-z0-9]{2,23}$")
WORKER_ROLES = (
    "lead",
    "backend-dev",
    "frontend-dev",
    "python-dev",
    "research-dev",
    "repo-analyst",
    "verifier",
    "code-reviewer",
)

# 多仓模型（ADR-0003）：一个应用可以有 N 个仓，但任务仍一次只改一个仓。
REPO_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
REPO_ROLES = ("primary", "secondary", "infra")
REPO_KEYS = {
    "id",
    "role",
    "url",
    "localPath",
    "defaultBranch",
    "branchPattern",
    "syncExcludes",
    "guardrails",
    "testCommand",
    "path",
}

# 只拦明显的凭证泄漏；真正的密钥检测交给 gitleaks/CI
SECRET_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{24,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def error(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"{where}: {msg}")

    def note(self, msg: str) -> None:
        self.notes.append(msg)

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class Bundle:
    app: str
    profile_path: Path
    profile: dict
    worker_docs: list[tuple[Path, dict]]
    team_doc: tuple[Path, dict]
    human_doc: tuple[Path, dict] | None
    repos: list[dict] = field(default_factory=list)
    rendered: str = ""

    @property
    def worker_names(self) -> list[str]:
        return [doc["metadata"]["name"] for _, doc in self.worker_docs]


def normalize_repos(spec: dict, where: str, report: Report) -> list[dict]:
    """Accept ``spec.repos[]`` or the legacy single ``spec.repo`` and normalise both.

    The legacy shape is the common case today (chip-deep); treating it as
    ``repos[0]`` means downstream scripts only ever see one shape.
    """
    raw = spec.get("repos")
    single = spec.get("repo")
    legacy = raw is None
    if legacy:
        if not single:
            report.error(f"{where}/profile.yaml", "missing spec.repo or spec.repos")
            return []
        raw = [single]
    if not isinstance(raw, list) or not raw:
        report.error(f"{where}/profile.yaml", "spec.repos must be a non-empty list")
        return []

    repos: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        label = f"{where}/profile.yaml: spec.repos[{index}]"
        if not isinstance(item, dict):
            report.error(label, "must be a mapping")
            continue
        unknown = sorted(set(item) - REPO_KEYS)
        if unknown:
            report.error(label, f"unknown keys: {unknown}")

        repo_id = str(item.get("id") or "").strip()
        if legacy and not repo_id:
            # spec.repo has no id; the alias always means "the primary repo".
            repo_id = "primary"
        if not REPO_ID_RE.match(repo_id):
            report.error(label, f"id {repo_id!r} must match ^[a-z][a-z0-9-]{{1,30}}$")
        elif repo_id in seen:
            report.error(label, f"duplicate repo id {repo_id!r}")
        seen.add(repo_id)

        role = str(item.get("role") or "primary").strip()
        if role not in REPO_ROLES:
            report.error(label, f"role {role!r} must be one of {'|'.join(REPO_ROLES)}")

        for key in ("url", "localPath", "defaultBranch", "branchPattern"):
            if not str(item.get(key) or "").strip():
                report.error(label, f"missing {key}")
        pattern = str(item.get("branchPattern") or "")
        if pattern and "ai/" not in pattern:
            report.error(label, "branchPattern must constrain writes to ai/**")

        excludes = item.get("syncExcludes")
        if excludes is not None and not isinstance(excludes, list):
            report.error(label, "syncExcludes must be a list")
        guardrails = item.get("guardrails")
        if guardrails is not None and not isinstance(guardrails, dict):
            report.error(label, "guardrails must be a mapping")
        if "testCommand" in item and not str(item.get("testCommand") or "").strip():
            report.error(label, "testCommand is empty")

        local_path = str(item.get("localPath") or "").strip()
        path_name = str(item.get("path") or "").strip() or Path(local_path).name
        if not path_name:
            report.error(label, "cannot derive container path (set localPath or path)")
        if local_path and not Path(local_path).exists():
            # CI has no D:\ checkout; a missing host path is a warning, not a gate failure.
            report.warn(label, f"localPath does not exist on this host: {local_path}")

        repos.append({
            "id": repo_id,
            "role": role,
            "url": str(item.get("url") or "").strip(),
            "localPath": local_path,
            "defaultBranch": str(item.get("defaultBranch") or "").strip(),
            "branchPattern": pattern,
            "path": path_name,
            "syncExcludes": list(excludes or []),
            "guardrails": dict(guardrails or {}),
            "testCommand": str(item.get("testCommand") or "").strip(),
        })

    primaries = [repo for repo in repos if repo["role"] == "primary"]
    if len(repos) > 1 and len(primaries) != 1:
        report.error(f"{where}/profile.yaml", "spec.repos must contain exactly one role: primary")
    return repos


def repos_identity_block(repos: list[dict]) -> str:
    """Render the repo list into Worker instructions (only for explicit multi-repo profiles)."""
    lines = ["【代码仓】（配置面注入，勿删）"]
    for repo in repos:
        lines.append(
            f"- {repo['id']}（{repo['role']}）: 容器内 ./{repo['path']}；"
            f"分支 {repo['branchPattern']}；远端 {repo['url']}"
        )
    lines.append(
        "规则：一个任务只改一个仓（任务 spec 写 `repo: <id>`，缺省取 primary）；"
        "跨仓改动拆成多个任务用 dependsOn 串联，不做跨仓原子提交。"
    )
    return "\n".join(lines)


def load_yaml_doc(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    docs = [d for d in yaml.safe_load_all(text) if d is not None]
    if len(docs) != 1:
        raise ValueError(f"{path.name}: expected exactly 1 YAML document, found {len(docs)}")
    if not isinstance(docs[0], dict):
        raise ValueError(f"{path.name}: top level must be a mapping")
    return docs[0]


def load_lock(report: Report) -> dict:
    if not LOCK_PATH.is_file():
        report.error("versions/platform.lock.yaml", "missing")
        return {}
    try:
        lock = load_yaml_doc(LOCK_PATH)
    except Exception as exc:  # noqa: BLE001 - surface the parse failure verbatim
        report.error("versions/platform.lock.yaml", f"parse error: {exc}")
        return {}

    for path in (
        ("spec", "contracts", "agentteams"),
        ("spec", "worker", "runtime"),
        ("spec", "llm", "modelId"),
    ):
        cur = lock
        for key in path:
            if not isinstance(cur, dict) or key not in cur:
                report.error("versions/platform.lock.yaml", f"missing key {'.'.join(path)}")
                break
            cur = cur[key]

    images = []
    for plane in ("control", "manager", "worker"):
        images.extend(((lock.get("spec") or {}).get(plane) or {}).get("images", {}).items())
    for name, ref in images:
        if "@sha256:" not in str(ref):
            report.error("versions/platform.lock.yaml", f"image {name} is not digest-pinned: {ref}")
    report.note(f"lock revision {(lock.get('metadata') or {}).get('revision')} · {len(images)} images pinned")
    return lock


def load_builtin_skills(report: Report) -> set[str]:
    """Skills shipped by the control-plane image, registered in skills/builtin.yaml."""
    if not BUILTIN_SKILLS_PATH.is_file():
        report.error("skills/builtin.yaml", "missing (upstream builtin skill registry)")
        return set()
    try:
        doc = load_yaml_doc(BUILTIN_SKILLS_PATH)
    except Exception as exc:  # noqa: BLE001
        report.error("skills/builtin.yaml", f"parse error: {exc}")
        return set()
    names = set((doc.get("spec") or {}).get("skills") or [])
    if not names:
        report.error("skills/builtin.yaml", "spec.skills is empty")
    return names


def validate_profile(path: Path, lock: dict, builtin: set[str], report: Report) -> Bundle | None:
    app = path.name
    where = f"profiles/{app}"

    try:
        profile = load_yaml_doc(path / "profile.yaml")
    except Exception as exc:  # noqa: BLE001
        report.error(f"{where}/profile.yaml", str(exc))
        return None

    spec = profile.get("spec")
    if not isinstance(spec, dict):
        report.error(f"{where}/profile.yaml", "missing spec")
        return None
    for key in REQUIRED_PROFILE_KEYS:
        if key not in spec:
            report.error(f"{where}/profile.yaml", f"missing spec.{key}")

    if profile.get("kind") != "Profile":
        report.error(f"{where}/profile.yaml", f"kind must be Profile, got {profile.get('kind')!r}")

    lock_spec = lock.get("spec") or {}
    expect_model = (lock_spec.get("llm") or {}).get("modelId")
    expect_runtime = (lock_spec.get("worker") or {}).get("runtime")
    expect_contract = (lock_spec.get("contracts") or {}).get("agentteams")

    if expect_model and spec.get("model") != expect_model:
        report.error(f"{where}/profile.yaml", f"model {spec.get('model')!r} != lock llm.modelId {expect_model!r}")
    if expect_runtime and spec.get("runtime") != expect_runtime:
        report.error(f"{where}/profile.yaml", f"runtime {spec.get('runtime')!r} != lock worker.runtime {expect_runtime!r}")

    tenancy = spec.get("tenancy") or {}
    for key in TENANCY_KEYS:
        if not tenancy.get(key):
            report.error(f"{where}/profile.yaml", f"missing spec.tenancy.{key}")
    if tenancy.get("matrixSpace") and tenancy.get("matrixSpace") != spec.get("team"):
        report.warn(f"{where}/profile.yaml", "matrixSpace differs from team name (allowed, but verify Space per app rule)")

    # Team 级 token 配额：每个应用必须有且字段可计算；执行语义见 ADR-0005。
    quota = tenancy.get("quota")
    if not isinstance(quota, dict):
        report.error(f"{where}/profile.yaml", "missing spec.tenancy.quota (Team token quota is required)")
    else:
        if quota.get("window") != "24h":
            report.error(f"{where}/profile.yaml", "tenancy.quota.window must be '24h' (rolling window)")
        tokens = quota.get("tokens")
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens <= 0:
            report.error(f"{where}/profile.yaml", "tenancy.quota.tokens must be a positive integer")
        warn_ratio = quota.get("warnRatio", 0.8)
        if (isinstance(warn_ratio, bool) or not isinstance(warn_ratio, (int, float))
                or not 0 < float(warn_ratio) < 1):
            report.error(f"{where}/profile.yaml", "tenancy.quota.warnRatio must be between 0 and 1 (exclusive)")

    repos = normalize_repos(spec, where, report)
    if not repos:
        return None
    explicit_repos = spec.get("repos") is not None

    # ---- optional platform run constraints ------------------------------
    # Injected into every Worker's identity at render time, so the dispatch/recovery rules
    # have one source instead of five near-identical copies. Unknown keys are errors: a typo
    # would silently render an unconstrained Worker.
    constraints = spec.get("runConstraints")
    if constraints is None:
        constraints = {}
    elif not isinstance(constraints, dict):
        report.error(f"{where}/profile.yaml", "spec.runConstraints must be a mapping")
        constraints = {}
    else:
        unknown = sorted(set(constraints) - {"leader", "worker"})
        if unknown:
            report.error(f"{where}/profile.yaml", f"spec.runConstraints has unknown keys: {unknown}")
        for key in ("leader", "worker"):
            if key in constraints and not str(constraints.get(key) or "").strip():
                report.error(f"{where}/profile.yaml", f"spec.runConstraints.{key} is empty")

    # ---- workers -------------------------------------------------------
    declared = list(spec.get("workers") or [])
    worker_files = sorted(p for p in (path / "workers").glob("*.yaml"))
    if not worker_files:
        report.error(f"{where}/workers", "no worker files")
    by_name: dict[str, dict] = {}
    worker_docs: list[tuple[Path, dict]] = []
    for wf in worker_files:
        try:
            doc = load_yaml_doc(wf)
        except Exception as exc:  # noqa: BLE001
            report.error(f"{where}/workers/{wf.name}", str(exc))
            continue
        name = (doc.get("metadata") or {}).get("name")
        if doc.get("kind") != "Worker":
            report.error(f"{where}/workers/{wf.name}", f"kind must be Worker, got {doc.get('kind')!r}")
        if name != wf.stem:
            report.error(f"{where}/workers/{wf.name}", f"file name must equal metadata.name ({name!r})")
        if name in by_name:
            report.error(f"{where}/workers/{wf.name}", f"duplicate worker name {name!r}")
        wspec = doc.get("spec") or {}
        if wspec.get("model") != spec.get("model"):
            report.error(f"{where}/workers/{wf.name}", f"model {wspec.get('model')!r} != profile model {spec.get('model')!r}")
        if wspec.get("runtime") != spec.get("runtime"):
            report.error(f"{where}/workers/{wf.name}", f"runtime {wspec.get('runtime')!r} != profile runtime {spec.get('runtime')!r}")
        if wspec.get("state") != "Running":
            report.warn(f"{where}/workers/{wf.name}", f"state is {wspec.get('state')!r}, expected 'Running'")
        if expect_contract and doc.get("apiVersion") != expect_contract:
            report.error(f"{where}/workers/{wf.name}", f"apiVersion {doc.get('apiVersion')!r} != lock {expect_contract!r}")
        for skill in wspec.get("skills") or []:
            local = (SKILLS_SRC / str(skill) / "SKILL.md").is_file()
            if not local and skill not in builtin:
                report.error(
                    f"{where}/workers/{wf.name}",
                    f"unknown skill {skill!r}: not in skills/src/ nor skills/builtin.yaml",
                )
        for key in ("identity", "soul", "agents"):
            # An empty identity/soul/agents block still "works" but produces an agent with no
            # instructions, so fail closed: a silently blank Worker is worse than a red gate.
            if not str(wspec.get(key) or "").strip():
                report.error(f"{where}/workers/{wf.name}", f"spec.{key} is empty")
        role = "leader" if name == spec.get("leader") else "worker"
        blocks: list[str] = []
        prefix = str(constraints.get(role) or "").strip()
        if prefix:
            blocks.append(prefix)
        if explicit_repos:
            blocks.append(repos_identity_block(repos))
        if blocks:
            blocks.append(str(wspec.get("identity") or ""))
            wspec["identity"] = LiteralStr("\n\n".join(blocks))
        by_name[name] = doc
        worker_docs.append((wf, doc))

    if declared and set(declared) != set(by_name):
        missing = sorted(set(declared) - set(by_name))
        extra = sorted(set(by_name) - set(declared))
        if missing:
            report.error(f"{where}/profile.yaml", f"spec.workers lists missing workers: {missing}")
        if extra:
            report.error(f"{where}/workers", f"worker files not listed in spec.workers: {extra}")
    if len(declared) != len(by_name) and declared:
        report.error(f"{where}/profile.yaml", "spec.workers contains duplicates")
    # keep render order deterministic: profile.yaml order, then any extras alphabetically
    order = {name: i for i, name in enumerate(declared)}
    worker_docs.sort(key=lambda item: (order.get(item[1]["metadata"]["name"], 10_000), item[1]["metadata"]["name"]))

    # ---- team ----------------------------------------------------------
    team_path = path / "team.yaml"
    if not team_path.is_file():
        report.error(f"{where}/team.yaml", "missing")
        return None
    try:
        team = load_yaml_doc(team_path)
    except Exception as exc:  # noqa: BLE001
        report.error(f"{where}/team.yaml", str(exc))
        return None
    if team.get("kind") != "Team":
        report.error(f"{where}/team.yaml", f"kind must be Team, got {team.get('kind')!r}")
    tspec = team.get("spec") or {}
    team_name = (team.get("metadata") or {}).get("name")
    if team_name != spec.get("team"):
        report.error(f"{where}/team.yaml", f"team name {team_name!r} != profile team {spec.get('team')!r}")
    members = list(tspec.get("workerMembers") or [])
    leaders = [m for m in members if m.get("role") == "team_leader"]
    if len(leaders) != 1:
        report.error(f"{where}/team.yaml", f"expected exactly 1 team_leader, found {len(leaders)}")
    elif leaders[0].get("name") != spec.get("leader"):
        report.error(f"{where}/team.yaml", f"team_leader {leaders[0].get('name')!r} != profile leader {spec.get('leader')!r}")
    member_names = {m.get("name") for m in members}
    if member_names != set(by_name):
        report.error(
            f"{where}/team.yaml",
            f"workerMembers != worker files (missing={sorted(set(by_name) - member_names)}, unknown={sorted(member_names - set(by_name))})",
        )
    if not (tspec.get("admin") or {}).get("matrixUserId"):
        report.error(f"{where}/team.yaml", "missing spec.admin.matrixUserId")

    # ---- human ---------------------------------------------------------
    human_doc = None
    human_name: str | None = None
    human_path = path / "human.yaml"
    if human_path.is_file():
        try:
            human = load_yaml_doc(human_path)
        except Exception as exc:  # noqa: BLE001
            report.error(f"{where}/human.yaml", str(exc))
            human = None
        if human is not None:
            if human.get("kind") != "Human":
                report.error(f"{where}/human.yaml", f"kind must be Human, got {human.get('kind')!r}")
            hname = (human.get("metadata") or {}).get("name")
            human_name = hname
            if spec.get("human") and hname != spec.get("human"):
                report.error(f"{where}/human.yaml", f"human {hname!r} != profile human {spec.get('human')!r}")
            hspec = human.get("spec") or {}
            if not isinstance(hspec.get("permissionLevel"), int):
                report.error(f"{where}/human.yaml", "spec.permissionLevel must be an integer")
            if team_name not in (hspec.get("accessibleTeams") or []):
                report.error(f"{where}/human.yaml", f"spec.accessibleTeams must include {team_name!r}")
            human_doc = (human_path, human)
    elif spec.get("human"):
        report.warn(f"{where}/human.yaml", f"profile declares human {spec.get('human')!r} but file is missing")

    # ---- naming standard (docs/naming.md v1, ADR-0004) ------------------
    check_naming(app, spec, by_name, team_name, human_name, report)

    # ---- secret scan ---------------------------------------------------
    for p in [path / "profile.yaml", *[f for f, _ in worker_docs], team_path, human_path]:
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        for pat in SECRET_PATTERNS:
            if pat.search(text):
                report.error(f"{where}/{p.name}", f"looks like a hardcoded credential (pattern {pat.pattern})")

    return Bundle(
        repos=repos,
        app=app,
        profile_path=path / "profile.yaml",
        profile=profile,
        worker_docs=worker_docs,
        team_doc=(team_path, team),
        human_doc=human_doc,
    )


def render_bundle(bundle: Bundle, lock: dict) -> str:
    lock_meta = lock.get("metadata") or {}
    spec = bundle.profile.get("spec") or {}
    head = [
        "# 由 scripts/render.py 生成，禁止手改；改 profiles/ 后重新渲染。",
        f"# app: {bundle.app}",
        f"# lock: versions/platform.lock.yaml revision {lock_meta.get('revision')}",
        f"# model: {spec.get('model')}   runtime: {spec.get('runtime')}   team: {spec.get('team')}",
        f"# order: Worker x{len(bundle.worker_docs)} -> Team -> Human   (agt apply 无 dry-run，顺序敏感)",
        f"# source: {bundle.profile_path.relative_to(ROOT).as_posix()} + workers/*.yaml + team.yaml",
        "",
    ]
    chunks = ["\n".join(head)]
    docs = [doc for _, doc in bundle.worker_docs] + [bundle.team_doc[1]]
    if bundle.human_doc:
        docs.append(bundle.human_doc[1])
    for doc in docs:
        body = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=4096, default_flow_style=False)
        chunks.append("---\n" + body)
    return "\n".join(chunks)


def check_naming(
    app: str,
    spec: dict,
    by_name: dict[str, dict],
    team_name: str | None,
    human_name: str | None,
    report: Report,
) -> None:
    """Enforce docs/naming.md v1 (ADR-0004).

    Worker names live in one global namespace on the platform, so the name itself
    has to carry the owning squad. Every check here is a hard error: a renaming
    mistake is exactly what overwrote chip-deep's verifier in HANDOFF §6.1 #32.
    """

    where = f"profiles/{app}"
    if not SQUAD_RE.match(app):
        report.error(
            where,
            f"naming: squad id {app!r} must match ^[a-z][a-z0-9]{{2,23}}$ (no hyphens; "
            "hyphens belong to the role, e.g. chipdeep-code-reviewer)",
        )
    if spec.get("appId") != app:
        report.error(where, f"naming: spec.appId {spec.get('appId')!r} must equal the profile directory name {app!r}")

    expect_team = f"{app}-squad"
    if spec.get("team") != expect_team:
        report.error(where, f"naming: spec.team must be {expect_team!r}, got {spec.get('team')!r}")
    if team_name and team_name != expect_team:
        report.error(f"{where}/team.yaml", f"naming: team name must be {expect_team!r}, got {team_name!r}")

    tenancy = spec.get("tenancy") or {}
    for key in ("matrixSpace", "gatewayConsumer"):
        if tenancy.get(key) != expect_team:
            report.error(where, f"naming: tenancy.{key} must equal the team name {expect_team!r}")
    if tenancy.get("minioPrefix") != f"{expect_team}/":
        report.error(where, f"naming: tenancy.minioPrefix must be {expect_team + '/'!r}")

    expect_leader = f"{app}-lead"
    if spec.get("leader") != expect_leader:
        report.error(where, f"naming: spec.leader must be {expect_leader!r}, got {spec.get('leader')!r}")
    if spec.get("human") and spec.get("human") != f"{app}-owner":
        report.error(where, f"naming: spec.human must be {app}-owner, got {spec.get('human')!r}")
    if human_name and human_name != f"{app}-owner":
        report.error(f"{where}/human.yaml", f"naming: human name must be {app}-owner, got {human_name!r}")

    prefix = f"{app}-"
    if expect_leader not in by_name:
        report.error(where, f"naming: leader {expect_leader!r} has no workers/{expect_leader}.yaml")
    for name, doc in by_name.items():
        if not name.startswith(prefix):
            report.error(f"{where}/workers/{name}.yaml", f"naming: worker name must start with {prefix!r}")
            continue
        role = name[len(prefix):]
        if role not in WORKER_ROLES:
            report.error(
                f"{where}/workers/{name}.yaml",
                f"naming: role {role!r} is not in the allowlist {WORKER_ROLES}",
            )
        for skill in (doc.get("spec") or {}).get("skills") or []:
            if (SKILLS_SRC / str(skill)).is_dir() and not str(skill).startswith(prefix):
                report.error(
                    f"{where}/workers/{name}.yaml",
                    f"naming: local skill {skill!r} must start with {prefix!r}",
                )


def check_unique_worker_names(profile_dirs: list[Path], report: Report) -> None:
    """Worker names are global on the platform, not scoped to a Team.

    `agt apply` matches Workers by name, so two apps declaring the same Worker
    name silently rewrites the first app's Worker (identity and skills) instead
    of creating a second one; the Team create then fails with
    "Worker X is already a member of Team Y". Fail the render here so the
    collision is caught at review time, before anything touches the platform.
    """

    owner: dict[str, str] = {}
    for path in profile_dirs:
        for wf in sorted((path / "workers").glob("*.yaml")):
            try:
                doc = load_yaml_doc(wf)
            except Exception:  # invalid YAML is reported by validate_profile
                continue
            meta = doc.get("metadata") or {}
            name = meta.get("name")
            if not name:
                continue
            if name in owner and owner[name] != path.name:
                report.error(
                    f"profiles/{path.name}/workers/{wf.name}",
                    f"worker name {name!r} is already used by profile {owner[name]!r}; "
                    "worker names are global — prefix them with the app (e.g. tradingagents-verifier)",
                )
            else:
                owner.setdefault(name, path.name)


def discover_profiles(report: Report) -> list[Path]:
    if not PROFILES_DIR.is_dir():
        report.error("profiles", "directory missing")
        return []
    found = sorted(p for p in PROFILES_DIR.iterdir() if p.is_dir() and (p / "profile.yaml").is_file())
    if not found:
        report.error("profiles", "no profiles/<app>/profile.yaml found")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="validate only; fail on drift between build/ and profiles/")
    parser.add_argument("--app", help="render a single app (default: all profiles)")
    parser.add_argument("--list", action="store_true", help="list profiles and exit")
    parser.add_argument("--out", help="output directory (default: build/)")
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = Report()

    profile_dirs = discover_profiles(report)
    check_unique_worker_names(profile_dirs, report)
    if args.list:
        for p in profile_dirs:
            print(p.name)
        return 0 if report.ok else 1

    if args.app:
        profile_dirs = [p for p in profile_dirs if p.name == args.app]
        if not profile_dirs:
            report.error("--app", f"no profile named {args.app!r}")
            _print_report(report)
            return 1

    lock = load_lock(report)
    builtin = load_builtin_skills(report)
    out_dir = Path(args.out).resolve() if args.out else BUILD_DIR

    bundles: list[Bundle] = []
    for path in profile_dirs:
        bundle = validate_profile(path, lock, builtin, report)
        if bundle is not None:
            bundle.rendered = render_bundle(bundle, lock)
            bundles.append(bundle)

    drift = 0
    for bundle in bundles:
        target = out_dir / bundle.app / "agentteams.yaml"
        if args.check:
            if not target.is_file():
                report.warn(f"build/{bundle.app}/agentteams.yaml", "missing (run render.py to create)")
                drift += 1
                continue
            if target.read_text(encoding="utf-8") != bundle.rendered:
                report.error(f"build/{bundle.app}/agentteams.yaml", "drift from profiles/ (re-run render.py)")
                drift += 1
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(bundle.rendered, encoding="utf-8")
            report.note(f"rendered {target.relative_to(ROOT).as_posix()}")

        spec = bundle.profile.get("spec") or {}
        report.note(
            f"{bundle.app}: {len(bundle.worker_docs)} workers, team {spec.get('team')}, "
            f"leader {spec.get('leader')}, human {(spec.get('human') or '-')}"
        )

    _print_report(report)
    return 0 if report.ok else 1


def _print_report(report: Report) -> None:
    for msg in report.notes:
        print(f"  [ok]   {msg}")
    for msg in report.warnings:
        print(f"  [warn] {msg}")
    for msg in report.errors:
        print(f"  [FAIL] {msg}")
    summary = f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)"
    print(("PASS" if report.ok else "FAIL") + f": {summary}")
    if report.ok:
        print("RESULT OK")


if __name__ == "__main__":
    raise SystemExit(main())
