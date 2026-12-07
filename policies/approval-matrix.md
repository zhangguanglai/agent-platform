# 审批矩阵（G0–G7 门禁）

> 任务闭环的**唯一放行口径**：谁在哪个门签字、凭什么签字、失败退回哪里。
> 状态语义：`todo` → `in_progress` → `submitted` → `verified` → `done`；
> 任意阶段可 `blocked`（缺人类输入）或 `cancelled`（范围撤销）。

## 1. 门禁表

| 门 | 名称 | 产出物 | 谁批准 | 放行条件 | 失败动作 |
|:--|:--|:--|:--|:--|:--|
| G0 | 接单 | 任务 ID、范围、非目标、分支名 | Manager + 人类 | 四要素齐全，分支名符合 `ai/<task-id>-<slug>` | 退回人类澄清 |
| G1 | 需求 | `spec.md` + `acceptance.md` | Team Leader | 每条 AC 可执行、可证伪、有命令 | 退回 `chipdeep-repo-analyst` |
| G2 | 方案 | `plan.md` | Team Leader | 含影响面、测试策略、回滚、模块数 ≤3 | 退回方案 |
| G3 | 实现 | 代码 + 单测 + `progress/` | `chipdeep-python-dev` 自检 | 本地门禁绿，diff ≤400 行 | 回 G2/G3 |
| G4 | 独立验证 | `test-report.md` | `verifier` | 独立复跑，证据落盘，AC 逐条判定 | 退回 G3，记原因 |
| G5 | 评审 | `review.md` | `chipdeep-code-reviewer` | 无未解决阻断项 | 退回 G3 |
| G6 | 合并 | Draft PR → Ready | **人类** | CI 绿 + 1 人类批准 | 不合入 |
| G7 | 发布 | tag / 部署 | **人类** | 发布清单 + 观察窗口 | Agent 不执行 |

## 2. 谁不能批准什么

- `chipdeep-python-dev` 不能批准自己的 G4/G5（自证无效）。
- `verifier` 不能改代码来让验收通过；发现缺陷退回 G3。
- `chipdeep-code-reviewer` 只读；阻断项必须给文件/行/证据，否则视为无效评审。
- `team-leader` 不能同时是 G5 的评审人。
- Manager 不批准任何技术门；它只核对门是否走完。
- 人类是 G6/G7 的唯一签字人。

## 3. 证据规范（缺证据 = 未通过）

每个 AC 必须写成：

```text
命令：python tests/test_path_authority.py -v
结果：Ran 12 tests in 0.42s — OK
结论：AC-2 通过
```

禁止：`已测试`、`没问题`、`应该可以`、只贴截图不贴命令、贴了命令但没有输出结论。
skip 必须写理由（如"无 data/*.db，属预期 skip"），并由 G4 判定是否接受。

## 4. 返工与升级

- 返工必须写 `progress/<date>.md`：失败命令、完整报错首行、修复点、重跑结果。
- 同一任务最多 2 次返工；第 3 次必须人类重新定义范围（G0 重来）。
- 返工超过 2 次或单任务成本异常 → 人类复盘，不进下一个任务。

## 5. 时间与超时

| 场景 | 上限 | 超时动作 |
|:--|:--|:--|
| 单节点（G1–G5 任一） | 1 个工作日 | 标 `blocked`，Leader 上报 |
| 整个任务（G0–G5） | 1 天（简单修复） | 人类评估拆分 |
| DSH 任务执行 | 3600s（`AGENTTEAMS_DSH_TASK_TIMEOUT_SECONDS`） | 检查长测试是否合理，不要靠调大超时掩盖卡死 |

## 6. 与机器可读策略的关系

- 本文件是**流程口径**；`policies/permissions.yaml` 是**执行口径**（allow/ask/deny）。
- 两者冲突时以 `permissions.yaml` 的 `hard_denies` 为准，并立刻修本文件。
- 改动任一文件都必须同步另一份，并在 PR 描述里写明"权限变更"。
