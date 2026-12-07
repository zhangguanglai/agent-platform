# 场景 S-002：tradingagents 小队最小闭环（Manager → Leader → Worker）

- 目的：证明第二个作战单元（`tradingagents-squad`）能独立跑完一条任务，而不是只有 chipdeep 能跑。
- 前置：`python scripts/smoke.py` 全 PASS；Team `tradingagents-squad` Phase=Active；宿主仓 `D:\MyWorkspace\TradingAgents-AShare` 存在。
- 执行：`python scripts/smoke_task.py --scene S-002 --apply --prewake --timeout 1800`
- 耗时：约 5–25 分钟（取决于模型与首次仓库播种）。
- 幂等：是（只读任务，不改仓库）。

## 步骤与判据

| # | 动作 | 通过证据 | 失败判据 |
|:--|:--|:--|:--|
| 1 | 脚本向 Manager 房间发 S-002 请求 | `agt get tasks` 出现标题以 `S-002 smoke` 开头的主任务 | 240s 内没有主任务 |
| 2 | Leader 拆解并派给 `tradingagents-*` Worker | 节点 `assignedTo` 属于本 squad，且不是 Leader 自己回答 | 节点为空、Leader 直接作答、派给别队 Worker |
| 3 | Worker 在沙箱里真实执行 `git log` | 结果含 40 位 SHA、分支名、3 条提交（8 位前缀+标题） | 没有 SHA、答案与远端仓库事实不符 |
| 4 | 主任务到达终态 | `main=completed`，`executions` 无 `failed` | 超时 / failed / 反复 `worker runtime state changed` |
| 5 | 仓库未被写入 | `git status --short` 为空（脚本在宿主仓检查） | 出现未提交改动 |

脚本会把证据写到 `evals/results/S-002-<UTC 时间戳>.json`，字段与 S-001 相同（`task_id`、`team`、`nodes`、`wakes`、`seeding`、`acceptance`）。

## 已知不稳定点

- **首次运行慢**：宿主仓要打包同步进每个 exec 沙箱（TA 仓约 2.3k 脚本文件），首次播种通常比 chipdeep 慢。
- 与 S-001 相同：`sleep` 状态不会阻止派单，脚本的 `--prewake` 提前唤醒；任务进行中若 Worker 掉线，脚本会再补唤醒。
- TA 仓依赖较多样本数据，`git status` 可能因仓库自带未跟踪文件而不为空——判据以「没有新增改动」为准，可用 `git status --short --untracked-files=no`。

## 记录模板

```text
场景：S-002
时间：<YYYY-MM-DD HH:MM>
任务：<task id>（evals/results/S-002-*.json）
步骤 1：pass — 证据：<task id + title>
步骤 2：pass — 证据：<节点与 assignedTo>
步骤 3：pass — 证据：<SHA 与 3 条提交>
步骤 4：pass — 证据：<main 状态>
步骤 5：pass — 证据：git status 无新增
结论：PASS / FAIL(<步骤号 + 原因>)
```
