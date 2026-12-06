# 需求入口：GitHub Issues → backlog → 平台任务

平台原生只有「Matrix 房间消息」一个需求入口，没有 backlog。敏捷研发需要一个**可审计的
需求记录**：这条需求从哪来、派成了哪个任务、现在什么状态、交付到哪个 PR。
`scripts/intake.py` 补的就是这一段。

```text
GitHub Issue（人为打上 agent:ready）
   │  intake.py --pull --apply
   ▼
tasks/backlog/<app>/            ← 记录来源（backlog.json、backlog.md、每 issue 一份 spec.md）
   │  Matrix 消息（admin 身份，发进 Manager 房间）
   ▼
Manager 建主任务（task-…）
   │  intake.py --status --comment
   ▼
backlog 状态回填 + 任务号回写 issue
```

## 标签即受理边界

| 标签 | 含义 |
|:--|:--|
| `agent:ready` | 允许进入本流程。**必须由人打**，脚本不自动打标签 |
| `agent:hold` | 优先于 `agent:ready`：带此标签一律不派发，backlog 记为 `blocked` |
| `agent:done` | 归档：backlog 记为 `done`，不再派发 |
| `agent:local` | 宿主侧执行：照常登记 backlog，但**永不派发**给平台 |

没有 `agent:ready` 的 issue 永远不会被处理——这是「人受理」，不是「自动派发」。

`agent:local` 用于「改本仓脚本/配置」这类任务：Worker 的沙箱里没有 platform 仓，
派过去只会得到一条 BLOCKED。这类 issue 由宿主执行，PR 仍走 `ai/**` 分支审批。

## 命令

```powershell
python scripts/intake.py --list                    # 看 backlog 表格
python scripts/intake.py --pull                    # dry-run：只打印将写入什么/发给谁
python scripts/intake.py --pull --apply --limit 3  # 真发：写 spec、发给 Manager
python scripts/intake.py --status                  # 用 agt get tasks 回填状态、关联任务号
python scripts/intake.py --status --comment        # 额外把任务号回写到 issue
python scripts/intake.py --check                   # 离线自检（不访问网络）
```

- 默认 `--limit 3`，不会一次把整个 backlog 灌进去。
- dry-run 会把 issue 写进 backlog（状态 `queued`），`--apply` 时自动补发 `queued` 且未派发过的条目。
- issue 在派发后被编辑（`updated_at` 变化）会刷新 spec，但**不会重复派发**（避免一个 issue 建两个任务）。

## 从本地需求稿创建 issue

不想在网页上一格一格填，可以先把需求写成 markdown（首行 `# 标题`，其余按 issue 表单的分节写），再一条命令建号：

```powershell
python scripts/intake.py --new-issue tasks/requests/TASK-0004-intraday-silent-errors.md          # dry-run
python scripts/intake.py --new-issue tasks/requests/TASK-0004-intraday-silent-errors.md --apply  # 真建
```

- 默认标签 `agent-task agent:ready`（可用 `--labels` 覆盖）；一条命令就把「来源」和「受理信号」都给了。
- 稿件里必须有 `### 任务 ID`（`TASK-xxxx`）与 `### 验收标准`；缺验收会在 dry-run 里提示。
- **任务 ID 不能复用**：仓库里 `.agent/tasks/TASK-xxxx-*` 已存在就是占用；建号前先查一眼。

## issue 表单字段怎么被解析

GitHub issue form 提交后长成 `### 字段名` 分节，`intake.py` 按名字取：

| 表单字段 | 用途 |
|:--|:--|
| `### 任务 ID` | spec 里的任务号、建议分支名 `ai/task-0004-<slug>` |
| `### 目标` | 发给 Manager 的摘要 |
| `### 范围` | 发给 Manager 的摘要，同时是 reviewer 的判断依据 |
| `### 验收标准` | 进 spec 与消息；缺了会提示「issue 未写验收标准」 |
| `### 风险与回滚` | 进 spec，供评审阶段使用 |
| `### 门禁确认` | 不进 spec，靠人勾选；三条都是必勾 |

## 状态机

| 状态 | 含义 |
|:--|:--|
| `queued` | 已受理，尚未发给 Manager |
| `dispatched` | 消息已发出，awaiting Manager 建任务 |
| `in_progress` | 平台任务 `planned` / `in_progress` |
| `done` | 任务 `completed`，或 issue 被标 `agent:done` |
| `blocked` | 任务 `failed`/`rejected`，或 issue 带 `agent:hold` |
| `dropped` | 任务 `cancelled` |

平台状态 → backlog 状态的映射在 `task_statuses()`；任务与 issue 的关联靠**标题里的 `#<number>`**
（`link_tasks()`），所以 Manager 建任务时保留 issue 编号很关键。

## 安全边界

- `github_pat` 只在宿主进程内存中使用，**不写文件、不进容器**。
- 发消息用 manager 容器里的 admin 账号（`docker inspect` 读取，不落盘）。
- 写进 backlog 的只有 issue 正文（公开信息）；`data/`、`.env` 等由 `repo_bridge.py` 的守卫另行拦截。

## 已知限制（2026-12-06 实测）

- 端到端「受理 → 建任务」已通；**「建任务 → Leader 派发」仍受阻于已知缺陷**（Manager 的 handoff
  卡 `queued`，见 `HANDOFF.md` §6.1 第 12–15 条）。intake 只负责到「主任务已建」，下游要看
  `python scripts/closure_watch.py --min-age 3`。
- Worker 无外网，intake 只能跑在宿主；容器内跑不了。
- 演示记录：`chip-deep#6`（`[intake-demo]`）已验证 受理 → 建任务 `task-a33790e5f2d90917c6b73fa9def78933`
  → 回填 `dispatched` → 取消后回填 `dropped`，任务号已回写 issue。

## 接 JIRA / 其他来源

协议形状是稳的，换来源只需要替换 `fetch_issues()` 与 `upsert()` 的入参映射；约束不变：
来源系统必须能被宿主访问（容器没有 egress）、受理信号必须由人给出、写回方向只能宿主 → 来源系统。
