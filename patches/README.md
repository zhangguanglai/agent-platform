# 上游补丁

本仓**不 fork** AgentTeams / DSH。当上游行为挡住平台闭环时，补丁放这里，构建镜像并锁 digest。

## 规则

1. 一个补丁一个目录：`patches/<upstream>-<slug>/`。
2. 必须包含：
   - `README.md`：解决什么问题、上游版本、能否上游合并、回滚方式；
   - `*.patch` 或 `*.diff`：基于**确切 tag/commit** 生成，能 `git apply` 干净应用；
   - `Dockerfile`（如需要）：明确 `FROM <upstream>@sha256:...`，不基于 `:latest`。
3. 生成后必须：
   - 推送到自己的镜像仓库，记录新 digest；
   - 把 `versions/platform.lock.yaml` 对应 plane 的 image 改成新 digest；
   - 在 HANDOFF.md 记一行"平台补丁 <name> → <digest>"。
4. 升级上游时先试"去掉补丁是否还能跑"，能跑就删补丁，不要长期背负。

## 当前补丁

| 补丁 | 目标 | 解决什么 | 镜像 | 到期 |
|---|---|---|---|---|
| `0001-matrix-bridge-abandon-verify-mode.patch` | `opt/agentteams/scripts/matrix_bridge.py` | `recover_message` 对 claim 返回的 `verify` 模式静默 return，事件永久占住房间派发位 | `agentteams-harness-deepseek:v1.2.9-p5` | 2027-03-06 |
| `0002-matrix-bridge-skip-stale-executions.patch` | 同上 | 容器重建后上一代进程的 execution claim 报 `worker runtime state changed`，本 boot 内跳过 | 同上 | 2027-03-06 |
| `0003-matrix-bridge-abandon-poisoned-messages.patch` | 同上 | checkpoint 不承认的消息（`not admitted` / `work requires delivery or verification`）就地放弃 | 同上 | 2027-03-06 |
| `0004-matrix-bridge-skip-terminal-and-dispatch-newest.patch` | 同上 | claim 报 `message execution is terminal` 时同样跳过；且同一房间按 `origin_server_ts` **从新到旧**取用，新消息不再排在陈旧条目后面 | `v1.2.9-p6` | 2027-03-06 |
| `0008-matrix-bridge-deliver-reply-when-fenced.patch` | 同上 | 回合里用过工具后，controller 把 execution 标成 `needs_verification`，`message_save_reply`/`message_current` 被拒；此时把回复正文直接投进房间再取消该 execution，答案不丢、队列继续前进 | `v1.2.9-p18` | 2027-03-06 |
| `0009-matrix-bridge-trace-interruptions.patch` | 同上 | 给 `inference.interrupted` 事件补 `trace` 字段（最后 1500 字符栈），便于定位下一次上游拒绝 | `v1.2.9-p18` | 2027-03-06 |
| `0010-matrix-bridge-recover-fenced-session.patch` | 同上 | `sessions.load()` 对上一轮被围栏的会话直接 409，整条新消息被挡在门外；改为丢缓存、用新会话继续这一轮 | `v1.2.9-p18` | 2027-03-06 |
| `0011-matrix-bridge-keep-delivered-reply.patch` | 同上 | 回复已投递后，末尾的 `sessions.load()` 再抛 409 会把成功的回合改判失败；改为记 `matrix.session_cache_fenced` 后正常返回 | `v1.2.9-p18` | 2027-03-06 |
| `0012-matrix-bridge-clear-foreign-executions.patch` | 同上 | 容器重建后，上一代进程创建的 pending 操作既不能 claim 也不能投递（`worker runtime state changed`）；启动时按 `process_id` 取消这些外来操作，之后新消息才能正常进出 | `v1.2.9-p20` | 2027-03-06 |
| `0013-dsh-system-prompt-literal-braces.patch` | `opt/agentteams/dsh/node_modules/@deepseek-ai/dsh-system-prompt/lib/index.js` | 任务正文里出现 `{{.Image}}` 这类非变量花括号时，渲染器抛 `malformed prompt variable reference`，整轮 turn 直接失败；改为按字面量保留，真变量拼错仍报 `unknown prompt variable` | `v1.2.9-p21` | 2027-03-06 |

九片补丁按文件名顺序叠加（`scripts/build_patched_image.py` 负责：取上游文件 → 逐片 `git apply`
→ 语法校验 → 断言标记存在 → `docker build`）。锁文件里 `spec.patches` 记录补丁与 `sha256`，
`spec.worker.images.worker` 记录合成后的镜像 digest。

状态：**任务轨闭环 + 重启自愈（2026-12-06，全部 5 个 Worker 跑 p20）**。

- 任务轨：`python scripts/smoke_task.py --apply` 一条命令从派发跑到 `main=completed`（见 HANDOFF 第 27 条）。
- 对话轨：向 Leader 或个人房间直接发消息，**即使这一轮用了工具**（`tool.begin`/`tool.end`）也能回复。
  实测（chipdeep-lead，`pending` 非空）：`13:01:05 tool.end → 13:01:07 inference.end → 房间收到 "pong10 Sun Dec 6 13:01:05 UTC 2026"`；
  唯一剩余噪音是 0004 路径上的一条 `matrix.failed "worker runtime state changed"`（陈旧 execution，不影响本轮）。
- 0008/0010/0011 三片是「围栏兜底」：上游把 execution 标成 `needs_verification` 后，本桥不再把消息判死，
  而是完成交付并结束该 execution。代价是该 execution 的执行回执不入库（对话场景不需要回执）。

因此 **p18 之后不再需要 `release_stale_pending.py` 作为常规步骤**（清队列只是“降噪”的运维选项）。
控制器仍把终态条目留在 `pending`，这是上游缺陷（`docs/upstream-issues/agentteams-04-*.md`）；
0004 的代价是极端情况下更旧的条目可能长期让位给新消息（见 `runbooks/incident.md` §9 的“饿死”说明）。

0012 之后的新事实（p20，2026-12-06 22:40）：
- `python scripts/smoke_task.py --apply --timeout 600 --poll 15` 一条命令跑完（`[seed] RESULT OK: seeded 6 sandbox(es)`），
  主任务 `task-…` 22:40:25 `main=completed`，证据 `evals/results/S-001-20261206T144025Z.json`（`real git evidence present`）。
- 重启/重建 Worker 后不再需要人工清队列：启动时自动取消「上一代进程」的 pending 操作
  （`matrix.foreign_execution_cancelled`），新消息随即正常派发；
  但 controller 侧已无 event 文件的「幽灵 pending」会打 `Worker Matrix input not found`，只能靠重建 Worker 或等其自然淘汰。

## 判定标准：什么时候才允许打补丁

- 上游明确不会改（或修复版本不在可接受时间窗内）；
- 不改就无法完成本仓的硬约束（例如 digest 锁定、E2EE 关闭、manifest 契约）；
- 有替代方案但代价明显更高（例如整仓 fork、长期手工运维）。

不满足以上任一条 → 先写 ADR 说明，再决定是否打补丁。

处置阶梯（L0 观测 → L1 配置绕行 → L2 补丁 → L3 上游）见
`docs/adr/0002-upstream-defect-handling.md`：默认停在 L1；L2 必须带到期日与上游 issue 链接。
