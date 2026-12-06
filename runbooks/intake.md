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

没有 `agent:ready` 的 issue 永远不会被处理——这是「人受理」，不是「自动派发」。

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
