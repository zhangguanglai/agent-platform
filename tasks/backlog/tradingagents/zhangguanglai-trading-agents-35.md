# 需求：[P1] 接入 Langfuse 观测：节点级 Trace、成本归因与日志双向关联（API Key 已具备）

- 来源：zhangguanglai/trading_agents#35 — https://github.com/zhangguanglai/trading_agents/issues/35
- 任务 ID：（未指定，需在 issue 里用 TASK-xxxx 补齐）
- 提出者：zhangguanglai
- 标签：P1, observability, agent-task, agent:ready
- 进入时间：2026-12-08T09:14:04+00:00

## 目标

（未填写）

## 范围

（未填写）

## 验收标准

- [ ] 一次调研在 Langfuse 生成完整 trace，可展开到各 Agent 节点与辩论/返工循环
- [ ] 能回答"哪一步慢 / 贵 / 错"：节点级耗时、token、成本、错误可查询
- [ ] quick / deep 双模型成本分开归因，按 job_id 聚合
- [ ] trace 与 job_id / SSE 事件 / `eval_results` 日志双向跳转
- [ ] 至少一组 Prompt 改动前后基线对比记录（可与 #43 协同）
- [ ] 无 Key 或网络异常时主链路不中断
- [ ] 密钥不出现在代码、日志、Issue 或版本库历史中
- [ ] 一次真实调研的 trace 出现在 Langfuse `trading-agents` 项目（不是 `chip-deep`），且 Agent 节点可完整展开

## 风险与回滚

（未填写）

<details><summary>原始 issue 正文</summary>

> **更新（2026-12-08）**：trace 上报路径与凭证口径已按平台侧 [agent-platform#47](https://github.com/zhangguanglai/agent-platform/issues/47) 对齐——必须经 OTEL Collector 分流，禁止直连。详见「实施要点」第 1–2 条与「依赖 / 关联」。

## 问题陈述
当前链路追踪依赖 SSE 事件 + `eval_results/` JSON 日志 + 前端自研时间线，尚未接入 Langfuse / LangSmith（源码中无 `langfuse` 依赖与 Callback 注入）。结果是：一次调研跑完后，无法回答"哪一步慢 / 贵 / 错"，改 Prompt 没有基线，排障靠猜。这正是路线图所指的"先观测后编排"反例。

**API Key 已具备**，本 Issue 不阻塞于凭据申请。

## 用户价值 / 目标
1. 研发：15 个 Agent + 多空辩论 + 风控返工的每个节点，耗时、token、成本、错误可下钻。
2. 产品：研报结论可追溯到具体节点与 Prompt 版本。
3. 迭代：Prompt / 模型改动前后有量化基线，而不是凭感觉。

## 范围
- **In scope**：Langfuse SDK 依赖与配置；CallbackHandler 注入 LangGraph；节点级 trace 与 LLM 调用埋点；`job_id` / SSE / `eval_results` 双向关联；Score 接口预留；无 Key 时的降级。
- **Out of scope**：评测数据集构建（见 #43）；把 Trace 当作业务恢复状态（见 #33）；用户侧可视化改造（见 #38）。

## 实施要点（给工程小队）
1. 新增 `langfuse` 依赖；凭证沿用平台注入的配置，与 [agent-platform#47](https://github.com/zhangguanglai/agent-platform/issues/47) 的两个 Langfuse 项目 Basic Auth 对齐，统一从 `.env` / 密钥管理读取。**禁止**自行维护另一套 `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` 直连配置；**禁止**把 Key 写入代码、配置文件、日志或 Issue。
2. **上报路径硬约束**：trace 必须经平台 OTEL Collector 上报，`OTEL_EXPORTER_OTLP_ENDPOINT=http://agentteams-otel-collector:4318`；`service.name` 必须沿用平台注入的 tradingagents worker identity（匹配 `^agentteams-worker-tradingagents-.*`）。**禁止**自行 `Langfuse()` 直连 Langfuse HOST——否则 trace 绕过分流、落入 `chip-deep` 默认项目，使平台 #47 失效。
3. 在 `tradingagents/graph/trading_graph.py` 的调用点注入 callback，确保覆盖分析师团队（Market / Social / News / Fundamentals / Macro / Smart Money / Volume Price）、Bull⇄Bear 辩论、Research Manager、Trader、三方风控与 Risk Judge 返工；`langgraph.prebuilt.ToolNode` 的工具调用也应可见。
4. Trace 命名与元数据：`name=job_id`，metadata 携带 symbol、分析窗口、quick/deep 模型标识、provider；每次 LLM 调用自动记录 token 与成本，双模型策略分开归因。
5. 业务日志与 Trace 双向关联：SSE 事件与 `eval_results/*.json` 写入 trace_id / observation_id；前端时间线提供跳转入口（前端改动可与 #38 合并）。
6. 预留 Score 写入接口，供 #43 的评分回流使用。
7. 降级：Key 缺失或 Langfuse / Collector 不可达时，主链路不受影响，仅打印告警。

## 验收标准
- [ ] 一次调研在 Langfuse 生成完整 trace，可展开到各 Agent 节点与辩论/返工循环
- [ ] 能回答"哪一步慢 / 贵 / 错"：节点级耗时、token、成本、错误可查询
- [ ] quick / deep 双模型成本分开归因，按 job_id 聚合
- [ ] trace 与 job_id / SSE 事件 / `eval_results` 日志双向跳转
- [ ] 至少一组 Prompt 改动前后基线对比记录（可与 #43 协同）
- [ ] 无 Key 或网络异常时主链路不中断
- [ ] 密钥不出现在代码、日志、Issue 或版本库历史中
- [ ] 一次真实调研的 trace 出现在 Langfuse `trading-agents` 项目（不是 `chip-deep`），且 Agent 节点可完整展开

## 依赖 / 关联
依赖 #32 / #33 提供稳定的 job_id 与恢复语义；是 #36 成本归因、#40 计费、#43 评分回流的前置。

**平台侧前置**：本 Issue 的 trace 分流依赖 [agent-platform#47](https://github.com/zhangguanglai/agent-platform/issues/47) 的 OTEL Collector（其 [PR #46](https://github.com/zhangguanglai/agent-platform/pull/46) 正在实施）；必须先确认 Collector 就绪并拿到 `service.name` 注入方式，再启动本 Issue 的埋点实现。**顺序要求**：先合平台 #47，再派发本 Issue；不要先做多租户再补观测，否则问题会变成无法归因的投诉。

---
**协作说明**：本 Issue 由产品侧按《TradingAgents-AShare 研发分析与迭代路线图》（2026-12-08）拆解，供 Agent 研发工程小队直接排期实施。验收标准（Acceptance Criteria）即 Definition of Done，逐条勾选后方可关闭。如实施中发现与源码现状冲突，请在本 Issue 下留言澄清，不要自行扩大范围。

</details>

## 边界

- 只写 `ai/<task-id>-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
