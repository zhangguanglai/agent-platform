# 需求：queue: 解决「清完 pending 又被回填」的陈旧条目

- 来源：zhangguanglai/agent-platform#23 — https://github.com/zhangguanglai/agent-platform/issues/23
- 任务 ID：（未指定，需在 issue 里用 TASK-xxxx 补齐）
- 提出者：zhangguanglai
- 标签：agent-task, agent:ready, agent:local
- 进入时间：2026-12-06T12:06:14+00:00

## 目标

（未填写）

## 范围

（未填写）

## 验收标准

- AC-1：对 5 个 Worker 执行 `--prune-events` 后，`release_stale_pending.py` dry-run 10 分钟内显示 pending 不回升。
- AC-2：清理后向任一 Worker 个人房间发消息，2 分钟内出现 `inference.begin`。
- AC-3：`matrix.pending_dropped` 日志可 grep 到，且不含 `task_notification`。
- AC-4：`build_patched_image.py --check` 通过，补丁 sha256 写进 `patches/README.md`。

## 风险与回滚

（未填写）

<details><summary>原始 issue 正文</summary>

## 目标

p6 之后新消息能正常派发，但 `state.json` 的 `pending` 会在 `agt worker wake` 后回填旧条目，
导致每个房间长期挂着已终结的输入。目标是让陈旧条目自动退出队列，而不是靠 `release_stale_pending.py`
反复手工清。

## 范围

- `patches/`：新增 `0005-matrix-bridge-drop-terminal-pending.patch`（在 `pending_sources` 里对
  `execution.state in {cancelled, completed}` 且超过阈值的条目做剔除并记 `matrix.pending_dropped`）。
- `scripts/release_stale_pending.py`：增加 `--prune-events`，删除对应 event 文件（默认只清 pending）。
- `runbooks/incident.md` §9：更新「清队列只是降噪，不再是常规步骤」。

## 验收标准

- AC-1：对 5 个 Worker 执行 `--prune-events` 后，`release_stale_pending.py` dry-run 10 分钟内显示 pending 不回升。
- AC-2：清理后向任一 Worker 个人房间发消息，2 分钟内出现 `inference.begin`。
- AC-3：`matrix.pending_dropped` 日志可 grep 到，且不含 `task_notification`。
- AC-4：`build_patched_image.py --check` 通过，补丁 sha256 写进 `patches/README.md`。

## 风险与回滚

误删 event 会丢失可恢复的输入；默认 dry-run，`--prune-events` 需显式指定，且先备份到 `.tmp/backups/`。
回滚：`agt update worker --image` 指回上一版镜像。

</details>

## 边界

- 只写 `ai/<task-id>-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
