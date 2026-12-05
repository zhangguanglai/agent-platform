# Title

Assigning a task node to a Sleeping worker does not start it (and nothing wakes it)

## Labels

`bug` `task-orchestration` `worker-lifecycle` `severity/high`

## 环境

| 项 | 值 |
|:--|:--|
| AgentTeams controller | v1.2.9（`agentteams-embedded:v1.2.9`，`sha256:d21b3cb205bc1ba363ed2f043bb5f21b9bcb947a63e88a5ac115196c2be93d3e`） |
| Dashboard | v1.4.4 classic |
| Manager | deepseek-harness `agentteams-harness-deepseek:v1.2.9`（`sha256:1c33512204a6cb6e841a91c4ca1a4b2c60279625d70672f029ed83b0d39f99e9`） |
| Worker runtime | DeepSeek Harness（同镜像） |
| Contract | `agentteams.io/v1beta1`（controller `/api/v1/version` 返回 `agentteams.io/v1beta1`） |
| 部署 | Docker Compose 单机，Worker 空闲 6 小时后容器 `Exited (0)`，`agt get workers` 显示 `phase=Sleeping` |

## 症状

平台把空闲 Worker 缩容到 `Sleeping` 是预期行为。问题是：**当 Manager/Leader 把任务节点分配给
一个 Sleeping 的 Worker 时，平台既不会唤醒它，也不会把节点标成失败**，节点就一直停在
`assigned`，直到有人手动唤醒。

### 复现步骤

1. 让所有 Worker 空闲到 `Sleeping`：

   ```sh
   agt get workers            # 5 个 Worker 均为 phase=Sleeping，容器 Exited (0)
   ```

2. 以人类身份向 Manager 房间发一条任务请求（或由 Manager 收到请求）。

3. 观察 Manager 建主任务、Leader 拆 DAG：

   ```sh
   agt get tasks -o json      # 出现主任务，status=planned → assigned
   agt task get <task-id> --team <team>
   # nodes: [{ id: "inspect", assignedTo: "@repo-analyst:...", status: "assigned" }, ...]
   ```

4. 观察 20 分钟以上：`docker ps` 里没有 `agentteams-worker-repo-analyst`，
   `agt get workers` 仍是 `Sleeping`，节点一直 `assigned`。

### 期望

- 节点被分配时，平台自动唤醒目标 Worker（等价于自动执行 `agt worker wake --name <worker>`）；
- 或者至少立刻把节点标成 `blocked`/`failed` 并给出原因，让 Leader 能感知；
- 现在两者都没有：状态是“已分配”，现实是“没人干”，且没有任何超时/告警。

### 实际

手动唤醒后立刻恢复正常：

```sh
agt worker wake --name repo-analyst
# phase: Running → Ready；随后 Worker 收到节点并开始执行
```

也就是说能力是有的，只是分配路径没有触发它。

## 相关证据

- `agt get tasks -o json`：主任务 `task-64ec0d8857e2943f3aba30e02af624b1`，
  节点 `exec-957c3e9dc1e25e21768777c43bdb7a93`（inspect → repo-analyst）停在 `assigned`，
  另有一节点 `exec-14df7e56dee5900258e38cb76908a625`（verify → verifier）永远 `planned`。
- 该主任务在 08:27:23Z 由 Manager 创建，Leader 08:27:36Z 建好 DAG；到 08:50Z 仍无任何 Worker 活动。

## 影响

任何“空闲即缩容”的部署都会在第一次无人值守派发时卡死。对一个号称可编排的任务系统，
这等于把“Human-in-the-loop”变成了“必须有人看着”。

## 我们目前的绕行

1. Leader 提示词要求派发前 `agt worker wake --name <w>` + `agt worker wait-ready --name <w>`；
2. `scripts/smoke_task.py --prewake` 在派发前批量唤醒；
3. `scripts/closure_watch.py` 定时对账，发现 `assigned` + `Sleeping` 就报警并唤醒。
