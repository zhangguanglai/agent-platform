# AgentTeams：`verify` 模式的事件永不放弃，个人房间消息长期占位

- **组件**：`agentteams` v1.2.9（`matrix_bridge.py` / `worker_matrix_state.py`）
- **严重度**：高（消息不丢，但工作能力等于停摆；日志上表现为「健康空闲」）
- **发现环境**：`agentteams-harness-deepseek:v1.2.9@sha256:1c335122…`，controller `v1.2.9@sha256:d21b3cb2…`

## 现象

Leader（`dev-lead`）的个人房间里有 `@manager` 发来的 handoff 消息，进程健康、`/healthz` 正常、
`agt get workers` 显示 `Running`，但 `docker logs` 里除 `runtime.ready` 外**没有任何** `inference.begin`。
消息确实被 ingest 进 `runtime/matrix` 的输入队列（`pending` 持续增长）。

## 根因

1. `WorkerMatrix.message_claim()` 对已存在 `started` operation 的事件返回 `recovery="verify"`；
2. `recover_message()`（`matrix_bridge.py:866`）只处理 `deliver` 与 `resume`，
   `if mode != "resume": return` 把 `verify` **静默**丢掉，不写任何日志；
3. 主循环每 5 秒重新派发同一事件，形成无限空转 —— 外部看是「健康但不动」。

## 复现

与 `agentteams-03` 同一复现路径。补丁后可直接观察 `matrix.verify_abandoned` 事件：

```text
matrix.verify_abandoned room_id=!9gA0L4X… event_id=$TkVDQri4… operation_state=started
```

## 期望行为

三种选择之一，且必须留痕：

1. `verify` 模式进入验证收尾（`message_pending_tools` / `message_finish_tools`），让事件变终态；
2. 无法验证时**明确放弃**并记录事件（我们目前打的补丁）；
3. 至少把跳过原因写进结构化日志，让运维能看到「有一个输入被永久搁置」。

## 我们的现状

- 已打 L2 补丁（`patches/0001..0003`），灰度到 `dev-lead`：
  `matrix.verify_abandoned` 与 `matrix.poisoned_message_abandoned` 均按预期触发。
- **仍未闭环**：controller 把已终态的 execution 继续留在 `pending`（返回
  `{"message":"message execution is terminal"}`），补丁只能逐条放弃，队列无法整体前进。
  也就是说，这一层还需要 controller 在 reclaim 时释放陈旧 pending。
