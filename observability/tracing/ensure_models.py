#!/usr/bin/env python3
"""登记 Langfuse 自定义模型价格（默认 deepseek-flash），让成本推断生效。

为什么需要：Langfuse 的成本是**摄入时**按模型定义算出来的。模型没登记、或 matchPattern
不命中时，usage 照常入库，但 totalCost 恒为 0，Cost Dashboard 全部为空（2026-12-09 真实故障）。
而且成本不回溯：补登记只对之后的数据生效，历史成本见同目录 backfill_costs.sql。

用法：
  python observability/tracing/ensure_models.py
  python observability/tracing/ensure_models.py --dry-run
  python observability/tracing/ensure_models.py --url http://127.0.0.1:3030

默认读同目录 .env 里所有 LANGFUSE_AUTH_* 变量：一个应用一个 Basic 头、对应一个 Langfuse
项目，脚本会对每个项目各登记一遍。进程环境里同名的 LANGFUSE_AUTH_* 也会被采用（便于 CI）。
同名模型已存在时跳过——公共 API 没有改价接口，改价请走 UI（Settings -> Models），或先删后建。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).with_name(".env")

# 官方峰时价（USD / token）。谷时是峰时的一半；这里统一用峰价，看板因此是上界，
# 偏保守（预算/告警不会低报）。2026-12 实测实际花费约为上界的 64%。
PER_MILLION = 1_000_000
MODELS = [
    {
        "modelName": "deepseek-flash",
        "matchPattern": r"(?i)^(deepseek/)?deepseek-flash$",
        "unit": "TOKENS",
        "pricingTiers": [
            {
                "name": "Standard",
                "isDefault": True,
                "priority": 0,
                "conditions": [],
                "prices": {
                    "input": 0.30 / PER_MILLION,
                    "input_cached_tokens": 0.006 / PER_MILLION,
                    "output": 1.20 / PER_MILLION,
                },
            }
        ],
    },
]


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def auths(env_path: Path) -> list[tuple[str, str]]:
    values = load_env(env_path)
    for key, value in os.environ.items():
        if key.startswith("LANGFUSE_AUTH_") and value:
            values.setdefault(key, value)
    return [
        (key.removeprefix("LANGFUSE_AUTH_").lower(), value)
        for key, value in sorted(values.items())
        if key.startswith("LANGFUSE_AUTH_") and value
    ]


def post_model(url: str, auth: str, model: dict) -> tuple[bool, str]:
    request = urllib.request.Request(
        f"{url.rstrip('/')}/api/public/models",
        data=json.dumps(model).encode("utf-8"),
        headers={"Authorization": auth, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read().decode("utf-8") or "{}")
            return True, str(body.get("id", "ok"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        if error.code == 400 and "already exists" in detail:
            return False, "already exists"
        return False, f"HTTP {error.code}: {detail[:300]}"
    except urllib.error.URLError as error:
        return False, f"unreachable: {error.reason}"


def main() -> int:
    parser = argparse.ArgumentParser(description="登记 Langfuse 模型价格（幂等）")
    parser.add_argument("--url", default="http://127.0.0.1:3030", help="Langfuse 地址")
    parser.add_argument("--env-file", type=Path, default=ENV_FILE, help="默认读同目录 .env")
    parser.add_argument("--dry-run", action="store_true", help="只打印将写入的模型")
    args = parser.parse_args()

    targets = auths(args.env_file)
    if not targets:
        print(f"没有在 {args.env_file} 或环境变量里找到 LANGFUSE_AUTH_*", file=sys.stderr)
        return 1

    failures = 0
    for app, auth in targets:
        for model in MODELS:
            if args.dry_run:
                print(f"[dry-run] {app}: {model['modelName']} {model['pricingTiers'][0]['prices']}")
                continue
            created, detail = post_model(args.url, auth, model)
            if created:
                state = "created"
            elif detail == "already exists":
                state = "skipped"
            else:
                state = "FAILED"
                failures += 1
            print(f"[{state}] {app}: {model['modelName']} -> {detail}")

    if failures:
        print("提示：改价需在 UI（Settings -> Models）操作，公共 API 不支持更新价格。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
