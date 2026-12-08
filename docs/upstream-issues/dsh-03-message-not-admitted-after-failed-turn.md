# Title

An ordinary task-handoff message poisons the leader session: `Message is not admitted for normal inference or tools`, and every later turn in that session fails the same way

## Labels

`bug` `session-recovery` `matrix-delivery` `task-handoff` `severity/high`

## 环境

| 项 | 值 |
|:--|:--|
| 镜像 | `agentteams-harness-deepseek:v1.2.9-p20`@`sha256:3cc50f2706e536e506329b4c27707ec8aaea8c9415f84efec400f96eb54c4282` |
| 部署 | Docker Compose；worker 由 controller 的 `agt worker wake` 拉起（本用例**没有**重启容器） |
| 触发 | Manager 在 intake 派发后建立主任务并把 handoff 消息投递到 Leader 的个人房间 |
| 平台 | AgentTeams controller v1.2.9 / contract `agentteams.io/v1beta1` |

## 症状

1. Manager 建好主任务（`task-45e51d8ab65a77eabb9d56d4f3259924`），`status=planned`、`room_id=null`，
   没有 DAG、没有节点；
2. Leader 日志里这一轮先开始、随后失败，并且**永久卡在失败态**：

```text
08:40:36 inference.begin  room=!e3XsABr4kMbPZ9hrDU…  session=session-…
08:40:37 tool.end        failed  Error: unknown tool "glob"   (UNKNOWN_TOOL)
08:40:38                  Error: Message is not admitted for normal inference or tools
08:40:38 turn.failed
08:40:39 matrix.poisoned_message_abandoned  event=$i2GyZiZpAM1L2v7O3mef4LEzQdEBVL9o1VgMBJY_S48
08:41:03 matrix.failed   worker runtime state changed
```

3. 之后对该会话/该房间再发消息，仍然是同一条 `Message is not admitted`，任务一直停在 `planned`。

## 复现（最小）

1. 任一 Worker 处于 `Running`，其个人房间正常（`agt worker sleep/wake` 后 worked 过一次）；
2. 从 Manager 房间触发一次 intake handoff（或直接向该 Worker 个人房间发 admin 消息）；
3. 让这一轮里出现一次工具名解析失败（例如提示词里要求 `glob`，而运行时装的是 `task` 工具集）；
4. 观察：`turn.failed` → `poisoned_message_abandoned`，主任务停在 `planned` 且 `room_id=null`；
5. 再发一条正常消息：同样报 `Message is not admitted`。

## 期望

- 一次 turn 失败不应该把**会话**变成不可用；至少应做到其一：
  - 抛弃该事件后允许下一条消息正常准入（并在日志/事件里留下“某条消息被丢弃”的可审计回执）；
  - 或把失败显式回报给任务系统（`task` 状态变成 `blocked`），而不是静默停在 `planned`；
- 错误文案应说明**是哪条消息**、**要求什么 state**、**当前 state 是什么**。

## 实际

- 失败点：`/opt/agentteams/scripts/lib/worker_matrix_state.py:264` 的 `message_current()`，
  在 `:267` 抛 `RecoveryConflict("Message is not admitted for normal inference or tools")`；
  该分支要求 `execution.state == "active"` 且 `recovery == "resume"`，但事件里两者都不满足；
- 这条异常没有把任务状态推给 controller，任务停在 `planned`；
- 重新投递同一事件仍走同一分支（`poisoned` 标记未清理），于是永久失败。

## 证据

- controller：`agt get tasks -o json` 中主任务 `status=planned`、`room_id=null`；
- worker：`/var/log/agentteams/workers/<name>/runtime.log` 的上述 6 行；
- 事件：`runtime/matrix/events/$i2GyZiZpAM1L2v7O3mef4LEzQdEBVL9o1VgMBJY_S48.json`，
  `execution.state` 为 `active/cancelled/completed` 混杂，`recovery` 字段缺失；
- 旁证：同一 squad 的另一个 worker 在同一窗口内也有过 `inference.failed` +
  `turn.failed`，但它的主任务仍在推进 —— 说明触发条件与“该 worker 会话内的 pending/native 操作”相关。

## 影响

- **静默丢任务**：intake 派发看起来成功（Manager 回执正常），但任务永远不开始，没有任何告警；
- 需要人工 `agt worker sleep/wake` 或重建容器才能恢复（rebuild 会换 boot_id，副带刷新 token）。

## 我们目前的绕行

1. 重建该 Worker 容器（`agt update worker --name <n> --image <same>`）——新 boot_id 后消息可正常准入；
2. 对已经挂住的主任务，以 Leader 身份 `agt task plan` 代发 DAG；
3. `scripts/dispatch_watch.py` 检测 `planned + 无 room + 无子节点` 的卡单并尝试唤醒；
4. 轮询脚本对已派发 issue 加 `--skip-dispatched`，防止重复登记（本次实测：同一 issue 被重复登记成两个主任务）。
