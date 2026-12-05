# Title

After an out-of-band restart the worker session is unrecoverable: `Message is not admitted` / Matrix 401, and resending the message hits the same error

## Labels

`bug` `session-recovery` `matrix-delivery` `severity/medium`

## 环境

| 项 | 值 |
|:--|:--|
| 镜像 | `agentteams-harness-deepseek:v1.2.9`（`sha256:1c33512204a6cb6e841a91c4ca1a4b2c60279625d70672f029ed83b0d39f99e9`） |
| 部署 | Docker Compose；Worker 容器由 controller 的 `agt worker wake` 启动 |
| 触发 | Worker 容器不是经 `agt worker wake`、而是被 `docker restart` / 手工 `docker start` 拉起 |

## 症状

两种失败，来自同一根因：

1. 会话恢复：Worker 日志出现
   `Message is not admitted` 或 `context unavailable`，`inference` 无法开始；
2. Matrix 投递：日志每 2 秒重试一次
   `matrix.failed :: Task recovery request failed (HTTP 401); read the current Task before retrying`
   —— 401 是 token 与 Matrix 侧会话状态不一致，重试不会自愈。

更麻烦的是：**把同一条消息再发一次，会再次命中同一条毒消息**（`Message is not admitted`），
于是“重发”这个最自然的恢复动作反而让情况更糟。

## 复现

1. Worker 处于 `Running`（由 `agt worker wake` 启动）；
2. 直接 `docker restart agentteams-worker-<name>`（或 `docker start` 一个已 `Exited` 的容器）；
3. 观察日志：`matrix.failed ... HTTP 401`，随后 `Message is not admitted`；
4. 从 Leader/Manager 侧对同一 Worker 重发消息 → 再次 `Message is not admitted`。

## 期望

- 容器重启后能自愈地重建 Matrix 会话（重新登录/续期），而不是进入 401 死循环；
- 收到无法受理的消息时，应显式丢弃该消息并清除会话中的引用（或让调用方看到可重试的错误），
  而不是让“重发”永远命中同一条毒消息；
- `docker restart` 与 `agt worker wake` 两条启动路径的行为应一致（后者正常）。

## 影响

一旦有人（或运维脚本、Watchtower）用 `docker restart` 拉起 Worker，该 Worker 就进入
“在跑但收不到活”的状态：`phase=Running`、`containerState=running`，但没有任何任务能进来。
平台状态看起来完全健康，这是最坏的一类故障。

## 我们目前的绕行

1. runbook 明确：**只能用 `agt worker wake --name <w>` 启动 Worker**，禁止 `docker start/restart`；
2. 恢复流程：`agt worker sleep --name <w>` → `agt worker wake --name <w>`（重建会话）→
   `agt worker wait-ready`，**不重发原消息**；
3. `scripts/closure_watch.py` 把 `matrix.failed` / `turn.failed` 归为 `turn_failed` 并报警；
4. `scripts/smoke_task.py` 在派发前检查 Worker 最近 30 分钟日志是否出现 `matrix.failed`，命中则跳过并提示人工处理。
