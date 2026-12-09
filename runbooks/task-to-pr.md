# 任务完成 → 业务仓 PR：收口流程

> 状态：2026-12-09 起可用。此前「任务 completed」与「业务仓出现 PR」之间没有任何连接，
> TASK-0007/0008/0009/0010 四条就是靠人工逐条补的（chip-deep PR #21–#24）。

## 1. 缺口在哪

| 环节 | 谁负责 | 产物 |
|:--|:--|:--|
| Worker 执行 | Worker 沙箱 | 平台 artifact（`agt task files list`） |
| 任务完成 | Leader/Controller | 主任务 `completed`，artifact 留在 MinIO |
| **业务仓 PR** | **此前：人** | `scripts/task_to_pr.py`（本轮补齐） |

artifact 形态不统一是主要摩擦：`change.patch` / `fix.diff` / 整文件目录三种并存。
`task_to_pr.py` 的规则是**优先 patch**：只要任一节点交了 `.patch`/`.diff` 就只用它，
忽略散落的整文件，避免同一改动被应用两次。

## 2. 一条命令

```powershell
# 1) 先看计划（默认 dry-run，不建分支、不建 PR）
python scripts/task_to_pr.py --task task-670b6bb8 --app chipdeep

# 2) 确认报告后执行
python scripts/task_to_pr.py --task task-670b6bb8 --app chipdeep --apply
```

| 参数 | 作用 |
|:--|:--|
| `--task` | 主任务 id（`task-...`），不是节点 id |
| `--app` | profile 名：`chipdeep` / `tradingagents`，用它的 `repo.url` 与 `localPath` |
| `--base` | 基线分支，默认 profile 的 `defaultBranch`；引号里也可传 commit sha |
| `--branch` | 覆盖自动生成的分支名 |
| `--title` | 覆盖 commit/PR 标题 |
| `--check CMD` | 在 worktree 里跑的校验命令，可重复 |
| `--apply` | 真正推分支 + 开 PR |
| `--poll` | 只列出「已完成但没有 PR」的任务 |

行为要点：

- 在 `.tmp/task-to-pr/<task>/worktree` 建**一次性 git worktree**，不碰业务仓工作区；
- 分支从 `origin/<base>` 起，命名 `ai/<app>-<task8>-<slug>`；
- 提交走 GitHub API（tree/commit/ref），PR body 带 `Closes #N`；
- 报告写到 `evals/results/task-to-pr/<task>-<UTC>.json`。

## 3. 如何触发（三种，按安全级别排）

### 3.1 人工（默认，唯一会建 PR 的方式）

任务在 Dashboard/`agt task get` 里变成 `completed` 后，由人跑上面的 `--apply`。
这是当前推荐路径：PR 是对外交付动作，保留人工闸门。

### 3.2 巡检（只读，计划任务）

只报「积压」，不建 PR：

```powershell
python scripts/task_to_pr.py --poll --app chipdeep
python scripts/task_to_pr.py --poll --app tradingagents
# 或两个 app 一起，写日志
pwsh scripts/task_to_pr_poll.ps1 -DryRun
```

注册成 Windows 计划任务（与 `AgentPlatform intake poll` 并列，建议每 30 分钟）：

```powershell
schtasks /Create /TN "AgentPlatform task-to-PR poll" `
  /SC MINUTE /MO 30 `
  /TR "pwsh -NoProfile -File D:\MyWorkspace\agent-platform\scripts\task_to_pr_poll.ps1" `
  /F
schtasks /Run /TN "AgentPlatform task-to-PR poll"
Get-Content logs\task-to-pr\$(Get-Date -f yyyy-MM-dd).log -Tail 20
```

### 3.3 事件提示（任务终态时）

`scripts/closure_watch.py` / `watch_task.py` 跑完会打印终态；看到 `completed` 时按 3.1 收口。
**不要**把 `--apply` 串进 watch 脚本自动执行——那会在没人看证据的情况下对外开 PR。

## 4. 安全红线

- 默认 dry-run；`--apply` 才写远端；
- 永不推 `main`、永不自动合并、永不改生产数据；
- 拒绝 `status != completed` 的任务（`--force` 仅限人工排障）；
- patch 不能干净应用时直接失败，不做模糊合并；
- 校验命令失败时停住（`--allow-check-failure` 仅用于已确认的环境差异，如本机磁盘阈值）。

## 5. 常见失败与处理

| 报错 | 原因 | 处理 |
|:--|:--|:--|
| `patch ... does not apply` | 该任务其实已经合入（基线里已有同样改动） | 用 `--poll` 确认对应 issue 已关；或换 `--base` 到合入前的 sha |
| `no deliverable artifacts` | Worker 只交了报告没有 diff | 让 Leader 重跑实现节点，或在任务 spec 里要求交 patch |
| `checks failed` | 校验命令本身失败 | 看报告 JSON 的 `checks[].tail`；必要时在容器/CI 复跑 |
| `cannot find an issue number` | 任务标题没有 `#N` | 手动 `--title`，或先让任务标题带 issue 号 |
| `HTTP 422 Reference already exists` | 同名分支已存在 | 脚本会自动 force-update 该分支 |

## 6. 验收清单

```text
[ ] python scripts/task_to_pr.py --poll --app chipdeep   → 不报错，输出待收口任务
[ ] 对一条已合入的任务跑 dry-run                          → 明确报 patch 冲突（说明已合入）
[ ] 对一条未合入的任务跑 dry-run                          → 列出 changed 文件与报告路径
[ ] --apply 后 PR mergeable，CI 绿，body 含 Closes #N
```
