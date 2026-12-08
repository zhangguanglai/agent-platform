# platform: 两个应用各自独立的 Langfuse 项目（trace 分流）

## 目标

平台有两个小队（chipdeep / tradingagents），但 Controller 的 observability 配置是全局单例，
所有 Worker 的 trace 只能落进一个 Langfuse 项目（`chip-deep`），两个应用的链路数据混在一起，
查询、留存与权限都无法按应用区分。希望每个应用有自己的 Langfuse 项目，同时 Worker 侧仍共用
一套平台配置。

## 范围

- `observability/tracing/docker-compose.yml`：新增 `otel-collector`（contrib 0.131.0），
  别名 `agentteams-otel-collector`，只暴露容器网络与 `127.0.0.1:4318`。
- `observability/tracing/otel-config.yaml`：`routing` connector 按 `service.name`
  （`agentteams-worker-<name>`）分流；`^agentteams-worker-tradingagents-.*` 走 `trading-agents`
  项目，其余走 `chip-deep`；两个项目的 Basic Auth 从 `.env` 注入，不写入仓库。
- `observability/tracing/README.md`：「两个应用、两个 Langfuse 项目」章节（做法、生效方式、
  验证命令、已知限制）。
- `observability/tracing/.env.example`：变量模板（不含任何 Key）。
- `HANDOFF.md` §6.1 第 37 条：实测记录。

## 验收标准

- AC-1：`docker compose --env-file .env ps` 中 `otel-collector` 运行，健康检查 `127.0.0.1:13133` ready。
- AC-2：11 个 Worker 的 `OTEL_EXPORTER_OTLP_ENDPOINT` 均为 `http://agentteams-otel-collector:4318`。
- AC-3：chipdeep Worker 的 turn 只出现在 `chip-deep` 项目；tradingagents Worker 的 turn 只出现在
  `trading-agents` 项目（用 `chat_probe.py` 各发一条探测，按时间戳比对）。
- AC-4：仓库内不含任何 Langfuse Key；`.env` 仍被忽略。
- AC-5：`render.py --check` / `build_skills.py --check` / `selftest.py` / `smoke.py --offline` 全 PASS。

## 风险与回滚

Collector 是 trace 链路上的新增单点：它若挂掉，两个项目都收不到新 trace（不影响任务执行）。
回滚：`docker compose stop otel-collector`，把 Controller 的 `collectorEndpoint` 改回
`http://agentteams-langfuse-web:3000/api/public/otel` 并重新 `apply` + `sleep/wake` 即可恢复单项目。
