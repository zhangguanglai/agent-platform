# ADR-0001：四平面架构与配置面单一事实源

- 状态：Accepted
- 日期：2026-12-05
- 决策者：平台负责人（chipdeep-owner）
- 相关：`versions/platform.lock.yaml`、`profiles/`、`scripts/render.py`

## 背景

`chip-deep` 的 Agent 小队配置此前散落在业务仓 `docs/agent-squad/`（一份 245 行、混合 5 个
Worker + Team + Human 的资源清单 YAML）、`.agent/skills/src/`（技能源）和手工 `docker cp`
进 controller 的 `/root/worker-skills`。

由此产生四个具体问题：

1. **配置随业务仓漂移**：改一个小队参数要往业务仓提 PR，混淆了"业务变更"与"平台变更"。
2. **运行态不可复现**：controller 重建后 `/root/worker-skills` 丢失，没人知道当时到底部署了哪版技能。
3. **版本无锚点**：Manager 用 `:latest`，DSH 用 tag，升级靠人记；没有 N-1 回滚位。
4. **多应用无法隔离**：第二个应用（tradingagents）接入时，只能复制粘贴 YAML。

## 决策

采用**四平面**分层，配置面独立成仓（本仓 `AgentPlatform`）：

```text
配置面 AgentPlatform ──render/apply──▶ 控制面 AgentTeams ──派发──▶ 执行面 DSH Worker ──PR──▶ 业务面 chip-deep
```

四条可执行规则：

1. **一应用一 Profile**：应用差异只允许出现在 `profiles/<app>/`（YAML + 技能绑定 + 提示词），
   不得写进 `scripts/` 或上游代码。
2. **技能唯源在 `skills/src/`**：`skills/dist/*.zip` 是构建产物，`skills.lock.yaml` 记录 sha256；
   controller 的 `/root/worker-skills` 只是**部署副本**，可从本仓重建。
3. **镜像只锁 digest**：`versions/platform.lock.yaml` 记录四个平面的 `repo:tag@sha256`，
   升级一次只改一个平面，且必须登记 `rollback.previous`。
4. **渲染而非手改**：`scripts/render.py` 把 profile 渲染成一份按 `Worker → Team → Human`
   顺序排列的 `build/<app>/agentteams.yaml`；`agt apply` 无 dry-run，顺序即安全边界。

## 备选方案与否决理由

| 方案 | 否决理由 |
|---|---|
| 继续把小队配置留在 `chip-deep/docs/agent-squad/` | 平台变更污染业务仓历史；多应用要复制 YAML；技能源仍在业务仓 |
| 用 Helm/Jsonnet 做模板 | 当前只有 1 个应用、资源清单是纯 CRD 文档流；引入模板语言的收益低于学习与调试成本 |
| 用 GitOps 控制器（Argo/Flux） | AgentTeams 的 `agt apply` 不是 K8s API server，Argo 无法直接接管；需先解决 CRD 落地 |
| fork AgentTeams 直接改配置加载逻辑 | 违反"不 fork 上游"硬约束；补丁只允许放 `patches/` 并锁 digest |

## 后果

**变好的**：

- 平台升级与业务 PR 解耦；业务仓只保留 `.agent/tasks/`（便于 PR 审计，见 ADR 待定项）。
- 平台状态可重建：`git clone → render → apply` 三步复原一个小队。
- 版本漂移可检测：`render.py --check` 做引用校验与产物漂移，`smoke.py` 核对运行态 digest。

**付出的代价**：

- 多了一层"渲染"，profile 与最终 CRD 不是同一份文本；必须靠 `--check` 与 smoke 保证一致性。
- 技能源迁移后，`chip-deep` 仓内的 `.agent/skills/` 成为历史副本，必须明确标注不再维护。
- controller 侧仍需手工 `docker cp` + `agt apply`（无 GitOps），这是已知缺口，见 P2。

## 未决

1. `docs/agent-squad/` 是否从 `chip-deep` 完全移出（当前策略：保留只读副本 + 顶部迁移声明）。
2. Manager 是否从 QwenPaw 切到 DSH Manager（影响 Manager 平面锁的内容）。
3. 平台隔离级别 L1 共享 / L2 命名空间 / L3 实例隔离。
