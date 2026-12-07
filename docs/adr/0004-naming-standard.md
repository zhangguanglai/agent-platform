# ADR-0004：多小队命名规范

- 状态：已接受（2026-12-07）
- 相关：AGENTS.md（一个应用 = 一个 Team / Consumer / MinIO 前缀 / Matrix Space）、
  `docs/naming.md`、`docs/adr/0003-multi-repo-app-model.md`

## 背景

平台要同时承载多个研发小队。第一次接入第二支小队（tradingagents）时，它的
`verifier` / `code-reviewer` 与 chip-deep 同名，`agt apply` **按名字匹配**，
于是把 chip-deep 的两个 Worker 改成了 TA 的身份与技能，直到建 Team 才报
`Worker verifier is already a member of Team chipdeep-squad`——伤害已经发生
（见 HANDOFF §6.1 第 32 条）。改名 `ta-*` 才恢复。

根因不是操作失误，而是**没有命名规范**：Worker 名是全局命名空间，却按
「小队内唯一」的直觉在起名。

## 决策

采用 `docs/naming.md` v1 作为唯一标准，关键点：

1. **squad id 无连字符**（`chipdeep`、`tradingagents`），worker 名 `<squad>-<role>`，
   在第一个连字符处可解析出归属与角色。
2. **role 受控词表**（lead / backend-dev / frontend-dev / python-dev / research-dev /
   repo-analyst / verifier / code-reviewer），新 role 必须先改文档。
3. **Team = `<squad>-squad`**，租户三件套（Matrix Space / Gateway Consumer /
   MinIO 前缀）与 Team 名一致；Human = `<squad>-owner`；Skill = `<squad>-<capability>`。
4. **由 `scripts/render.py` 强制**：regex、role 白名单、跨 profile 唯一、
   squad 前缀不相交；`selftest.py` 提供反证用例。违规进不了 apply。

## 备选方案与取舍

| 方案 | 放弃原因 |
|:--|:--|
| 每个 squad 用随机/编号 id（`squad01-verifier`） | 可读性差，日志与房间名无法自解释 |
| 保留 `chip-deep-verifier`（squad 带连字符） | 无法从名字切出 role，校验只能靠白名单穷举 |
| 只在 Team 内唯一（靠 `agt apply` 校验） | 平台不做该校验，且失败发生在覆盖之后 |
| 用 Matrix room alias 做隔离 | Worker 名仍是全局唯一键，隔离不了 create/delete |

## 影响

- **一次性迁移**：chip-deep 的 `dev-lead/python-dev/repo-analyst/verifier/code-reviewer`
  改为 `chipdeep-*`；TA 的 `ta-*` 改为 `tradingagents-*`，Team `trading-squad` →
  `tradingagents-squad`。Worker 不能原地改名，按 runbook 删除重建，旧 Worker 的
  房间历史与会话按旧名归档（在 `runbooks/rename-squad.md` 记录）。
- **文档与脚本同步**：`smoke.py`、`smoke_task.py`、`chat_probe.py`、`closure_watch.py`、
  `release_stale_pending.py`、`evals/`、`docs/architecture.md` 中的示例名一并更新；
  `HANDOFF.md` 的历史条目保留旧名，只新增说明。
- **新增小队**：复制一份 profile 后，必须过 `render --check`；命名违规会以
  `naming:` 前缀报错。
