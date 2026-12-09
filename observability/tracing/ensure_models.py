#!/usr/bin/env python3
"""登记 Langfuse 自定义模型价格（默认 deepseek-flash / deepseek-v4-pro），让成本推断生效。

为什么需要：Langfuse 的成本是**摄入时**按模型定义算出来的。模型没登记、或 matchPattern
不命中时，usage 照常入库，但 totalCost 恒为 0，Cost Dashboard 全部为空（2026-12-09 真实故障）。
成本不回溯：补登记只对之后的数据生效，历史成本见同目录 backfill_costs.sql。

价格口径（2026-12 官方页 https://api-docs.deepseek.com/zh-cn/quick_start/pricing/）：
  deepseek-flash   缓存命中 0.04 / 缓存未命中 2 / 输出 8   （元/百万 tokens，峰时）
  deepseek-v4-pro  缓存命中 0.30 / 缓存未命中 9 / 输出 27  （元/百万 tokens，峰时）
脚本登记**峰价**（Langfuse 不支持按时间段定价），所以看板是上界；实际约是上界的 64%。

关于货币：Langfuse 的 cost 字段没有币种概念，UI 固定用 "$" 渲染。本脚本按**人民币**入库
（数值即元），看板与 trace 上的 "$" 只是 Langfuse 的固定符号；若想改回美元口径，
用 --currency usd --usd-rate 7.1。

用法：
  python observability/tracing/ensure_models.py
  python observability/tracing/ensure_models.py --dry-run
  python observability/tracing/ensure_models.py --currency usd --usd-rate 7.1
  python observability/tracing/ensure_models.py --url http://127.0.0.1:3030

默认读同目录 .env 里所有 LANGFUSE_AUTH_* 变量：一个应用一个 Basic 头、对应一个 Langfuse
项目，脚本会对每个项目各登记一遍。进程环境里同名的 LANGFUSE_AUTH_* 也会被采用（便于 CI）。
价格变化时会「先删后建」（公共 API 无改价接口，DELETE /api/public/models/{id} 可用）。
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
PER_MILLION = 1_000_000

# 峰时官方价（$/1M tokens 与 元/1M tokens 两套官方价目，见
# https://api-docs.deepseek.com/quick_start/pricing/ 与 /zh-cn/ 同名页）。
# 谷时是峰时的一半，Langfuse 只能登记一个值，取峰价。
PEAK_PRICES = {
    "usd": {
        "deepseek-flash": {"input": 0.30, "input_cached_tokens": 0.006, "output": 1.20},
        "deepseek-v4-pro": {"input": 1.32, "input_cached_tokens": 0.044, "output": 3.96},
    },
    "cny": {
        "deepseek-flash": {"input": 2.0, "input_cached_tokens": 0.04, "output": 8.0},
        "deepseek-v4-pro": {"input": 9.0, "input_cached_tokens": 0.30, "output": 27.0},
    },
}


def models_for(currency: str) -> list[dict]:
    models = []
    for name, table in PEAK_PRICES[currency].items():
        prices = {key: value / PER_MILLION for key, value in table.items()}
        pattern = "(?i)^(deepseek/)?" + name.replace("-", r"\-") + "$"
        models.append(
            {
                "modelName": name,
                "matchPattern": pattern,
                "unit": "TOKENS",
                "pricingTiers": [
                    {
                        "name": "Standard",
                        "isDefault": True,
                        "priority": 0,
                        "conditions": [],
                        "prices": prices,
                    }
                ],
            }
        )
    return models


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


def request(url: str, auth: str, method: str, payload: dict | None = None) -> tuple[int, dict | str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Authorization": auth, "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except urllib.error.URLError as error:
        return 0, f"unreachable: {error.reason}"


def same_prices(existing: dict, wanted: dict) -> bool:
    tiers = existing.get("pricingTiers") or []
    if not tiers:
        return False
    have = tiers[0].get("prices") or {}
    for key, value in wanted.items():
        try:
            if abs(float(have.get(key, 0)) - value) > max(abs(value) * 1e-9, 1e-15):
                return False
        except (TypeError, ValueError):
            return False
    return True


def sync_model(base: str, auth: str, model: dict, dry_run: bool) -> str:
    status, listing = request(f"{base}/api/public/models?limit=100", auth, "GET")
    if status != 200:
        return f"FAILED list HTTP {status}: {str(listing)[:160]}"
    items = listing.get("data", listing) if isinstance(listing, dict) else listing
    existing = next(
        (m for m in items if m.get("modelName") == model["modelName"] and m.get("scope") == "PROJECT"),
        None,
    )
    if dry_run:
        action = "update" if existing else "create"
        return f"[dry-run] {model['modelName']}: would {action} {model['pricingTiers'][0]['prices']}"

    if existing and same_prices(existing, model["pricingTiers"][0]["prices"]):
        return f"[skipped] {model['modelName']}: prices unchanged"

    if existing:
        status, detail = request(f"{base}/api/public/models/{existing['id']}", auth, "DELETE")
        if status not in (200, 204):
            return f"FAILED delete HTTP {status}: {str(detail)[:160]}"

    status, detail = request(f"{base}/api/public/models", auth, "POST", model)
    if status in (200, 201):
        return f"[{'updated' if existing else 'created'}] {model['modelName']}: {detail.get('id')}"
    return f"FAILED create HTTP {status}: {str(detail)[:200]}"


def main() -> int:
    parser = argparse.ArgumentParser(description="登记 Langfuse 模型价格（幂等；价格变化时先删后建）")
    parser.add_argument("--url", default="http://127.0.0.1:3030", help="Langfuse 地址")
    parser.add_argument("--env-file", type=Path, default=ENV_FILE, help="默认读同目录 .env")
    parser.add_argument("--currency", choices=["usd", "cny"], default="usd", help="价目口径，默认 usd（与 Langfuse 的 $ 符号一致）")
    parser.add_argument("--dry-run", action="store_true", help="只打印将写入的模型")
    args = parser.parse_args()

    targets = auths(args.env_file)
    if not targets:
        print(f"没有在 {args.env_file} 或环境变量里找到 LANGFUSE_AUTH_*", file=sys.stderr)
        return 1

    models = models_for(args.currency)
    failures = 0
    for app, auth in targets:
        for model in models:
            line = sync_model(args.url.rstrip("/"), auth, model, args.dry_run)
            print(f"{app}: {line}")
            if line.startswith("FAILED"):
                failures += 1

    if failures:
        print("提示：价格变化需先删后建（公共 API 无改价接口）；也可在 UI（Settings -> Models）手改。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
