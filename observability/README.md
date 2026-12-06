# 可观测性

> 目标：任务失败时能在 **5 分钟内**回答"卡在哪个门、谁在做、证据在哪、花了多少 token"。
> 本仓定义**看什么、在哪看、什么算异常**；追踪后端（Langfuse）的部署文件在
> [`tracing/`](tracing/README.md)，本机自建、不提交任何凭据。

## 1. 三个观测面

| 面 | 位置 | 看什么 |
|:--|:--|:--|
| 业务闭环 | 业务仓 `.agent/tasks/<task>/` | 卡在哪个门、证据是否齐全、返工次数 |
| 编排运行 | Dashboard `http://127.0.0.1:13000` Trace | 模型/工具调用、token、耗时、失败步骤 |
| 容器健康 | `docker ps` / `docker logs` | 重启次数、OOM、E2EE/认证错误 |

## 2. 必看指标

| 指标 | 来源 | 健康值 | 异常动作 |
|:--|:--|:--|:--|
| Worker Running 数 | `agt get workers` | 5/5 | 少一个查 `docker logs` |
| `skillWarnings` | `agt get workers -o json` | 空 | 非空 = 技能名对不上，重新 apply |
| Team `leaderReady` | `agt get teams -o json` | true | false 查 Leader 容器与 Matrix 房间 |
| Manager `ready` | `agt get managers -o json` | true（切 DSH 后） | false 时先 `docker logs agentteams-manager`；已知 QwenPaw 运行时会长期 false |
| 单任务 token | Dashboard Trace | 可解释即可 | 异常高 → 查是否反复重试/上下文膨胀 |
| 一次验收通过率 | `result.md` 汇总 | ≥70% | 连续 3 个任务 <50% → 停下复盘 |
| 返工次数 | `result.md §4` | ≤1.2 均值 | ≥2 次即人类复盘 |
| 证据完整率 | 抽查 `acceptance.md` | 100% | 缺证据即判未通过 |

## 3. 日志命令

```powershell
docker logs agentteams-controller --tail 200
docker logs agentteams-worker-dev-lead --tail 100
docker logs agentteams-manager --tail 100

# 只看失败
docker logs agentteams-worker-python-dev 2>&1 | Select-String -Pattern "ERROR|panic|E2EE|failed"
```

## 4. Trace 使用

追踪后端是本机自建的 **Langfuse v4**（4.94.0，见 [`tracing/README.md`](tracing/README.md)）。
Worker 的 OTel 由 Controller 下发环境变量，**直接 OTLP 打到 Langfuse**，中间没有 Collector。
v4 以 `dual` 写模式运行：旧表继续写、`/api/public/traces` 等旧读 API 保持可用，同时新 `events_full` 表也在长。
**Collector Headers 必须带 `x-langfuse-ingestion-version: 4`**，否则只有旧表被写、v4 新表恒为 0。

```powershell
# 1) 平台侧：按团队/会话/任务查（数据来自 Langfuse）
docker exec -i agentteams-controller agt tracing list --team chipdeep-squad --limit 10
docker exec -i agentteams-controller agt tracing task --team chipdeep-squad --limit 5

# 2) 直接查 Langfuse API（凭据在 observability/tracing/.env，勿打印）
curl.exe -s -u "$pk:$sk" "http://127.0.0.1:3030/api/public/traces?limit=5"

# 3) 浏览器：Langfuse UI（项目 chip-deep）
#    http://127.0.0.1:3030
#    Dashboard 页面：http://127.0.0.1:13000/#console/governance/tracing（需管理员登录）
```

判读顺序：**会话 → 工具调用 → 模型输出 → 环境错误**。
只看到模型输出没有工具调用，通常意味着 Agent 在"背答案"而不是执行。

Trace 的 `metadata` 里可以直接按 `agentteams.worker.name` / `agentteams.team.id` /
`agentteams.event.id` 关联到 Matrix 事件与任务，文件名里的 room id 也能对上。
一个 turn 的正常覆盖是 `agentteams.telemetry.coverage = "turn,model,tool"`。

## 5. 告警口径（人工代行）

当前没有自动告警，用 `scripts/smoke.py` 定时跑（计划任务 / CI 定时）：

- 任一 FAIL → 立刻看；
- `manager ready=false` 属已知 WARN，不要因此报警；
- 连续两次 FAIL 同一项 → 开任务修，不要靠人工重启续命。

## 6. 隐私与合规

- Trace 与日志里不得出现真实 Key、账户、行情明细。
- 排查需要贴日志时，先脱敏（`sk-`、`ghp_`、邮箱、账户 ID）。
- 任务证据落盘到业务仓，不落到本仓（平台仓不放业务数据）。

## 7. 追踪后端运维要点（踩过的坑）

| 症状 | 原因 | 处理 |
|:--|:--|:--|
| `/api/public/projects` 返回 `Invalid credentials` | `api_keys.fast_hashed_secret_key` 与 `.env` 的 `LANGFUSE_SECRET_KEY` 不一致 | 用 `sha256(secret)` 小写十六进制更新该行，见下方命令 |
| 容器里没有 `LANGFUSE_INIT_ORG_ID` | compose 里该键被注释合并掉 | 键必须独立成行；init 只在启动时对空库生效 |
| `POST /api/v1/observability/apply` 返回 409 | 缺 `revision`（配置已变更） | 先 `GET /config` 取 `revision` 再 apply |
| Worker 已 `configured` 但无 OTEL 变量 | 配置只对"重建后的"容器生效 | `agt worker sleep` → `wake`，或用 `apply` 里的重建 |
| Dashboard tracing 页空白 / 401 | 需要管理员会话（level=3）；直连伪造头会被中间件剥掉 | 用管理员账号登录 Dashboard 后再看页面 |
| v4 起来了但 `events_full` 恒为 0 | Collector Headers 缺 `x-langfuse-ingestion-version: 4` | 补头 → `PUT /config` → `POST /apply` → Worker 重建 |
| 5 个 `v4_step_*` background migration 一直未完成 | 历史回填被 `LANGFUSE_BACKGROUND_MIGRATION_V4_ENABLE_HISTORIC_BACKFILL=false` 关着 | 属预期；要回填先备 3× ClickHouse 磁盘 |

对齐密钥（本机自建环境的兜底，不是常规流程）：

```powershell
cd observability/tracing
$sk = ((Select-String -Path .env -Pattern '^LANGFUSE_SECRET_KEY=').Line -split '=',2)[1]
$pk = ((Select-String -Path .env -Pattern '^LANGFUSE_PUBLIC_KEY=').Line -split '=',2)[1]
$h = [System.BitConverter]::ToString(
  [System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($sk))
).Replace('-','').ToLower()
docker exec agentteams-tracing-postgres-1 psql -U postgres -c "update api_keys set fast_hashed_secret_key='$h' where public_key='$pk';"
```

追踪栈与平台是**两个独立的 compose**：`docker compose -f observability/tracing/docker-compose.yml up -d`
只起 Langfuse 依赖的 7 个服务（postgres/clickhouse/redis/minio/minio-init/langfuse-web/langfuse-worker），
不随 `agentteams` 栈自动启动；机器重启后需要手动拉起（两个栈都是 `restart: unless-stopped`，只要容器没被删就会自启）。
