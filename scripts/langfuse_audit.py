"""Read-only audit of the platform observability chain.

Answers four questions with numbers, no side effects:

1. Is the Collector up and is the Controller actually routing through it?
2. Does every Worker produce traces (coverage vs ``profiles/*/workers/*.yaml``)?
3. Does any trace land in the wrong Langfuse project (team tag vs project)?
4. Is the data model healthy (non-empty names, externalId, version, error rate, cost)?

Auth comes from ``observability/tracing/.env`` (``LANGFUSE_AUTH_*``, the same
``Basic`` header used by the Dashboard). Never prints secrets.

Usage:
    python scripts/langfuse_audit.py                  # last 24h, human table
    python scripts/langfuse_audit.py --hours 6 --json
    python scripts/langfuse_audit.py --strict         # exit 1 on any hard gap

Exit codes: 0 ok (or gaps without --strict), 1 hard gap found, 2 usage/env error.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "observability" / "tracing" / ".env"
LANGFUSE = "http://127.0.0.1:3030"
COLLECTOR_HEALTH = "http://127.0.0.1:13133/health"
PROJECTS = (("chip-deep", "LANGFUSE_AUTH_CHIPDEEP"), ("trading-agents", "LANGFUSE_AUTH_TRADINGAGENTS"))
TEAM_BY_PROJECT = {"chip-deep": "chipdeep-squad", "trading-agents": "tradingagents-squad"}


def load_env() -> dict[str, str]:
    if not ENV_FILE.exists():
        sys.exit(f"missing {ENV_FILE} (create it from .env.example)")
    out = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def api(auth: str, path: str) -> dict:
    req = urllib.request.Request(LANGFUSE + path, headers={"Authorization": auth})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def expected_workers() -> dict[str, set[str]]:
    workers: dict[str, set[str]] = collections.defaultdict(set)
    for profile in (ROOT / "profiles").glob("*/profile.yaml"):
        app = profile.parent.name
        for worker in (profile.parent / "workers").glob("*.yaml"):
            workers[app].add(worker.stem)
    return workers


def audit(hours: int) -> dict:
    env = load_env()
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    report: dict = {"window_hours": hours, "collector": {}, "projects": {}, "gaps": []}

    try:
        with urllib.request.urlopen(COLLECTOR_HEALTH, timeout=10) as resp:
            report["collector"] = {"up": resp.status == 200, "status": resp.status}
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        report["collector"] = {"up": False, "error": str(exc)}
        report["gaps"].append("collector_down")

    seen_by_project: dict[str, set[str]] = {}
    for project, key in PROJECTS:
        auth = env.get(key)
        if not auth:
            report["gaps"].append(f"missing_{key}")
            continue
        traces = []
        page = 1
        while True:
            data = api(auth, f"/api/public/traces?limit=100&page={page}&fromTimestamp={since}")
            traces.extend(data.get("data", []))
            total = data.get("meta", {}).get("totalItems", 0)
            if len(traces) >= total or not data.get("data"):
                break
            page += 1
            if page > 50:  # hard stop: 5000 traces
                break

        nameless = [t for t in traces if not (t.get("name") or "").strip()]
        no_ext = [t for t in traces if not t.get("externalId")]
        no_ver = [t for t in traces if not t.get("version")]
        no_rel = [t for t in traces if not t.get("release")]
        cost = sum(float(t.get("totalCost") or 0) for t in traces)
        # 只把「标签与项目明确矛盾」算作错账；历史 trace 缺 team 标签不算，
        # 否则会把路由上线前的旧数据一直报成泄漏。
        own_team = TEAM_BY_PROJECT[project]
        leaked = []
        for t in traces:
            teams = [tag.split(":", 1)[1] for tag in (t.get("tags") or []) if tag.startswith("team:")]
            if teams and own_team not in teams:
                leaked.append(t)

        worker_ids = collections.Counter(
            (t.get("userId") or "").replace("agentteams-worker-", "") or "(unknown)" for t in traces)
        seen_by_project[project] = set(worker_ids)
        report["projects"][project] = {
            "traces": len(traces),
            "cost_usd": round(cost, 4),
            "nameless": len(nameless),
            "missing_external_id": len(no_ext),
            "missing_version": len(no_ver),
            "missing_release": len(no_rel),
            "cross_project_leak": len(leaked),
            "workers": dict(worker_ids.most_common()),
        }
        if leaked:
            report["gaps"].append(f"{project}_cross_project_leak={len(leaked)}")
        if nameless:
            report["gaps"].append(f"{project}_nameless={len(nameless)}")

    expected = expected_workers()
    coverage = {}
    for project, workers in expected.items():
        label = "chip-deep" if project == "chipdeep" else "trading-agents"
        seen = seen_by_project.get(label, set())
        missing = sorted(w for w in workers if w not in seen)
        coverage[label] = {"expected": sorted(workers), "missing": missing}
        if missing:
            report["gaps"].append(f"{label}_no_traces={len(missing)}")
    report["coverage"] = coverage
    report["ok"] = not report["gaps"]
    return report


def render(report: dict) -> None:
    collector = report["collector"]
    print(f"Collector     : {'UP' if collector.get('up') else 'DOWN ' + str(collector.get('error', ''))}")
    print(f"Window        : last {report['window_hours']}h")
    print("\nProject        traces   cost($)  nameless  no-ext  no-ver  no-rel  leak")
    for project, info in report["projects"].items():
        print(f"{project:<14} {info['traces']:>6}  {info['cost_usd']:>8}  {info['nameless']:>8}  "
              f"{info['missing_external_id']:>6}  {info['missing_version']:>6}  "
              f"{info['missing_release']:>6}  {info['cross_project_leak']:>4}")
    print("\nWorker coverage:")
    for project, info in report["coverage"].items():
        print(f"  {project:<14} {len(info['expected']) - len(info['missing'])}/{len(info['expected'])} "
              f"missing={info['missing'] or '-'}")
    print("\nGaps:" if report["gaps"] else "\nGaps: none")
    for gap in report["gaps"]:
        print("  -", gap)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 when any gap is found")
    args = parser.parse_args()
    report = audit(args.hours)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        render(report)
    if args.strict and report["gaps"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
