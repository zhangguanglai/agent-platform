# 自动受理与派发：现状、缺口、启用方式

> 结论先说：`agent:ready` 标签**不会自己动**。今天平台里没有任何进程在看这个标签，
> 所以「打上标签 → 任务开始跑」之间缺一个触发器。本文件给出缺口的精确位置、
> 补齐用的两个脚本，以及怎么把它挂到 Windows 计划任务上。

## 1. 为什么现在是手动的

| 环节 | 现状 | 证据 |
|:--|:--|:--|
| 谁读 `agent:ready` | 只有 `scripts/intake.py` 读，且它是**人跑的 CLI** | `intake.py` 文件头自述「它是「人受理」不是「自动派发」」 |
| 有没有定时触发 | 没有 | 计划任务里无 intake 条目；`scripts/intake_poll.ps1` 只是本轮新增的**待注册**脚本 |
| 有没有 CI 触发 | 没有 | `.github/workflows/` 只有 `validate.yml`，只跑门禁，不跑 intake |
| Controller 会不会轮询 GitHub | 不会 | controller 里 `grep -r api.github.com` 无命中 |
| 标签能不能唤醒 Worker | 不能 | 标签只是 GitHub 元数据；Worker 由 Matrix 消息/任务扫描驱动 |

所以链路是：

```text
人打 agent:ready  ──(无触发器)──►  nothing happens
```

而不是：

```text
人打 agent:ready → intake → Manager → Leader → DAG → Worker
```

## 2. 补齐缺口：两个脚本

### 2.1 `scripts/intake_poll.ps1` —— 轮询并派发

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\intake_poll.ps1 -DryRun   # 只看不动
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\intake_poll.ps1           # 真派发
```

- 覆盖两个仓：`zhangguanglai/chip-deep → chip-deep`、`zhangguanglai/trading_agents → tradingagents`
- 每仓每次最多派 `--limit 2`，避免一次把积压全派出去
- 用 `intake.py --skip-dispatched` 保证**已派发过的 issue 不会因为收到评论而重复派发**
- 日志追加到 `logs/intake/YYYY-MM-DD.log`

### 2.2 `scripts/dispatch_watch.py` —— 发现「建了任务但没建 DAG」的卡死

```powershell
python scripts/dispatch_watch.py --minutes 10            # 只报告
python scripts/dispatch_watch.py --minutes 10 --apply    # 报告 + 唤醒归属 Worker
```

它判断「卡住」的条件：主任务 `planned/assigned`、**没有 room**、**没有任何子节点**、
且创建超过 N 分钟。命中就 `agt worker sleep` + `wake` 一次（唤醒会刷新 OTEL 环境变量与
Matrix 会话），并把证据写到 `evals/results/dispatch-watch-<ts>.json`。
退出码 `3` 表示有卡单，便于上层告警。

> 它**不会**自动以 Leader 身份代发 DAG。代发 DAG 会绕过 Leader 的拆解判断，
> 只应在人工确认后做（做法见 §4）。

## 3. 挂到计划任务

```powershell
schtasks /Create /TN "AgentPlatform intake poll" /SC MINUTE /MO 10 `
  /TR "powershell -NoProfile -ExecutionPolicy Bypass -File D:\MyWorkspace\agent-platform\scripts\intake_poll.ps1" `
  /F

# 立刻跑一次验证
schtasks /Run /TN "AgentPlatform intake poll"
# 看日志
Get-Content D:\MyWorkspace\agent-platform\logs\intake\$(Get-Date -Format yyyy-MM-dd).log -Tail 20
```

卸载：`schtasks /Delete /TN "AgentPlatform intake poll" /F`

**注册前先 DryRun 一次**，确认这一轮会派发哪些 issue —— 尤其是积压期，
`--limit 2` 之外的要靠多次轮询慢慢消化。

## 4. 卡住时的人工逃生口（仅限确认后使用）

任务停在 `planned`、`room_id=null`，且 `dispatch_watch` 唤醒无效时，可以让 Leader
容器使用它自己的身份提交 DAG：

```powershell
docker cp plan.json agentteams-worker-tradingagents-lead:/tmp/plan.json
docker exec agentteams-worker-tradingagents-lead agt task plan <main-task-id> `
  --file /tmp/plan.json --team tradingagents-squad
```

plan 的节点 schema：`{"id","assignedTo","spec","dependsOn"}`，
`assignedTo` 用 Worker 短名（如 `tradingagents-research-dev`）。
这个做法的代价是「拆解」这一步由人代劳，因此**先记一笔到 HANDOFF**，查明 Leader 为什么没接住。

## 5. 已知的上游缺口（自动化之后仍会遇到）

| 现象 | 位置 | 说明 |
|:--|:--|:--|
| `Message is not admitted for normal inference or tools` | `worker_matrix_state.py:264/267` | Leader 的 DSH 会话被粘住时，Manager 的交接消息无法准入，任务停在 `planned`。`dispatch_watch` 只能唤醒，不能修会话 |
| `Task recovery request failed (HTTP 401)` | Worker 内 `/var/run/secrets/agentteams/token`（JWT 1h） | 24h 后 token 过期，已用 `scripts/rotate_worker_tokens.py` 定时轮换兜住；recreate 之后要立即轮换 |
| 标签变化不触发任何东西 | GitHub 侧 | 这是本文件要解决的主因；修复方式是触发器，不是再加标签 |

## 6. 验收清单

```text
[ ] intake_poll.ps1 -DryRun 输出两个仓的 pull 结果，且已派发的 issue 显示 skip
[ ] dispatch_watch.py 在健康平台输出 "evidence -> ..." 且退出码 0
[ ] schtasks 注册后 10 分钟内日志有新行
[ ] 人为造一个卡单（不要真造），dispatch_watch 能报出 STUCK 并退出码 3
```


## 6. Matrix 429：登录被限流导致派发失败

**症状**：`intake.py --pull --apply` 抛 `HTTPError: HTTP Error 429: Too Many Requests`，重跑多次都一样。

**原因**：`matrix_send` 每次发送都重新 `/_matrix/client/v3/login`，Synapse 的 `rc_login` 配额（默认约 0.17 次/秒、突发 3）很快耗尽；发送本身（`rc_message`）反而还有余量。`Retry-After` 常是 30–120 秒。

**修复**（2026-12-09）：`scripts/smoke_task.py` 的 `matrix_send` 现在

1. 把 admin token 缓存到临时目录（30 分钟有效），正常路径不再登录；
2. 遇到 429 读取 `Retry-After` 退避重试（最多 6 次）；
3. `scripts/intake.py` 直接复用这个实现，不再维护第二份登录逻辑。

**排障提示**：429 持续时先看 `Retry-After`；它很大说明是登录配额而非消息配额，等一个周期即可，
不要靠"换个房间再试"绕过——那只会继续消耗登录配额。
