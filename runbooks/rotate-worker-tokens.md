# Worker token 轮换

## 背景

`agentteams-controller` 为每个 worker 签一个 service-account JWT，写在
`/var/run/secrets/agentteams/token`（docker volume `agentteams-worker-<name>-auth`）。
JWT 的 `exp - iat = 3600` 秒，**容器存活期间没有任何组件续期**。

token 过期后：

- `lib/task_recovery.py` 的恢复请求恒 `HTTP 401`；
- `matrix_bridge` 卡在同一条 pending 上反复重试；
- worker 表面 `Running`，实际不再接收新消息（HANDOFF §6.1 第 35 条）。

实测：`agt worker sleep/wake` 复用同容器同卷，token 不变；
`agt update worker --name <w> --image <当前镜像>` 重建容器才会签新 token。

## 脚本

```powershell
# 只看状态，不改动
python scripts/rotate_worker_tokens.py --dry-run

# 余量 < 15 分钟才重建，每次最多 2 个
python scripts/rotate_worker_tokens.py --apply --threshold 900 --max-per-run 2

# 只处理一个 worker
python scripts/rotate_worker_tokens.py --apply --workers chipdeep-lead
```

脚本输出 JSON（`--output` 落盘），每个 worker 一条：

| 字段 | 含义 |
|:--|:--|
| `exp` / `remaining_s` | token 到期时间与剩余秒数 |
| `state` | `fresh` / `expiring` / `expired` |
| `action` | `would-refresh` / `refreshed` / `deferred-active-task` / `skipped-active-task` |

安全阀：

- 默认 dry-run，只有 `--apply` 才会重建容器；
- 团队有 `in_progress` 任务时：`--force` 下仍会等到剩余不足 `--busy-floor`（默认 900 秒）才重建，先把在跑的会话让完；不加 `--force` 则整体跳过；
- 只重新签 token，不碰任务数据、不碰业务仓库；
- 只打印 `exp`，不打印 token 内容。

## 调度

计划任务 `AgentPlatform-RotateWorkerTokens`，每 15 分钟执行 `scripts/rotate_worker_tokens.cmd`（用 `.cmd` 包一层，避免 Task Scheduler 解析嵌套引号）：

```cmd
python scripts\rotate_worker_tokens.py --apply --force --threshold 2400 --busy-floor 900 --max-per-run 2 --output logs\token-rotate\last.json >> logs\token-rotate\token-rotation.log 2>&1
```

```powershell
schtasks /Query /TN "AgentPlatform-RotateWorkerTokens" /V /FO LIST
schtasks /Run   /TN "AgentPlatform-RotateWorkerTokens"
schtasks /Delete /TN "AgentPlatform-RotateWorkerTokens" /F
```

日志看 `logs\token-rotate\last.json`（`applied[].ok=true` 且 `exp_after > exp_before` 才算刷新成功）和 `logs\token-rotate\token-rotation.log`。

> 2026-12-10 实测：任务确实存在且每 15 分钟在跑，但旧命令没有 `--force`，团队一有 `in_progress` 就全被 `skipped-active-task`，100 分钟后 token 过期、11 个 Worker 全部 401。现在默认 `--force --threshold 2400`，靠 `--busy-floor` 避免打断短任务。

## 判据

- `python scripts/rotate_worker_tokens.py` 里不应长期出现 `expired`；
- worker 日志里不应再出现成片的
  `matrix.failed: Task recovery request failed (HTTP 401)`；
- 刚被刷新的 worker 会短暂重启一次（重建容器），其会话上下文随之重置，这是有意的取舍。

## 根因级修复（未做）

controller 的 token 有效期由 `AGENTTEAMS_AUTH_TOKEN_EXPIRATION_SECONDS` 控制（默认 3600）。
把它调到小时级以上、或让 controller 在容器存活期间滚动刷新 token volume，才是根因修复；
那需要重建 controller 容器或等上游，超出本仓「不改上游」的边界，故先用本脚本兜底。
