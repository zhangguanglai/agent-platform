# Langfuse 可观测性审计报告

> 审计时间：2026-12-10  
> 审计人：AI 架构师（lead agent）  
> 数据来源：Langfuse API 实时查询（health OK，v4.94.0）+ 配置仓静态审计  
> 关联 Issue：#48（Langfuse 配置完整性）、#49（trace 数据完整性）、#50（洞察与优化）

---

## 执行摘要

当前 Langfuse 定位是**研发级、单机、单 Collector 的可用观测**，距生产级可观测平台仍有显著差距。

| 维度 | 评分 | 关键结论 |
|:--|:--|:--|
| 配置实施完整性 | 65/100 | 采集与成本字段好；可靠性、路由归因、数据模型、告警是缺口 |
| Trace 数据完整性 | 70/100 | turn/model/tool 覆盖好；任务、版本、质量、端到端层不完整 |
| 可观测价值 | 60/100 | 能回答"哪一步慢/贵/错"；难回答"哪个任务/版本/应用" |

**三个最关键问题**：
1. **观测链路无持久队列、单 Collector、无自动告警**——Langfuse/Collector 故障时 trace 可能丢；
2. **28 条 tradingagents trace 落在 chipdeep 项目**（约 53% 的 TA 成本记错项目）；
3. **90/212 条 trace 无名称、0 scores/0 datasets、无 release/version**——"能看单步，难答任务/版本/质量"。

---

## 1. 配置实施完整性（65/100）

### 1.1 采集覆盖（8/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| Worker 覆盖 | 2 应用、11 Worker 配置；8 个有 trace（chipdeep 5/5，TA 3/6） | ⚠️ 3 个 TA 开发 Worker 无数据 |
| 观测层级 | turn/model/tool 三层；抽样 100 条 generation 的 usage/cost/input/output 全部有值 | ✅ 好 |
| 字段完整性 | trace `totalCost` 212/212 有值；generation `usage/cost/content` 抽样 100/100 | ✅ 好 |

### 1.2 项目路由（6/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| 路由机制 | Collector 按 `service.name` 正则 `^agentteams-worker-tradingagents-.*` 分流 | ✅ 机制正确 |
| 历史错账 | 12-08 07:13 前 28 条 TA trace 落在 chipdeep（$0.3618，53% TA 成本） | ❌ 路由规则部署前未覆盖旧数据 |
| 默认项目 | 未匹配默认 chipdeep；新增应用命名不匹配会错进 chipdeep | ⚠️ 风险仍在 |
| Dashboard | 追踪页只查 chipdeep；TA 需手工切 Langfuse UI | ⚠️ 体验割裂 |

### 1.3 存储与生命周期（6/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| 持久化 | Langfuse v4、ClickHouse/Postgres/Redis/MinIO 数据卷持久化 | ✅ 好 |
| v4 迁移 | dual write 模式；`x-langfuse-ingestion-version: 4` 头已配 | ✅ 好 |
| 生命周期 | 未见 TTL、自动备份、恢复演练 | ❌ 磁盘膨胀风险 |
| 回填 | `LANGFUSE_BACKGROUND_MIGRATION_V4_ENABLE_HISTORIC_BACKFILL=false` | ⚠️ 预期内，但需监控 |

### 1.4 可靠性（4/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| Collector 持久化 | 单 Collector；无 `memory_limiter`、无持久化发送队列 | ❌ 故障时 trace 丢 |
| 健康检查 | Collector 有 health_check 扩展，但无告警绑定 | ⚠️ 有检查无通知 |
| 平台耦合 | 观测栈独立 compose，未随平台自启，未与平台健康检查绑定 | ❌ 重启后需手动拉起 |
| 单点 | 单 Collector、单 Langfuse web/worker | ❌ 无 HA |

### 1.5 安全与隐私（5/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| 网络隔离 | OTLP 4318 仅绑 127.0.0.1 | ✅ 好 |
| TLS/鉴权 | 无 TLS、无鉴权（本地环境可接受） | ⚠️ 生产需补 |
| 内容脱敏 | `capture_content=true`；无 redaction 处理器 | ❌ 敏感信息风险 |
| 凭据管理 | Worker 共用 chipdeep key，由 Collector 覆写；TA 只有预生成 Basic header | ⚠️ 非最优 |

### 1.6 数据模型与归因（4/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| trace 命名 | 90/212 空名（42%）；有命名的为 `<worker> / turn` | ❌ 无法按名称筛选 |
| 任务关联 | 31 个 task 靠 `main_task:*` tag；无独立任务级 trace | ❌ 聚合困难 |
| 版本归因 | 0/212 有 `release/version`；14 个 Worker 名（改名前后混存） | ❌ 无法版本对比 |
| session | 210/212 有 sessionId，但基本一 trace 一个 | ⚠️ 不能按任务聚合 |
| externalId | 0/212 | ❌ 无法关联任务/PR/commit |

### 1.7 运维与告警（4/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| 自动告警 | 无自动告警/SLO | ❌ 靠人工 |
| smoke 测试 | `scripts/smoke.py` 定时跑，人工判读 | ⚠️ 半自动 |
| 文档一致性 | observability/README 写"直连/无 Collector"，tracing/README 写"经 Collector" | ❌ 文档矛盾 |
| IaC | 第二项目/Key 手工创建，不在 compose init | ❌ 不可复现 |

### 1.8 成本治理（6/10）

| 项 | 现状 | 判断 |
|:--|:--|:--|
| 成本计算 | cost 按模型单价自动折算；trace totalCost = generation cost 之和 | ✅ 准确 |
| 预算/阈值 | 无预算、无阈值告警 | ❌ 不可控 |
| 按任务成本 | 有 `main_task` tag 可聚合，但无独立任务成本视图 | ⚠️ 需手工 |

---

## 2. Trace 数据完整性（70/100）

### 2.1 覆盖量

| 项目 | Trace | Generation | Tool | Span | 关键发现 |
|:--|:--|:--|:--|:--|:--|
| chipdeep | 213（实取 212） | 2011 | 2523 | 735 | 含 2 条探针 trace；90 条空名 |
| tradingagents | 16（实取 15） | 261 | 346 | 20 | 仅 3 个角色有 trace |

**Worker 覆盖**：
- chipdeep：5/5 有 trace（chipdeep-lead, chipdeep-repo-analyst, chipdeep-python-dev, chipdeep-verifier, chipdeep-code-reviewer）
- tradingagents：3/6 有 trace（tradingagents-lead, tradingagents-verifier, tradingagents-code-reviewer）
- **缺失**：tradingagents-backend-dev, tradingagents-research-dev, tradingagents-frontend-dev

### 2.2 字段完整性

| 字段 | 覆盖 | 判断 |
|:--|:--|:--|
| generation `usage/cost/input/output` | 抽样 100/100 有值 | ✅ 好 |
| trace `totalCost` | 212/212 有值；与 generation 求和一致 | ✅ 好 |
| trace `input/output` | 0/212 | ❌ 内容只在 observation 层 |
| `release/version` | 0/212 | ❌ 无法按版本对比 |
| `environment` | 全部 `default` | ⚠️ 无环境区分 |
| `externalId` | 0/212 | ❌ 无法关联任务/PR/commit |
| `userId` | 210/212，值是 Worker 名 | ⚠️ 不是人 |
| `sessionId` | 210/212，基本一 trace 一个 | ⚠️ 不能按任务聚合 |
| `scores/datasets` | 0 / 0 | ❌ 无质量信号 |
| `TTFT/promptName` | 0 / 0 | ❌ 无首 token 延迟、无 prompt 版本 |

### 2.3 错误分布

| 类型 | 数量 | 时间分布 | 关键发现 |
|:--|:--|:--|:--|
| generation ERROR | 91 | 全部集中在 12-07 01:57–08:46 | `NativeModelError`，16 条 trace，像一次故障风暴 |
| tool ERROR | 70 | 12-05–12-09 分散 | 30 条 trace，Top：MCP task 契约 25×、消息准入 13×、unknown tool 11× |

**错误 trace 成本**：46 条 union trace，成本 $0.5063，占 chipdeep 总成本 23%——错误/重试是主要成本杠杆。

### 2.4 延迟分布

| 项目 | p50 | p95 | p99 | max | 平均 observations/trace |
|:--|:--|:--|:--|:--|:--|
| chipdeep | 27.3s | 491.3s | 797.2s | 3357.5s | 25.4 |
| tradingagents | 28.3s | 1162.6s | 1162.6s | 3184.3s | 42.7 |

**洞察**：长尾明显；平均每 trace 25–43 个 observation，工具调用多、turn 深；长任务主要成本是"多轮 + 多工具 + 重试"。

---

## 3. 基于 Trace 的洞察

### 3.1 成本不是主要矛盾，错误和长尾才是

- chipdeep 总成本约 $2.20，TA 约 $0.32；按应用归因后 TA 总成本约 $0.68（其中 $0.36 曾记在 chipdeep）。
- 单 trace 平均成本约 $0.010（chip）/ $0.021（TA）；抽样单 generation 约 $0.0011–0.0013。
- cached token 占 94%–96%，output 仅 564–658 token；**成本主要来自 output 和未缓存 input**。
- **23% 的成本落在有错误 observation 的 46 条 trace 上**。

### 3.2 延迟长尾需要治理

- p50 约 27–28 秒，但 p95 达 491–1163 秒，最大 3357 秒（约 56 分钟）。
- 需要 p95/p99 SLO、超时/取消、工具并行、checkpoint/resume。

### 3.3 错误集中且可分类

- generation error：91 次全部 `NativeModelError`，集中在 12-07 01:57–08:46，像一次故障/重试风暴。
- tool error Top 3：
  1. `Cannot read properties of undefined (reading 'ok')`（25×，MCP task 契约）
  2. `Message is not admitted for normal inference or tools`（13×，准入控制）
  3. `unknown tool "bash"/"glob"`（11×，工具注册/技能不匹配）

### 3.4 路由与版本归因失真

- 28 条 TA trace、$0.3618 落在 chipdeep，直到 12-08 07:13 才切到 TA 项目。
- 路由依赖 `service.name` 前缀；旧名 `ta-lead` 不匹配，默认落到 chipdeep。
- 14 个 Worker 名、120 条旧名 trace、无 `release/version`，导致"改名前/改名后"无法直接对比。

### 3.5 数据模型是"单步可查、任务难聚合"

- 90 条空名 trace、31 个 task 仅靠 tag、session 按 turn 切分、无 task 根 trace、无 scores/datasets。
- 正向看：抽样 generation 的 token/cost/content 完整，metadata 有 room/team/event/turn/session，trace totalCost 与 generation 求和一致；这套底座已经能支撑排障。

---

## 4. 必要的进一步优化项

| 优先级 | 动作 | 解决什么 | 验收标准 |
|:--|:--|:--|:--|
| **P0** | Collector 加持久化发送队列 + `memory_limiter` + 明确 retry/backoff；Collector/Langfuse 健康检查与告警 | 防 trace 丢失、防 OOM | 重启 Langfuse 后队列可回放；导出失败有告警 |
| **P0** | 增加 `agentplatform.app/team/task_id/version` 资源属性；路由改为按 app 显式映射，未知 app fail closed；迁移/标记 28 条历史 TA trace；按应用分 key | 防错账、防新应用默认进 chipdeep | 跨项目 trace = 0；项目成本对账误差 <1% |
| **P0** | Trace 命名规范化：`<worker> / turn`、`task / <task_id>`、`node / <node_id>`；补 `externalId`、task/session ID | 解决 90 条空名、任务无法聚合 | 空名 trace = 0；任一 task 可一键拉出全部节点 |
| **P0** | 错误 taxonomy：`error.type/code`、`retry.count`、`tool.name/status`；修 Top 3 工具错误；错误率告警 | 降低 23% 错误成本、缩短排障 | 错误分类覆盖 100%；错误 trace 成本占比降到 <10% |
| **P0** | 覆盖 3 个 TA 开发 Worker；每日 canary 检查 11/11 有 trace；探针隔离；核对 count 差 1 | 解决"配置 11、实到 8" | 24h 内 11/11 有 trace；探针不进入业务项目 |
| **P1** | 增加 scores/datasets：验收通过、返工次数、人工评审、任务成功；prompt/skill 版本 | 从"看调用"升级到"看质量" | 每个 task 有 success/acceptance score；可做 A/B |
| **P1** | 补 logs/metrics：OTel logs 或 Loki/ELK、Prometheus/Grafana；日志带 trace_id；SLO 看板 | 解决 trace 看不到进程/环境/资源 | 5 分钟内回答"卡在哪、谁、证据、token" |
| **P1** | 成本/延迟治理：按 app/task/model 预算与告警；output cap；简单任务模型路由；TTFT；工具并行/超时 | 降错误成本与 p95 | 单任务成本可解释；p95 有 SLO |
| **P1** | 生命周期/安全：TTL、备份恢复演练、redaction、OTLP TLS/鉴权、Collector HA、tail sampling、v4 回填验证 | 防磁盘膨胀/泄露/单点 | 30/90 天保留；恢复演练通过；敏感字段脱敏 |
| **P1** | 可复现：第二项目/Key 的 IaC；文档单一事实源；路由/命名回归测试 | 防手工漂移 | 新应用按 runbook 一次接入；文档与配置一致 |
| **P2** | 实验体系：prompt 版本、A/B、dataset 回归、多租户限流/成本分摊 | 持续优化 Agent 应用 | 改动有对照指标，不靠感觉 |

**如果只做三件事**：
1. **防丢**：Collector 持久队列 + 健康告警；
2. **防错账**：`agentplatform.app` 显式路由 + 历史 28 条迁移；
3. **防不可归因**：trace 非空命名 + `version/task_id/externalId` + 11/11 覆盖 canary。

---

## 5. 实施计划

### Phase 1：P0 配置优化（本次实施）

- [ ] 更新 `otel-config.yaml`：加 `memory_limiter`、持久化队列、按 app 路由
- [ ] 更新 `docker-compose.yml`：Collector 数据卷、环境变量、健康检查
- [ ] 创建 `scripts/langfuse_audit.py`：每日自动审计 trace 完整性
- [ ] 更新文档：统一 observability/README 与 tracing/README 的口径

### Phase 2：P0 数据修复（下次迭代）

- [ ] 迁移 28 条历史 TA trace 到正确项目（Langfuse 内部迁移或标记）
- [ ] 补 3 个 TA 开发 Worker 的 trace 覆盖（确认是未执行任务还是未接入）
- [ ] 建立 trace 命名规范并回填历史空名 trace

### Phase 3：P1 能力补齐（后续规划）

- [ ] scores/datasets 质量信号
- [ ] logs/metrics 补齐
- [ ] 成本/延迟 SLO 与告警
- [ ] 安全加固与生命周期管理

---

*本报告为 AI 架构师自动审计生成，数据基于 2026-12-10 10:00 左右的 Langfuse API 查询快照。*

---

## 6. 2026-12-11 复核：链路断流的发现与修复

**发现**：上述 Phase 1 的改动（PR #75 引入）把 Collector 配置改坏了，12-10 15:59 起
**全平台 trace 断流**：`filter/unknown` 使用 `traces.exclude`（0.131.0 不支持）导致
Collector 崩溃重启 147 次；即使修好 unmarshal，鉴权头改成 `X-Langfuse-Public-Key` 也会 401
（Langfuse OTLP 只认 `Authorization: Basic`）。Controller 是 `mode=collector`，Collector 是
唯一出口 → 两个项目同时归零。

**已修复（2026-12-11）**：

| 项 | 修复 | 验证 |
|:--|:--|:--|
| Collector 启动 | 去掉无效 `filter/unknown`/`attributes/app`；显式白名单路由 + `traces/quarantine` | `docker ps` Up、`/health` 200 |
| 鉴权 | 回到 `Authorization: Basic <base64(pk:sk)>`（`LANGFUSE_AUTH_*` 原样注入） | 两项目各收到一条真实 turn |
| 队列持久化 | `create_directory` + root 运行，队列目录可写 | 重启后队列保留 |
| 健康可见 | 发布 `127.0.0.1:13133` | `curl` 返回 available |
| 回归防线 | 新增只读审计 `scripts/langfuse_audit.py`（`--strict` 非零退出） | 本地跑通 |

**当前数据面仍缺（优先级不变）**：trace 空名 5 条（历史）、`externalId`/`version` 覆盖 0、
TA 3 个开发 Worker 无 trace、28 条历史 TA 错账 trace 未迁移、无 scores/datasets、无预算告警。
这些需要 Controller/DSH 注入属性（`task_id`/`version`/`externalId`）与业务侧评分回写，
列为下一轮 P0/P1。

## 7. 差距与实施规划（2026-12-11 晚复核）

### 7.1 目标 vs 现状

| 能力 | 目标 | 证据 | 判定 |
|:--|:--|:--|:--|
| 多项目隔离 | 每应用一个 Langfuse 项目，互不串 | 路由白名单 + `traces/quarantine`；两个 Lead 的真实 turn 各落对项目（04:08/04:09Z） | ✅ |
| 鉴权 | Collector → Langfuse 稳定 | `Authorization: Basic <b64>`；X-Langfuse-* 401 已排除；Collector Up | ✅ |
| token / 成本归因 | 精确到模型与工具调用 | observation 级 `GENERATION` 带 `gen_ai.request.model=deepseek-flash`、usage、`calculatedTotalCost`；`TOOL` 级 `bash`/`write`/`read` 独立 span | ✅ |
| 平台 / 环境维度 | 可按平台版本与环境过滤 | 本次补 `langfuse.release` / `langfuse.environment`（PR #91），探针验证通过 | ✅ |
| 三面排障 | trace + 日志 + 业务证据 | trace 含 session/turn/room/team 元数据；Collector 有 quarantine debug；**业务证据（任务房间、证据文件）与 trace 没有直连** | ⚠️ 部分 |
| 版本 / 外部 ID | 可按业务版本、任务号检索 | `version` 无来源；`externalId` 无 OTLP 映射（四种候选实测均 null） | ❌ 待上游 |

### 7.2 差距清单

P0（阻断）：无。链路已通，双项目有真实数据。

P1（影响可用性，需 Controller/DSH 或 SDK 侧）：
1. `version` 无来源 —— 业务仓版本（如 chip-deep 的 git describe）上不了 trace。
2. `externalId` 无 OTLP 映射 —— 无法用任务号 / PR 号反查 trace，只能靠 metadata 里的
   `agentteams.turn.id` 手工对照。
3. 失败 turn 的可观测性未定义 —— 失败时 trace 是否完整、能否与任务状态机对上，没有断言。

P2（体验与治理）：
4. trace 级 `input`/`output` 为空（Langfuse v4 对 trace 级 IO 的设计变化，属预期）。
5. 28 条历史 TA 错账 trace、5 条空名 trace 未清理（历史数据，不影响新数据）。
6. `traces/quarantine` 只打本地日志，没有留存窗口，新应用/改名造成的错配只能当场发现。

### 7.3 下一步（三阶段）

**阶段一（本周，做完即可用）**
- 合 PR #91；`langfuse_audit.py --strict` 挂每日 schtasks（与 Worker token 轮换同批）。
- 在 Langfuse 建两个 dashboard：按 `release`/`environment` 过滤的「每日 token 与成本」、
  「各 Worker 最近 24h trace 数」（覆盖 `worker coverage` 缺口）。

**阶段二（下一轮，属性注入）**
- DSH 补丁：在 span 上加 `langfuse.version`（取业务仓版本，环境变量注入）与
  `langfuse.trace.metadata.task_id`（已有 `agentteams.turn.id`，复制即可）。
- `externalId`：等上游支持 OTLP 映射，或在 SDK 侧写；期间用 metadata 关联。
- `traces/quarantine` 改成 `file` exporter 保留 7 天，便于事后追查错配。

**阶段三（平台化）**
- trace ↔ 任务 ↔ PR 交叉链接：打开任务看板能从 task 跳到 trace，反之亦然。
- 失败 turn 的 trace 断言进 `smoke_task.py`（失败场景也必须有完整 trace 与终态）。

### 7.4 验收口径

- `langfuse_audit.py --hours 24`：Collector UP、两项目 `leak=0`、`no-rel` 仅剩历史 trace。
- 任一 Worker 跑一个真实任务后，其 trace 的 `release`/`environment` 非空、`sessionId` 与
  任务房间一致、observation 里 generation 有 model/usage/cost。
- `render.py --check` + `pr-guard` + `static` 全绿。
