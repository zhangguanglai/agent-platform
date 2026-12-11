# PR 组装 worktree 的清理

## 这些目录是什么

把任务产物组装成业务仓 PR 时，标准做法是给目标仓开一个临时 `git worktree`，在里面应用产物、提交、推送，PR 合并后删除。

早前几次是手工/一次性脚本开的，目录名沿用 `D:\MyWorkspace\agent-platform-wt-<task>`，但**关 PR 后没有删**，于是越积越多：

| 目录 | 所属仓 | 分支 | 对应 PR |
|:--|:--|:--|:--|
| `agent-platform-wt-t7` | chip-deep | `ai/task-0007-quality-gate` | #24 |
| `agent-platform-wt-t8` | chip-deep | `ai/task-0008-freshness` | #21 |
| `agent-platform-wt-t9` | chip-deep | `ai/task-0009-run-summary` | #23 |
| `agent-platform-wt-t9s` | chip-deep | `ai/task-0009-stack` | 无 PR |
| `agent-platform-wt-t10` | chip-deep | `ai/task-0010-report-recovery` | #22 |
| `agent-platform-wt-ta45` | TradingAgents-AShare | `ai/task-45e5-langfuse` | #45 |
| `agent-platform-wt-bucket` | agent-platform | `ai/dashboard-artifact-bucket` | #57 |
| `agent-platform-wt-cost` | agent-platform | `ai/langfuse-cost-tracking` | #59 |

## 为什么 `rm -rf` 不够

worktree 的注册信息在**所属仓**的 `.git/worktrees/<name>`，不在 `agent-platform/.git` 里。
直接删目录会留下「prunable」条目，`git worktree list` 仍然报错/残留。正确做法是 `git -C <owner> worktree remove --force <dir>`。

## 清理

```powershell
# 先归档（默认 dry-run，不删东西）
python scripts/cleanup_worktrees.py

# 确认归档内容后再删
python scripts/cleanup_worktrees.py --apply
```

归档写在 `agent-platform/.tmp/wt-archive/`：

- `<name>.txt`：owner / branch / HEAD / `git status --porcelain` / `git diff origin/main`
- `<name>-untracked/`：未跟踪文件的原样副本

## 按目录清（推荐）

`powershell
python scripts/cleanup_worktrees.py agent-platform-quota            # dry-run
python scripts/cleanup_worktrees.py agent-platform-quota --apply    # 归档 + 删除
`

owner 从 worktree 的 .git 文件里 gitdir: D:/.../<owner>/.git/worktrees/<name> 反解，不用维护清单。

## 什么时候跑

- PR 合并后（特别是手工组装的那种）。
- 觉得 `D:\MyWorkspace` 变乱时。
- 例行巡检可以带上：`Get-ChildItem D:\MyWorkspace -Directory -Filter 'agent-platform-wt*'`。

## 长期做法

`scripts/task_to_pr.py` 的 worktree 放在 `agent-platform/.tmp/task-to-pr/<task>/worktree`，不污染 `D:\MyWorkspace`；
新的一次性 PR 组装也用 `.tmp/` 下的短路径，别再往 `D:\MyWorkspace` 顶部堆放。
