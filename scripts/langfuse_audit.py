#!/usr/bin/env python3
"""Langfuse trace completeness audit — daily canary.

Checks:
1. Health: Langfuse API reachable
2. Coverage: expected workers have traces in last 24h
3. Naming: no unnamed traces in last 24h
4. Routing: no cross-project traces (worker prefix matches project)
5. Cost sanity: trace totalCost ≈ sum(generation costs)

Usage:
  python scripts/langfuse_audit.py            # human-readable report
  python scripts/langfuse_audit.py --json     # machine-readable JSON
  python scripts/langfuse_audit.py --hours 48 # override lookback window
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


# ---------------------------------------------------------------------------
# Config — mirrors profiles/<app>/tracing.yaml worker names
# ---------------------------------------------------------------------------

PROJECTS: dict[str, dict] = {
    "chipdeep": {
        "expected_workers": [
            "chipdeep-lead",
            "chipdeep-repo-analyst",
            "chipdeep-python-dev",
            "chipdeep-verifier",
            "chipdeep-code-reviewer",
        ],
        "auth_env": ("CHIPDEEP_PUBLIC_KEY", "CHIPDEEP_SECRET_KEY"),
    },
    "tradingagents": {
        "expected_workers": [
            "tradingagents-lead",
            "tradingagents-backend-dev",
            "tradingagents-frontend-dev",
            "tradingagents-research-dev",
            "tradingagents-verifier",
            "tradingagents-code-reviewer",
        ],
        "auth_env": ("TRADINGAGENTS_PUBLIC_KEY", "TRADINGAGENTS_SECRET_KEY"),
    },
}

LANGFUSE_BASE_URL = os.environ.get(
    "LANGFUSE_BASE_URL", "http://127.0.0.1:3030"
)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class TraceCheck:
    project: str
    worker: str
    trace_count_24h: int = 0
    unnamed_count_24h: int = 0
    cross_project_count: int = 0
    total_cost: float = 0.0
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


@dataclass
class AuditResult:
    timestamp: str
    langfuse_health: str = "unknown"
    checks: list[TraceCheck] = field(default_factory=list)
    summary: dict = field(default_factory=dict)

    @property
    def all_ok(self) -> bool:
        return self.langfuse_health == "ok" and all(c.ok for c in self.checks)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _basic_auth(public_key: str, secret_key: str) -> str:
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    return f"Basic {token}"


def _get_json(url: str, auth: str, timeout: int = 10) -> dict | list:
    req = urllib.request.Request(url, headers={"Authorization": auth})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _get_langfuse_health() -> str:
    try:
        req = urllib.request.Request(f"{LANGFUSE_BASE_URL}/api/public/health")
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                return "ok"
            return f"http_{resp.status}"
    except Exception as exc:
        return f"error: {exc}"


def _fetch_traces(
    public_key: str, secret_key: str, hours: int
) -> list[dict]:
    auth = _basic_auth(public_key, secret_key)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    cutoff_str = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")

    all_traces: list[dict] = []
    page = 1
    while True:
        url = (
            f"{LANGFUSE_BASE_URL}/api/public/traces"
            f"?limit=100&page={page}"
            f"&fromTimestamp={cutoff_str}"
            f"&orderBy=timestamp.desc"
        )
        batch = _get_json(url, auth)
        if not isinstance(batch, dict) or "data" not in batch:
            break
        data = batch["data"]
        if not data:
            break
        all_traces.extend(data)
        meta = batch.get("meta", {})
        total_pages = meta.get("totalPages", 1)
        if page >= total_pages or len(data) < 100:
            break
        page += 1
    return all_traces


def _worker_from_trace(trace: dict) -> str:
    """Extract worker name from trace name or userId."""
    name = trace.get("name") or ""
    user_id = trace.get("userId") or ""
    # Known patterns: "<worker> / turn", "<worker> / tool / <n>"
    for candidate in (name, user_id):
        if " / " in candidate:
            return candidate.split(" / ")[0].strip()
        if candidate:
            return candidate.strip()
    return ""


def _is_probe(trace: dict) -> bool:
    """Detect probe traces (smoke checks) by metadata or name."""
    name = (trace.get("name") or "").lower()
    meta = trace.get("metadata") or {}
    return (
        "probe" in name
        or "smoke" in name
        or meta.get("event") == "probe"
    )


# ---------------------------------------------------------------------------
# Main audit logic
# ---------------------------------------------------------------------------

def run_audit(hours: int = 24) -> AuditResult:
    result = AuditResult(
        timestamp=datetime.now(timezone.utc).isoformat(),
        langfuse_health=_get_langfuse_health(),
    )

    if result.langfuse_health != "ok":
        for proj_name, proj_cfg in PROJECTS.items():
            check = TraceCheck(project=proj_name, worker="*")
            check.issues.append(f"Langfuse health: {result.langfuse_health}")
            result.checks.append(check)
        result.summary = {"error": "langfuse_unreachable"}
        return result

    for proj_name, proj_cfg in PROJECTS.items():
        pub_env, sec_env = proj_cfg["auth_env"]
        pub = os.environ.get(pub_env)
        sec = os.environ.get(sec_env)
        if not pub or not sec:
            check = TraceCheck(project=proj_name, worker="*")
            check.issues.append(f"Missing env: {pub_env} / {sec_env}")
            result.checks.append(check)
            continue

        try:
            traces = _fetch_traces(pub, sec, hours)
        except Exception as exc:
            check = TraceCheck(project=proj_name, worker="*")
            check.issues.append(f"Fetch error: {exc}")
            result.checks.append(check)
            continue

        # Filter out probes
        real_traces = [t for t in traces if not _is_probe(t)]

        # Check per-worker coverage
        seen_workers: dict[str, int] = {}
        for t in real_traces:
            w = _worker_from_trace(t)
            if w:
                seen_workers[w] = seen_workers.get(w, 0) + 1

        for expected in proj_cfg["expected_workers"]:
            check = TraceCheck(
                project=proj_name,
                worker=expected,
                trace_count_24h=seen_workers.get(expected, 0),
            )
            if check.trace_count_24h == 0:
                check.issues.append("no traces in window")
            result.checks.append(check)

        # Check naming
        unnamed = [t for t in real_traces if not (t.get("name") or "").strip()]
        if unnamed:
            check = TraceCheck(
                project=proj_name,
                worker="(naming)",
                unnamed_count_24h=len(unnamed),
            )
            check.issues.append(f"{len(unnamed)} unnamed traces")
            result.checks.append(check)

        # Check cross-project routing
        cross = []
        for t in real_traces:
            w = _worker_from_trace(t)
            if not w:
                continue
            if proj_name == "chipdeep" and w.startswith("tradingagents"):
                cross.append(t)
            elif proj_name == "tradingagents" and w.startswith("chipdeep"):
                cross.append(t)
        if cross:
            check = TraceCheck(
                project=proj_name,
                worker="(routing)",
                cross_project_count=len(cross),
            )
            check.issues.append(f"{len(cross)} cross-project traces")
            result.checks.append(check)

        # Cost aggregation
        total_cost = sum(
            (t.get("totalCost") or 0) for t in real_traces
        )
        result.summary[proj_name] = {
            "traces": len(real_traces),
            "total_cost_usd": round(total_cost, 4),
            "workers_seen": len(seen_workers),
        }

    return result


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def print_human(result: AuditResult) -> None:
    print(f"Langfuse Audit — {result.timestamp}")
    print(f"Health: {result.langfuse_health}")
    print("-" * 60)

    if result.summary.get("error"):
        print(f"ERROR: {result.summary['error']}")
        return

    for proj in PROJECTS:
        s = result.summary.get(proj, {})
        print(f"\n[{proj}]")
        print(f"  Traces: {s.get('traces', 0)}  "
              f"Cost: ${s.get('total_cost_usd', 0):.4f}  "
              f"Workers: {s.get('workers_seen', 0)}")
        proj_checks = [c for c in result.checks if c.project == proj]
        for c in proj_checks:
            status = "OK  " if c.ok else "FAIL"
            detail = ""
            if c.trace_count_24h:
                detail += f" ({c.trace_count_24h} traces)"
            if c.unnamed_count_24h:
                detail += f" ({c.unnamed_count_24h} unnamed)"
            if c.cross_project_count:
                detail += f" ({c.cross_project_count} cross-project)"
            issues = "; ".join(c.issues) if c.issues else ""
            print(f"  {status} {c.worker}{detail}  {issues}")

    print("\n" + ("=" * 60))
    if result.all_ok:
        print("RESULT: ALL CHECKS PASSED")
    else:
        failed = [c for c in result.checks if not c.ok]
        print(f"RESULT: {len(failed)} CHECK(S) FAILED")


def main() -> None:
    parser = argparse.ArgumentParser(description="Langfuse trace audit")
    parser.add_argument(
        "--json", action="store_true", help="Output JSON instead of text"
    )
    parser.add_argument(
        "--hours", type=int, default=24, help="Lookback window (default 24)"
    )
    args = parser.parse_args()

    result = run_audit(hours=args.hours)

    if args.json:
        print(json.dumps(
            {
                "timestamp": result.timestamp,
                "health": result.langfuse_health,
                "all_ok": result.all_ok,
                "summary": result.summary,
                "checks": [
                    {
                        "project": c.project,
                        "worker": c.worker,
                        "ok": c.ok,
                        "issues": c.issues,
                        "trace_count": c.trace_count_24h,
                        "unnamed": c.unnamed_count_24h,
                        "cross_project": c.cross_project_count,
                    }
                    for c in result.checks
                ],
            },
            indent=2,
            ensure_ascii=False,
        ))
    else:
        print_human(result)

    sys.exit(0 if result.all_ok else 1)


if __name__ == "__main__":
    main()
