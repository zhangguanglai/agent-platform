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

三片补丁按文件名顺序叠加（`scripts/build_patched_image.py` 负责：取上游文件 → 逐片 `git apply`
→ 语法校验 → 断言标记存在 → `docker build`）。锁文件里 `spec.patches` 记录补丁与 `sha256`，
`spec.worker.images.worker` 记录合成后的镜像 digest。

状态：**已闭环（2026-12-06，dev-lead）**。三片补丁让房间不再被同一条事件永久占住；
controller 仍会把已终态的 execution 留在 `pending`，所以**补丁必须配合一次队列释放**：
`python scripts/release_stale_pending.py --worker dev-lead --apply`（`sleep` → 备份 → `pending=[]` → `wake`）。
清完后个人房间消息可正常 `claim → resume → inference`，完整 S-001 跑到 `main=completed`
（证据 `evals/results/S-001-20261206T073213Z.json`）。
彻底修复仍需上游在 reclaim/finish 时把终态条目移出 pending（见 `docs/upstream-issues/agentteams-04-*.md`）；
其余 4 个 Worker 尚未灰度 p5，也尚未清队列。

## 判定标准：什么时候才允许打补丁

- 上游明确不会改（或修复版本不在可接受时间窗内）；
- 不改就无法完成本仓的硬约束（例如 digest 锁定、E2EE 关闭、manifest 契约）；
- 有替代方案但代价明显更高（例如整仓 fork、长期手工运维）。

不满足以上任一条 → 先写 ADR 说明，再决定是否打补丁。

处置阶梯（L0 观测 → L1 配置绕行 → L2 补丁 → L3 上游）见
`docs/adr/0002-upstream-defect-handling.md`：默认停在 L1；L2 必须带到期日与上游 issue 链接。
