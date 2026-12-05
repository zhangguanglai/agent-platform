# Title

Execution node status is never written back: worker finishes, `agt task get` still reports `assigned`

## Labels

`bug` `task-orchestration` `state-sync` `severity/high`

## 环境

| 项 | 值 |
|:--|:--|
| AgentTeams controller | v1.2.9（`agentteams-embedded:v1.2.9`，`sha256:d21b3cb205bc1ba363ed2f043bb5f21b9bcb947a63e88a5ac115196c2be93d3e`） |
| Manager | deepseek-harness `v1.2.9`（`sha256:1c33512204a6cb6e841a91c4ca1a4b2c60279625d70672f029ed83b0d39f99e9`） |
| Worker runtime | DeepSeek Harness |
| Contract | `agentteams.io/v1beta1` |

## 症状

Worker 实际已经执行完一个节点，但 `agt task get` 里该节点始终是 `assigned`：

- Worker 日志完整：`ready → task begin → WorkingState(executing) → tool begin … → result`；
- `agt task get <task-id> --team <team>` 的 `nodes[].status` 仍为 `assigned`；
- 主任务 `status` 也停在 `assigned`，`notifications.handoff` 不会推进。

结果是**平台自身不知道任务完成了**：Manager 看到“没有活动任务”，Leader 看到“还在执行”，
人看到“卡住了”。三者看到的不是同一个现实。

### 复现步骤

1. Worker `Running`，派发一个 `assignedTo` 明确的节点；
2. 该 Worker 完成节点、产生 `result`（日志可见）；
3. 立刻查询：

   ```sh
   agt task get <task-id> --team <team>     # nodes[].status 仍是 assigned
   ```

4. 再等 10 分钟以上，状态不变。

### 期望

节点状态由执行侧驱动：`assigned → running`（Worker 开始）→ `completed`（Worker 提交结果），
`turn.failed` / `inference.failed` 应把节点标成 `failed` 并触发 Leader 的返工逻辑。

### 实际

执行侧只在自己的会话/日志里推进，没有把状态写回控制面；失败也一样（`inference.failed` 后
节点永远 `assigned`，Leader 收不到任何信号，只能靠人工 `docker logs` 发现）。

## 相关证据

- 2026-12-05 08:29:59Z 首轮：节点 `inspect`（repo-analyst）在 `inference.failed` 之后仍为 `assigned`，
  且再无后续状态变化；`docker logs` 里有 `"interruptedReason":"DeepSeek Harness task failed ..."`。
- 2026-12-05 09:35Z 次轮：Worker 日志出现 `task.begin` + `inference.begin`，5 分钟后 `agt task get`
  仍显示 `main=assigned`、`node=assigned`；同一时刻 Worker 房间里有 Leader 的催办消息。

## 影响

- 任何“以平台状态为准”的调度、超时、告警全部失效；
- 收口（handoff / 验收 / 看板）无法自动化，必须人工读日志；
- 与“派发不唤醒”叠加后，故障表现为“静默卡死”，极难排查。

## 我们目前的绕行

`scripts/closure_watch.py` 定期把“节点状态”和“Worker 日志里的真实活动”对账，把不一致的节点
分类为 `no_progress` / `turn_failed` 并报警；`scripts/smoke_task.py` 以 Worker 日志出现
`execution ... completed` 作为完成判据，而不是以平台状态为判据。
