# ADR-0005：Team 级 token 配额与派发闸门

- 状态：已接受（2026-12-10）
- 相关：#82、AGENTS.md（一个应用 = 一个 Team / 一个 Gateway Consumer）、
  `docs/adr/0004-naming-standard.md`、`runbooks/team-quota.md`

## 背景

平台此前只有“每 Worker 一个 Higress consumer”的身份隔离，没有 Team 级消费上限：

- `tenancy.gatewayConsumer` 只是命名声明，`render.py` 校验后不生成运行态资源；
- 运行态 key-auth 生成的是 `worker-<name>`，`agt` v1.2.9 不支持 Team consumer；
- 网关没有 Redis，也没有 `ai-token-ratelimit`；
- `ai-statistics` 只记录 token，不聚合到 Team，也没有阈值动作。

结果是无法回答“这个 Team 今天用了多少、是否超额、超额后谁负责停”。

## 决策

1. **配额单位是 Team**，声明在 `profiles/<app>/profile.yaml` 的
   `spec.tenancy.quota`：

   ```yaml
   quota:
     window: 24h
     tokens: 50000000
     warnRatio: 0.8
   ```

   `render.py --check` 强制字段存在且合法；当前只支持滚动 24h。

2. **度量从 tracing 取**：Langfuse ClickHouse `traces.tags` 已带
   `team:<app>-squad`，按 `sum(observations.usage_details['total'])` 聚合。
   `scripts/team_quota.py` 负责查询与判定，支持 `--usage-file` 离线 fixture。

3. **执行点在 intake 派发闸门**，不在网关：

   - `--quota-mode warn`（默认）：打印 `WARN/OVER`，不阻断；
   - `--quota-mode block`：`OVER` 或数据不可用时跳过派发（fail-closed），
     issue 保持 queued 并写 note；
   - `--quota-mode off`：完全绕过。

4. **分阶段补齐网关硬限流**：

   - P1（本 ADR）：声明 + 统计 + 派发闸门；
   - P2：给网关 Redis，启用 `ai-token-ratelimit` 做 per-Worker 上限（安全网）；
     拆路由后做模型白名单；
   - P3：自定义 Wasm 插件按 consumer→Team 聚合，或推动上游支持 Team consumer。

## 为什么不直接用 Higress 限流

`ai-token-ratelimit.limit_by_per_consumer` 对每个 consumer 独立计数，
无法把同一 Team 的多个 Worker 聚合成一个桶；`global_threshold` 是路由级。
Worker 的 `AGENTTEAMS_AI_GATEWAY_URL` 又是全局唯一，无法按 Team 分流到不同路由。
在不 fork 上游的前提下，仓内闸门是唯一可落地的 Team 级执行点。

## 后果

- 超额时**不会**在请求层返回 429；只阻止“新任务派发”，已在跑的任务仍会消耗。
  这是粗粒度控制，必须配合 P2 的 per-Worker 硬上限。
- 配额依赖 tracing 标签；标签缺失会低估用量。runbook 要求每周核对覆盖率。
- ClickHouse 不可用时，`block` 模式会停止派发，需人工确认后临时 `off`。
- 初始阈值是基线建议（近 7 日峰值 × 1.5），应用 owner 需确认。

## 回滚

- 运行侧：`--quota-mode off` 立即恢复派发；
- 配置侧：调高 `tokens`，schema 与校验可保留；
- 不需要改 controller/Higress，也不涉及数据迁移。
