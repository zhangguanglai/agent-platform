# Langfuse ↔ OTel 属性映射（DSH Worker → Collector → Langfuse v4）

这篇回答一个问题：**Langfuse 页面上的每个字段，数据是从哪来的；哪些字段平台补不了。**

链路：`DSH Worker`（打 `agentteams.*` 与 `gen_ai.*` 属性）→ `otel-collector`（本目录，
补 `langfuse.*` 缺省值、按 `service.name` 分流）→ Langfuse v4 `/api/public/otel`。

Langfuse 侧只认 `langfuse.*` 命名空间（官方映射表：
<https://langfuse.com/integrations/native/opentelemetry>）。字段缺失时先查这里，再看是不是
上游根本没发。

## 映射表

| Langfuse 字段 | 需要的 OTel 属性 | 当前来源 | 状态 |
|---|---|---|---|
| trace `name` | span 名 / `langfuse.trace.name` | DSH（`<worker> / turn`） | ✅ |
| `userId` | `langfuse.user.id` / `user.id` | DSH `agentteams.worker.name` | ✅ |
| `sessionId` | `langfuse.session.id` / `session.id` | DSH `agentteams.session.id` | ✅ |
| `tags` | `langfuse.trace.tags` | DSH（`team:*`、`room:*`、`main_task:*`） | ✅ |
| `release` | `langfuse.release` | **Collector** `transform/lf_defaults` ← `PLATFORM_RELEASE` | ✅ 2026-12-11 |
| `environment` | `langfuse.environment` | **Collector** ← `TRACING_ENVIRONMENT` | ✅ 2026-12-11 |
| `metadata` | `langfuse.trace.metadata.*`，或任意 span 属性 | DSH `agentteams.*` | ✅ |
| observation 类型 | `langfuse.observation.type` | DSH | ✅ generation / tool / span |
| 模型 / usage / 成本 | `gen_ai.request.model`、`gen_ai.usage.*` | DSH | ✅ 按 observation 计入 |
| `version` | `langfuse.version` | 无 | ❌ 需 Controller/DSH 注入 |
| `externalId` | 无标准映射 | 无 | ❌ 见下 |
| trace 级 `input`/`output` | — | DSH 只写在 observation 上 | ⚠️ v4 对 trace 级 IO 有设计变化，属预期 |

## 三条实测结论（别再重复踩）

1. **`externalId` 不能用 OTLP 属性设**。2026-12-11 在真实 Collector 上试了
   `langfuse.trace.external-id`、`langfuse.external.id`、`external.id`、
   `langfuse.trace.externalid` 四种候选，四个 trace 的 `externalId` 全部为 `null`。
   Langfuse 的 OTLP 映射表里也没有该字段 → 只能走 SDK 侧（`trace_id` 之外的外部 ID）或等上游支持。
2. **只打到 root span 不够**。`release`/`tags`/`user.id` 这类 trace 级字段要能按 observation
   过滤，就必须出现在**每个 span** 上；DSH 目前是逐个 span 打的，这点是对的。Collector 的
   `transform` 也按 span 处理，所以补出来的值天然铺满。
3. **`X-Langfuse-Public-Key` 不是鉴权**。`/api/public/otel` 只认
   `Authorization: Basic <base64(pk:sk)>`；官方文档写的 `Authorization=Bearer sk-lf-…`
   也可以，但两套头混用会 401。详见本目录 README「2026-12-11 排障」。

## 怎么加新字段

- **平台级、所有应用一样**（如 `release`、`environment`）：加在
  `observability/tracing/otel-config.yaml` 的 `transform/lf_defaults`，用
  `set(...) where attributes["langfuse.x"] == nil` 保持「上游优先」。
- **跟业务/任务相关**（如 `version` = 业务仓版本、`externalId` = 任务号）：DSH 侧本来就有
  `agentteams.turn.id` / `agentteams.coordination.id` 等属性，但 Langfuse 不认自定义名，
  所以要么在 Collector 里映射（`set(attributes["langfuse.version"], attributes["agentteams.x"])`），
  要么改 DSH 直接发 `langfuse.*`。前者只改配置、可回滚，优先；后者要打补丁重建 Worker 镜像。
- 改完必须验证：`python scripts/langfuse_audit.py --hours 1` 的 `no-rel` 列应下降，
  并且页面筛选 `release`/`environment` 能命中。

## 关联

- `docs/langfuse-audit-2026-12-10.md`：平台观测现状审计（评分、P0/P1、三阶段计划）。
- `observability/tracing/README.md`：部署与排障手册。
- issue #88 / PR #89（断流修复）；issue #90 / PR #91（本文与 `release`/`environment` 补缺）。
