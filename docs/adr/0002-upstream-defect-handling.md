# ADR-0002：上游缺陷的处置阶梯（短期绕行 / 长期收敛）

- 状态：Accepted
- 日期：2026-12-05
- 决策者：平台负责人（chipdeep-owner）
- 相关：`patches/README.md`、`runbooks/incident.md`、`versions/platform.lock.yaml`、`evals/results/S-001-20261205-blocked.json`

## 背景

S-001 首次实跑（2026-12-05）暴露四个不属于本仓代码的缺陷，全部位于控制面（AgentTeams）与执行面（DSH）：

| # | 现象 | 归属 | 证据 |
|:--|:--|:--|:--|
| 1 | 节点 `assigned` 给 Sleeping worker 后，无人启动容器，任务空等 | AgentTeams 控制面 | 20 分钟无动作，`agt worker wake` 立即恢复 |
| 2 | 唤醒瞬间并发推理，`prepare-skills.js` 在两个 run 之间删除/重建目录，后到者抛 `refusing to replace unmarked skill directory` | DSH 适配层（镜像内） | 同一秒两条 `inference.begin`，worker 启动即失败 |
| 3 | Leader 会话恢复后 `turn.failed :: Message is not admitted for normal inference or tools`，伴随 `unknown tool "bash"` | DSH 会话恢复 | `event_id: recovery:...` 连续三次；`sleep`→`wake` 后消失 |
| 4 | 执行节点停在 `assigned`，worker 日志显示已正常 `inference.end`，下游节点永不触发 | AgentTeams 控制面（状态回写） | `exec-957c…` 与 `exec-a8ad…` |

本仓的硬约束（AGENTS.md）是：**不 fork 上游**、补丁只放 `patches/` 并锁 digest、升级只改 `versions/platform.lock.yaml` 且保留 N-1。因此“遇到上游缺陷怎么办”需要一个可复用的判定标准，而不是逐案拍脑袋。

## 决策

采用**四级处置阶梯**。默认停在 L1；只有同时满足 L2 的准入条件才允许打补丁。

```text
L0 观测      → 先让缺陷可见、可量化（本仓脚本，不改上游）
L1 配置面     → 用 prompt / policy / runbook / 脚本绕行（本仓，零维护成本）
L2 补丁      → patches/ + 自建镜像 + 锁 digest（负债，有到期日）
L3 上游      → 提 issue / PR，升级版本后删除 L2
```

### L0：观测优先（永远先做）

缺陷的第一个动作不是修，是**让它可被检测**。任何“上游偶发问题”在没有计数器之前都不成立——
S-001 之前我们以为闭环是通的，因为没有东西在盯着 `assigned` 停了多久。

本仓的观测手段：

- `scripts/smoke.py`：容器/Worker/Team/Manager/Dashboard/digest 的活体断言；
- `scripts/smoke_task.py`：端到端派发，超时抓每个 worker 的最近错误；
- 待补：`scripts/closure_watch.py`（见“长期”）——把“节点状态”与“worker 日志”对账。

### L1：配置面绕行（默认档）

凡是通过提示词、策略、操作规程、脚本能绕开的，一律不进 `patches/`。理由：配置面升级不产生镜像，
回滚只是 `git revert`，而补丁每次升级都要重新 rebase。

本次四个缺陷的 L1 处置：

1. **派发不唤醒** → Leader 提示词要求“派发前 `ensure-ready`，等 `wait-ready` 再交节点”；
   `smoke_task.py --prewake` 在派发前唤醒全队；轮询时发现“已分配但睡着”自动唤醒。
2. **skill 目录竞态** → 串行化：`wake` → 等 `Ready` → 再发消息（禁止 wake 后立刻重发）。
   写进 runbook，作为操作规程而不是代码约束。
3. **Leader 恢复失败** → 固化为恢复流程：`agt worker sleep` → `wake`，然后让它重新读任务，
   不重复发送原消息（重发会再次命中毒消息）。
4. **节点不回写** → 先不动。等 L0 的对账脚本跑出“回写丢在哪一步”，再决定是 L1 还是 L3。

### L2：补丁（唯一准入条件）

同时满足才允许：

1. 缺陷**阻塞闭环**（不是慢，是不通）；
2. L1 已尝试且记录在案，确实绕不开；
3. 上游在可接受时间窗内不会修（或修复版本不在我们的升级路径上）；
4. 补丁**小且可上游化**（经验值：≤ 100 行、单一行为、带回归测试）。

并且必须：

- 补丁目录含 `README.md`（问题、上游版本、能否合并、回滚方式）、基于**确切 tag/commit** 的 `.patch`、
  `FROM <upstream>@sha256:...` 的 `Dockerfile`；
- 同一时间提交上游 issue，链接写进补丁 README；
- **到期日**：最多跨越 2 次平台升级；到期未删，必须在 HANDOFF 里写明原因。

本次四个缺陷的初步判断：只有第 2 条（skill 目录竞态）满足“小且可上游化”，
它也是最可能被上游接受的一个补丁（加文件锁/改判断顺序）。第 3、4 条改动位于 DSH 会话恢复
与任务状态机，风险和面积都超出“小补丁”的范围，**不打补丁**，走上游 issue。

### L3：上游（终局）

长期正确的解法是让上游修，然后我们升版本、删补丁。要求：

- 每个 issue 必须带：平台版本 + 镜像 digest、最小复现（`agt` 命令或 S-001 脚本）、
  原始日志片段（`event` + `timestamp` + `error`）、影响面（哪个门禁会红）；
- 升级时**先升执行面（DSH）再升控制面（AgentTeams）**，一次一个平面，保留 N-1 digest；
- 用 S-001 作为升级验收：不通过就不升（见“长期”）。

## 短期（本周，全部落在本仓，不碰上游）

1. `policies/` 与 `prompts/leader.md`：派发前 `ensure-ready`；worker 提交结果必须带 exec id。
2. `runbooks/incident.md`：新增“派发后无人执行”“Leader 恢复失败”“任务停在 assigned”三条处置流程。
3. 三个上游 issue 草稿（各带复现命令与日志），提交到 AgentTeams / DSH 仓。
4. `scripts/closure_watch.py`：对账“任务节点状态 vs worker 日志”，输出卡住的节点与原因分类。

## 长期（1–2 个版本周期）

1. **Closure reconciler**：本仓自有的控制面守护脚本，等价于 k8s controller 的最小实现：
   定时对账 task 状态与容器状态，`assigned` 超阈值→唤醒、`turn.failed`→重启、
   超时→通知人。它把“人工唤醒/人工推进”变成自动动作，**不改上游**，因此是我们最该投的东西。
2. **门禁化**：S-001 从“场景文档”升级为升级前置条件：升 `platform.lock.yaml` 前必须跑通，
   否则不升。
3. **补丁纪律**：维护 `patches/` 的到期表；每次升级先做“能否删补丁”的判断，能删就删。
4. **分工原则**：控制面（谁派发、谁唤醒、节点状态机）优先靠 reconciler 与上游；
   执行面（沙箱、权限、工具集）优先靠配置与上游。**永远不 fork。**

## 后果

- 短期：S-001 判定为“半通”——派发与执行可用，收口靠人工；但人工步骤被写进 runbook 与检测脚本，
  不再是“不知道为什么会卡”。
- 长期：人工步骤被 reconciler 收敛；上游修复后删补丁、升 digest；S-001 成为升级闸门。
- 代价：接受“短期不完美”，换取“不背长期补丁债”。这是本仓最重要的取舍。
