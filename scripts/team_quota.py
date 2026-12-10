#!/usr/bin/env python3
"""Team 级 token 配额：读取 profile 声明与 Langfuse 用量，输出 OK/WARN/OVER。

数据源是 tracing 栈的 ClickHouse（`traces.tags` 里的 `team:<name>`），只读。
CI/无 Docker 环境用 `--usage-file` 注入 fixture。

用法：
    python scripts/team_quota.py
    python scripts/team_quota.py --json
    python scripts/team_quota.py --usage-file scripts/fixtures/quota-usage-over.json
    python scripts/team_quota.py --fail-on warn

退出码：0 未触发阈值；1 触发（默认 OVER，`--fail-on warn` 时含 WARN）；2 数据错误。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILES_DIR = ROOT / "profiles"
CLICKHOUSE_CONTAINER = os.environ.get("TRACING_CLICKHOUSE_CONTAINER", "agentteams-tracing-clickhouse-1")


class QuotaError(RuntimeError):
    """配额声明或数据源不可用。"""


@dataclass(frozen=True)
class Quota:
    team: str
    app: str
    tokens: int
    warn_ratio: float


def load_quotas(profiles_dir: Path = PROFILES_DIR) -> dict[str, Quota]:
    """读取每个 profile 的 `spec.tenancy.quota`，team 名作为 key。"""
    quotas: dict[str, Quota] = {}
    paths = sorted(Path(profiles_dir).glob("*/profile.yaml"))
    if not paths:
        raise QuotaError(f"no profiles/*/profile.yaml under {profiles_dir}")
    for path in paths:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        spec = doc.get("spec") or {}
        team = spec.get("team")
        app = path.parent.name
        if not team:
            raise QuotaError(f"{path}: missing spec.team")
        quota = (spec.get("tenancy") or {}).get("quota")
        if not isinstance(quota, dict):
            raise QuotaError(f"{path}: missing spec.tenancy.quota")
        tokens = quota.get("tokens")
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens <= 0:
            raise QuotaError(f"{path}: spec.tenancy.quota.tokens must be a positive integer")
        warn_ratio = quota.get("warnRatio", 0.8)
        if isinstance(warn_ratio, bool) or not isinstance(warn_ratio, (int, float)) or not 0 < float(warn_ratio) < 1:
            raise QuotaError(f"{path}: spec.tenancy.quota.warnRatio must be between 0 and 1")
        if team in quotas:
            raise QuotaError(f"duplicate team {team!r} in {path}")
        quotas[team] = Quota(team=team, app=app, tokens=tokens, warn_ratio=float(warn_ratio))
    return quotas


def load_usage_file(path: Path) -> dict[str, int]:
    """读取 `{"team-name": tokens}`；也接受 `{"teams": {...}}` 便于外部生成。"""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("teams"), dict):
        payload = payload["teams"]
    if not isinstance(payload, dict):
        raise QuotaError(f"{path}: usage file must be a JSON object of team -> tokens")
    usage: dict[str, int] = {}
    for team, value in payload.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise QuotaError(f"{path}: usage for {team!r} must be a non-negative integer")
        usage[str(team)] = value
    return usage


def usage_from_clickhouse(hours: int = 24, container: str = CLICKHOUSE_CONTAINER) -> dict[str, int]:
    """按 `team:` 标签聚合滚动窗口内的 token 总量（只读）。"""
    sql = (
        "SELECT tag, sum(o.usage_details['total']) AS tokens "
        "FROM observations AS o INNER JOIN traces AS t ON t.id = o.trace_id "
        "ARRAY JOIN t.tags AS tag "
        "WHERE tag LIKE 'team:%' AND o.start_time > now() - INTERVAL "
        f"{int(hours)} HOUR "
        "GROUP BY tag"
    )
    try:
        proc = subprocess.run(
            ["docker", "exec", container, "clickhouse-client", "-q", sql, "--format", "TSV"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:  # docker 不在 PATH
        raise QuotaError("docker not found; use --usage-file for offline evaluation") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().replace("\n", " ")[:300]
        raise QuotaError(f"clickhouse query failed (exit {proc.returncode}): {detail}")
    usage: dict[str, int] = {}
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) != 2 or not parts[0].startswith("team:"):
            continue
        team = parts[0][len("team:"):]
        try:
            usage[team] = int(parts[1])
        except ValueError as exc:
            raise QuotaError(f"unexpected clickhouse row: {line!r}") from exc
    return usage


def load_usage(hours: int = 24, container: str = CLICKHOUSE_CONTAINER) -> tuple[dict[str, int], str]:
    """按优先级取用量：`TEAM_QUOTA_USAGE_FILE` 覆盖 > ClickHouse。

    覆盖变量只用于离线/演练，生产默认走 ClickHouse；runbook 里有说明。
    """
    override = os.environ.get("TEAM_QUOTA_USAGE_FILE", "").strip()
    if override:
        return load_usage_file(Path(override)), f"file:{override}"
    return usage_from_clickhouse(hours, container), f"clickhouse:{container}"


def evaluate(quotas: dict[str, Quota], usage: dict[str, int]) -> list[dict]:
    rows: list[dict] = []
    for team in sorted(quotas):
        quota = quotas[team]
        used = int(usage.get(team, 0))
        ratio = used / quota.tokens
        if used > quota.tokens:
            status = "OVER"
        elif ratio >= quota.warn_ratio:
            status = "WARN"
        else:
            status = "OK"
        rows.append({
            "team": team,
            "app": quota.app,
            "used": used,
            "limit": quota.tokens,
            "ratio": round(ratio, 4),
            "status": status,
        })
    return rows


def table(rows: Iterable[dict]) -> str:
    header = f"{'TEAM':<24} {'USED':>14} {'LIMIT':>14} {'USED%':>7}  STATUS"
    lines = [header, "-" * len(header)]
    for row in rows:
        lines.append(
            f"{row['team']:<24} {row['used']:>14,} {row['limit']:>14,} "
            f"{row['ratio'] * 100:>6.1f}%  {row['status']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--profiles-dir", default=str(PROFILES_DIR))
    parser.add_argument("--usage-file", default="", help="离线 fixture；不传则读 ClickHouse")
    parser.add_argument("--hours", type=int, default=24, help="滚动窗口（当前仅支持 24）")
    parser.add_argument("--container", default=CLICKHOUSE_CONTAINER, help="tracing ClickHouse 容器名")
    parser.add_argument("--team", default="", help="只评估一个 Team（默认全部）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--fail-on", choices=("over", "warn", "never"), default="over")
    parser.add_argument("--quiet", action="store_true", help="只输出汇总行")
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.hours != 24:
        parser.error("only --hours 24 is supported (profiles declare window: 24h)")

    try:
        quotas = load_quotas(Path(args.profiles_dir))
        if args.team:
            if args.team not in quotas:
                raise QuotaError(f"unknown team {args.team!r}; known: {', '.join(sorted(quotas))}")
            quotas = {args.team: quotas[args.team]}
        if args.usage_file:
            usage = load_usage_file(Path(args.usage_file))
            source = f"file:{args.usage_file}"
        else:
            usage, source = load_usage(args.hours, args.container)
        rows = evaluate(quotas, usage)
    except (QuotaError, json.JSONDecodeError, OSError) as exc:
        print(f"[quota] ERROR: {exc}", file=sys.stderr)
        return 2

    over = [row["team"] for row in rows if row["status"] == "OVER"]
    warn = [row["team"] for row in rows if row["status"] == "WARN"]
    triggered = bool(over) or (args.fail_on == "warn" and bool(warn))

    if args.json:
        print(json.dumps({
            "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": source,
            "windowHours": args.hours,
            "rows": rows,
            "over": over,
            "warn": warn,
        }, ensure_ascii=False, indent=2))
    else:
        if not args.quiet:
            print(f"[quota] source={source} window={args.hours}h")
            print(table(rows))
        summary = f"OVER={len(over)} WARN={len(warn)} OK={len(rows) - len(over) - len(warn)}"
        print(f"[quota] {summary}" + (f" over={','.join(over)}" if over else ""))

    return 1 if triggered else 0


if __name__ == "__main__":
    raise SystemExit(main())
