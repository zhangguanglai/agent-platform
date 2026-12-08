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

## 第二次复现（同一模式，另一个 Leader）

- 时间 `2026-12-08T09:12Z`，对象 `chipdeep-lead`（与上一次的 `tradingagents-lead` 不同团队、不同 worker，镜像同为 `v1.2.9-p20`）。
- 序列完全一致：

```text
09:12:08  tool.begin   glob
09:12:11  tool.end     failed  Error: unknown tool "glob"  (UNKNOWN_TOOL)
09:12:11  turn.failed  Error: Message is not admitted for normal inference or tools
```

- 房间 `!cOvkMewacwNq1LJ78B:matrix-local.agentteams.io:18080`，事件 `$i2Gy…` 之外对应 `recovery:c9a6f71dbf188fd8ca4d03187769ea904e6f884810fa0c9cd1885570711b65e9`。
- 这次**没有重启容器、没有升级镜像**，只是一轮普通 handoff 加一次工具名解析失败——进一步确认触发器是「回合内出现失败的/未知的工具调用」，而不是容器生命周期事件。
- 两个 Leader 在同一小时内各自命中一次，说明该路径不是偶发竞态；只要模型尝试调用运行时不存在的工具（`glob` 在 `deepseek-flash` 的 Leader 工具集里没有），会话就会进入不可准入状态。

## 影响

- **静默丢任务**：intake 派发看起来成功（Manager 回执正常），但任务永远不开始，没有任何告警；
- 需要人工 `agt worker sleep/wake` 或重建容器才能恢复（rebuild 会换 boot_id，副带刷新 token）。

## 我们目前的绕行

1. 重建该 Worker 容器（`agt update worker --name <n> --image <same>`）——新 boot_id 后消息可正常准入；
2. 对已经挂住的主任务，以 Leader 身份 `agt task plan` 代发 DAG；
3. `scripts/dispatch_watch.py` 检测 `planned + 无 room + 无子节点` 的卡单并尝试唤醒；
4. 轮询脚本对已派发 issue 加 `--skip-dispatched`，防止重复登记（本次实测：同一 issue 被重复登记成两个主任务）。


## 第三个触发条件：工具返回业务错误也会中毒（2026-12-08T10:14Z，chipdeep-lead）

同一天在 chipdeep-lead 上又拿到一条不同入口的完整序列：没有 unknown tool，而是 gt task plan 返回业务错误。

`	ext
10:12:41 chipdeep-lead  inference.begin   recovery:16311d3e…
10:14:44 chipdeep-lead  tool.end failed   Error: task plan does not match the admitted handoff
10:15:23 chipdeep-lead  tool.end failed   Error: Message is not admitted for normal inference or tools
10:15:24 chipdeep-lead  turn.failed       Message is not admitted for normal inference or tools
10:15:26 chipdeep-lead  matrix.poisoned_abandon_failed  {"message": "backfill or verify the room's missing history before new inference"}
`

触发条件比第一次更宽：**任何一次工具返回非成功结果**（不只是解析不到的工具名）都会让该轮后续工具全部不可准入。
本次的直接原因是控制器把**已被取消任务**的 recovery 事件重放进 Leader 房间，Leader 用旧的 handoff 去 	ask plan 必然不匹配。

## 复现后的处置结论（供上游参考）

- 清 
untime/matrix/state.json 的 pending **无效**：恢复事件由控制器重放，下一次轮询又会填回来。
- 改 
ooms.<roomId>.through 游标 **无效**：准入判断在服务端执行记录（message_current → _message_owned），与消费游标无关。
- 走 bridge 自带的放弃路径（matrix.message_cancel）被服务端拒绝：ackfill or verify the room's missing history before new inference。
- 结论：一旦命中，该房间的会话没有自愈路径；当前唯一可用的恢复手段是**上游修复**（工具错误不得污染后续轮次；取消任务的 recovery 不得重放）。
