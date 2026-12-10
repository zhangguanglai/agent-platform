# Runbook：Team 级 token 配额

适用：`profiles/<app>/profile.yaml` 的 `spec.tenancy.quota` 与
`scripts/team_quota.py` / `scripts/intake.py --quota-mode`。

## 口径

- 单位：Team（`<app>-squad`），不是 Worker、不是 consumer。
- 窗口：滚动 24 小时（ClickHouse `now() - INTERVAL 24 HOUR`）。
- 用量：Langfuse ClickHouse `observations.usage_details['total']`，按 trace 的
  `team:<name>` 标签归属。
- 阈值：`tokens` 为硬上限；达到 `warnRatio`（默认 0.8）为 WARN，超过为 OVER。

## 日常检查

```powershell
# 只看当前状态（读 ClickHouse）
python scripts/team_quota.py

# 机器可读
python scripts/team_quota.py --json

# 只看一个 Team
python scripts/team_quota.py --team chipdeep-squad

# 无 Docker / CI：用 fixture
python scripts/team_quota.py --usage-file scripts/fixtures/quota-usage-over.json
```

退出码：`0` 未触发；`1` 触发（默认 OVER）；`2` 数据源/配置错误。

## 派发闸门

```powershell
# 默认：只告警
python scripts/intake.py --pull

# 超额即不派发（issue 保持 queued，note 写明原因）
python scripts/intake.py --pull --apply --quota-mode block

# 临时绕过（例如 ClickHouse 故障且已人工确认）
python scripts/intake.py --pull --apply --quota-mode off
```

`block` 是 fail-closed：ClickHouse 查不到用量也会拒绝派发。这是为了避免
“查不到就当没超”的静默放行。

演练时可临时覆盖用量（**只用于验证闸门，生产不要设置**）：

```powershell
$env:TEAM_QUOTA_USAGE_FILE = 'scripts/fixtures/quota-usage-over.json'
python scripts/intake.py --pull --quota-mode block
Remove-Item Env:\TEAM_QUOTA_USAGE_FILE
```

## 调整配额

1. 改 `profiles/<app>/profile.yaml` 的 `tenancy.quota.tokens`；
2. `python scripts/render.py --check`；
3. 走 `ai/**` 分支 + PR，人工合并（不自动发布）。

调整依据：看近 7 日峰值和业务计划，至少留 1.5 倍余量。当前基线
（2026-12-10）：chipdeep 峰值约 33.15M/日，tradingagents 约 26.14M/日。

## 数据源核对

```powershell
docker exec agentteams-tracing-clickhouse-1 clickhouse-client -q "
SELECT toDate(o.start_time) AS d, tag AS team, sum(o.usage_details['total']) AS tokens
FROM observations o INNER JOIN traces t ON t.id = o.trace_id
ARRAY JOIN t.tags AS tag
WHERE tag LIKE 'team:%' AND o.start_time > now() - INTERVAL 7 DAY
GROUP BY d, tag ORDER BY d DESC, tokens DESC"
```

若某 Team 长期为 0，先查标签覆盖率：

```powershell
docker exec agentteams-tracing-clickhouse-1 clickhouse-client -q "
SELECT countIf(has(tags, 'team:chipdeep-squad')), count()
FROM traces WHERE timestamp > now() - INTERVAL 1 DAY"
```

## 已知限制与故障处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 用量明显偏低 | Worker 未打 `team:` 标签，或 trace 未导出 | 查 OTel collector 与 Worker env；修复前不要依赖配额 |
| `block` 全部拒绝 | ClickHouse/容器不可用 | `docker ps` 查 tracing 栈；紧急时 `--quota-mode off` 并记录原因 |
| 刚过 0 点仍显示昨天用量 | 滚动 24h，不是自然日 | 设计如此；看 `--json` 的 `windowHours` |
| 超额但任务仍在跑 | 闸门只拦新派发 | 这是已知边界；P2 的 per-Worker 硬限流补齐 |

## 回滚

- 运行侧：`--quota-mode off`；
- 配置侧：提高 `tokens` 或删掉 `tenancy.quota`（会触发 render 失败，需同时回退校验）；
- 本功能不改 controller/Higress，无数据迁移。
