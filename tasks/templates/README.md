# 任务模板

每个任务在业务仓的 `.agent/tasks/TASK-xxxx-<slug>/` 下生成这 7 个文件：

| 文件 | 谁写 | 门 |
|:--|:--|:--|
| `spec.md` | `chipdeep-repo-analyst` | G1 |
| `acceptance.md` | `chipdeep-repo-analyst` | G1 |
| `plan.md` | `chipdeep-python-dev` / Leader | G2 |
| `progress/<date>.md` | 执行者 | G3 |
| `test-report.md` | `verifier` | G4 |
| `review.md` | `chipdeep-code-reviewer` | G5 |
| `result.md` | Team Leader | G5 后 |

## ID 与分支

- 任务 ID：`TASK-0004`（四位递增）；目录名：`TASK-0004-short-slug`。
- 分支名：`ai/task-0004-short-slug`（小写、kebab-case）。
- 一个任务一个分支、一个 Draft PR。

## 使用顺序

1. 复制模板到任务目录，把 `<...>` 占位符替换干净——**留占位符视为未完成**。
2. 每道门只改自己负责的文件，不改别人的结论。
3. 证据必须带命令与输出摘要（见 `policies/approval-matrix.md` §3）。
