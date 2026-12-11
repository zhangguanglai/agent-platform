# 本机追踪栈（Langfuse v4）

平台自带的 Tracing 页面只负责**展示和配置**，不提供存储：Controller 保存可观测配置，
Worker 通过 OTLP 把 span 发出去，Dashboard 查 Langfuse。三者缺一，页面就是空的。

这个目录补齐本机缺的存储层。**Worker 的 OTLP 先到本目录的 OTel Collector，再由它按
`service.name` 分流到两个 Langfuse 项目**（Controller `mode=collector`，Collector 地址
`http://agentteams-otel-collector:4318`）。Collector 负责鉴权头、脱敏、持久化队列与
fail-closed 路由，细节见 `otel-config.yaml` 顶部注释；为什么不让 Worker 直连见本文
「两个应用、两个 Langfuse 项目」一节。

## 版本与升级（v3 → v4）

当前镜像：`langfuse/langfuse:4`（4.94.0）、`langfuse/langfuse-worker:4`、
`clickhouse/clickhouse-server:25.12`（25.12.11.4）、`postgres:16-alpine`、`redis:7-alpine`。

v4 的前置条件（官方 `upgrade-v3-to-v4`）：ClickHouse **≥ 25.12**、PostgreSQL ≥ 15（推荐 16）、Redis ≥ 7.0。
本次升级按官方三步走，每一步都保持可运行：

1. **升基础设施**：先备份（`backups/clickhouse-*.tgz`、`backups/pg-*.dump`），把 ClickHouse 换到 25.12，
   等 `healthy`、`SELECT version()` = `25.12.11.4`，并确认 v3 的 web 仍能读旧 trace。
2. **升服务**：web/worker 换 `:4`，写模式保持 `dual`。compose 里已固化这四个变量：
   `LANGFUSE_MIGRATION_V4_WRITE_MODE=dual`、`LANGFUSE_MIGRATION_V4_NATIVE_OTEL_BEHAVIOUR=dual_write`、
   `LANGFUSE_BACKGROUND_MIGRATION_V4_ENABLE_HISTORIC_BACKFILL=false`、`LANGFUSE_MIGRATION_V4_ALLOW_PREVIEW_OPT_IN=true`。
   启动时自动跑 ClickHouse 迁移（新增 `events_full` / `events_core` / `topics` / `billable_events` 等表）。
   `dual` 下旧表继续写，读 API（`/api/public/traces`）保持可用，`agt tracing` 不受影响。
3. **切新数据模型**：暂不切 `events_only`。历史回填（`v4_step_2/3/4`）先关着，等 dual 稳定后单独打开；
   打开前需准备约 **3× ClickHouse 磁盘**。**注意**：不做回填时这几个 background migration 会一直显示未完成，属预期。

**关键一点**：`dual` 模式下，只有带 `x-langfuse-ingestion-version: 4` 头的写入才会落到 v4 的 `events_full`，
否则只写旧表、`events_full` 一直是 0。所以平台的 Collector Headers 里必须同时带这个头：

```text
Authorization=Basic <base64(pk:sk)>,x-langfuse-ingestion-version=4
```

实测：加头前后 `events_full` 从 0 → 76，旧读 API 的 `traces` 同步增长（dual write 回写旧表）。

**回滚到 v3**（官方说明）：v4 迁移后不能只换回 `:3` 镜像。需在 v4 容器内执行

```bash
cd /app/packages/shared && migrate \
  -source file://clickhouse/migrations/unclustered \
  -database "${CLICKHOUSE_MIGRATION_URL}?x-multi-statement=true&x-migrations-table-engine=MergeTree" \
  goto 37
```

再换回 `langfuse/langfuse:3` / `langfuse-worker:3` 与 `clickhouse/clickhouse-server:24.3`。

## 组成

| 服务 | 作用 | 地址 |
|:--|:--|:--|
| `langfuse-web` | Langfuse UI + 查询 API + OTLP 入口 | 容器内 `http://agentteams-langfuse-web:3000`；浏览器 `http://127.0.0.1:3030` |
| `langfuse-worker` | 异步写入 ClickHouse / S3 | 仅容器网络 |
| `otel-collector` | OTLP 入口，按 Worker 名分流到两个 Langfuse 项目 | 容器内 `http://agentteams-otel-collector:4318`；宿主 `127.0.0.1:4318`（调试） |
| `postgres` / `clickhouse` / `redis` / `minio` | 元数据、trace、队列、blob 存储 | 仅容器网络（minio 控制台 `127.0.0.1:9101`） |

全部服务接在平台网络 `agentteams-net` 上，Worker 用服务名即可访问。

## 启动

```powershell
cd observability/tracing
docker compose --env-file .env up -d
docker compose --env-file .env ps          # 等全部 healthy / web 起来
curl.exe -s -o NUL -w "%{http_code}`n" http://127.0.0.1:3030/api/public/health   # 期望 200
```

首次启动自动完成：建库（425 个 Prisma migration）、ClickHouse 迁移、建 `langfuse` bucket、
按 `.env` 的 `LANGFUSE_INIT_*` 建组织 `AgentPlatform` / 项目 `chip-deep` / API Key。
**`LANGFUSE_INIT_ORG_ID` 必须存在**，缺了其余 `LANGFUSE_INIT_*` 会被忽略（日志有明确 warning）。

浏览器打开 `http://127.0.0.1:3030`，用 `.env` 的 `LANGFUSE_ADMIN_EMAIL` / `LANGFUSE_ADMIN_PASSWORD` 登录。

## 配置到平台（两条路，实测都可用）

### 路 A：Dashboard 页面

`http://127.0.0.1:13000/#console/governance/tracing` → 「可观测配置」，需要**管理员登录**（level 3）。

| 字段 | 值 |
|:--|:--|
| 启用 Worker Tracing | 开 |
| 查询后端 | Langfuse |
| Langfuse 服务端地址 | `http://agentteams-langfuse-web:3000` |
| 浏览器访问地址 | `http://127.0.0.1:3030` |
| Public Key / Secret Key | `.env` 的 `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` |
| Project ID | `chipdeep`（`GET /api/public/projects` 可查） |
| Collector OTLP/HTTP 地址 | `http://agentteams-langfuse-web:3000/api/public/otel`（直连，不起 Collector） |
| Collector Headers | `Authorization=Basic <base64(pk:sk)>,x-langfuse-ingestion-version=4`（后半段必须有，否则 v4 的 `events_full` 不写） |

保存后点「应用到所选 Worker」——会**重建**运行中的 Worker 容器（中断当前任务），休眠中的下次启动生效。

### 路 B：Controller API（Dashboard 登录坏掉时的直连法）

Controller 的 API 在容器内 `127.0.0.1:8090`，用 `/var/run/agentteams/cli-token` 的 JWT 认证。
仓库自带 `scripts/obs_config.py`，拷进容器执行即可（不会打印密钥）：

```powershell
docker cp scripts/obs_config.py agentteams-controller:/tmp/obs_config.py

# 1) 看当前配置
docker exec agentteams-controller python3 /tmp/obs_config.py get

# 2) 写入配置（payload 见下，含密钥，放在容器 /tmp 里，不要提交）
docker cp .tmp/obs_payload.json agentteams-controller:/tmp/obs_payload.json
docker exec agentteams-controller python3 /tmp/obs_config.py put /tmp/obs_payload.json

# 3) 下发到 Worker（自动带 revision，否则 409）
docker exec agentteams-controller python3 /tmp/obs_config.py apply

# 4) 重建容器让环境变量生效
foreach ($w in 'chipdeep-lead','chipdeep-repo-analyst','chipdeep-python-dev','verifier','chipdeep-code-reviewer') {
  docker exec -i agentteams-controller agt worker sleep --name $w
  docker exec -i agentteams-controller agt worker wake  --name $w
}
```

`obs_payload.json` 的字段与路 A 表单一一对应：

```json
{
  "backend": "langfuse", "enabled": true, "captureContent": true, "mode": "collector",
  "langfuseUrl": "http://agentteams-langfuse-web:3000",
  "publicUrl": "http://127.0.0.1:3030",
  "projectId": "chipdeep",
  "publicKey": "<.env LANGFUSE_PUBLIC_KEY>",
  "secretKey": "<.env LANGFUSE_SECRET_KEY>",
  "collectorEndpoint": "http://agentteams-langfuse-web:3000/api/public/otel",
  "collectorHeaders": "<.env LANGFUSE_AUTH>,x-langfuse-ingestion-version=4",
  "agentloop": {"region": "", "workspace": "", "project": "", "logstore": ""}
}
```

## 验证

```powershell
# 版本（期望 4.94.0）与健康
curl.exe -s http://127.0.0.1:3030/api/public/health

# Worker 拿到 OTel 变量（9 个，含 endpoint/headers/revision）
docker exec agentteams-worker-python-dev env | Select-String 'OTEL'

# v4 新表在长（加 version 头之后，旧 trace 只留在 legacy 表）
docker exec agentteams-tracing-clickhouse-1 clickhouse-client -q "SELECT count() FROM events_full"

# 平台能从 Langfuse 读到 trace（Controller 视角）
docker exec agentteams-controller python3 /tmp/obs_config.py traces --limit 5

# 或用 CLI
docker exec -i agentteams-controller agt tracing list --team chipdeep-squad --limit 5
```

一次真实 Worker turn 在 Langfuse 里的样子：`name="<worker> / turn"`，
`metadata.agentteams.telemetry.coverage="turn,model,tool"`，带 `room:` / `team:` tags、
`agentteams.event.id` 能对上 Matrix 事件 id。

## 成本（Cost）

Langfuse 的成本是**摄入时**用「模型定义」算出来的，不是查询时算的：

- 模型没登记、或 `matchPattern` 不命中 → usage 照常入库，`totalCost` 恒为 0，Cost Dashboard 全空
  （2026-12-09 的故障就是它：`deepseek-flash` 从未登记）；
- 成本不回溯：补登记只对**之后**的数据生效，历史数据要用 `backfill_costs.sql` 回填；
- 自定义模型是**项目级**的：两个应用两个项目，各登记一份。

登记（幂等；读同目录 `.env` 的全部 `LANGFUSE_AUTH_*`，每个对应一个项目；价格变了会先删后建）：

```powershell
python observability/tracing/ensure_models.py            # 按美元官方价登记 deepseek-flash / deepseek-v4-pro
python observability/tracing/ensure_models.py --dry-run  # 只看会写什么
python observability/tracing/ensure_models.py --currency cny   # 只有要人民币口径时才用
```

价格基准（**美元** / 1M tokens，2026-12 官方价
[api-docs.deepseek.com/quick_start/pricing](https://api-docs.deepseek.com/quick_start/pricing/)）：

| usage key | flash 峰时 | flash 谷时 | pro 峰时 | pro 谷时 |
|:--|--:|--:|--:|--:|
| `input`（cache miss） | 0.30 | 0.15 | 1.32 | 0.66 |
| `input_cached_tokens`（cache hit） | 0.006 | 0.003 | 0.044 | 0.022 |
| `output` | 1.20 | 0.60 | 3.96 | 1.98 |

峰时 = 北京时间周一至周五 09:00–12:00、14:00–18:00（不含法定节假日），其余为谷时。

**币种口径**：Langfuse 的 cost 字段没有币种概念，界面固定用 `$` 渲染。本仓按**美元官方价入库**，
数值与 `$` 符号一致，看板已改名「成本看板（USD）」。人民币价与美元价是两套独立官方价目（非汇率
换算），要切人民币需 `--currency cny` 并把 `backfill_costs.sql` 的系数换成元、两张表整体重跑，否则
新老数据混币。

脚本登记的是**峰价**，所以新数据的成本是上界；历史数据用 `backfill_costs.sql` 按每行 `start_time`
的北京时间自动分峰谷、是精确值（2026-12-09 实测：2218 条 GENERATION、其中 91 条无 usage，USD 回填
合计 $2.44）。Langfuse 不支持按时间段定价，「新数据峰价上界 + 历史精确回填」是当前取舍。

验证：

```powershell
# 单条 trace 的 totalCost 应 > 0
curl.exe -s -u "$env:LANGFUSE_PUBLIC_KEY:$env:LANGFUSE_SECRET_KEY" "http://127.0.0.1:3030/api/public/traces?limit=1"

# 库里还有多少 GENERATION 没有成本（unpriced 只应包含没有 usage 的行）
docker exec agentteams-tracing-clickhouse-1 clickhouse-client -q "SELECT countIf(empty(cost_details)) AS unpriced, count() AS gens, round(toFloat64(sum(total_cost)), 2) AS usd FROM default.observations WHERE type='GENERATION'"
```

## 排障

| 症状 | 原因 | 处理 |
|:--|:--|:--|
| `/api/public/projects` 返回 `Invalid credentials` | 库里的 `fast_hashed_secret_key` 与 `.env` 的 secret 不一致 | 用 `sha256(secret)` 更新该行（见 `observability/README.md` §7） |
| web 起来但 `LANGFUSE_INIT_*` 被忽略 | 缺 `LANGFUSE_INIT_ORG_ID` | 补上并重建容器；空库才会 seed |
| `POST /api/v1/observability/apply` 409 | 缺 `revision` | 先 GET `/config` 取 `revision` |
| Worker 无 `OTEL_*` | 配置只对重建后的容器生效 | `sleep`/`wake` 或重新 apply |
| trace 有了但 Dashboard 页 401 | 需要管理员会话 | 用管理员登录 Dashboard 再看页面 |
| Cost Dashboard 全 0 / API `totalCost=0` | 模型没登记，摄入时算不出成本 | 跑 `python observability/tracing/ensure_models.py`；只对之后的数据生效 |
| 新数据有成本、历史仍为 0 | 成本不回溯 | 执行 `observability/tracing/backfill_costs.sql` |
| 看板显示 `$` 且数值是美元 | 本仓按美元官方价入库，符号与数值一致 | 正常；要人民币口径见上文「币种口径」 |
| v4 起来了但 `events_full` 恒为 0 | 写入没带 `x-langfuse-ingestion-version: 4` | 在 Collector Headers 里加上该头并重新 apply |
| `background_migrations` 里 5 个 `v4_step_*` 一直未完成 | 历史回填被关（`LANGFUSE_BACKGROUND_MIGRATION_V4_ENABLE_HISTORIC_BACKFILL=false`） | 属预期；要回填再打开并预留 3× 磁盘 |

## 两个应用、两个 Langfuse 项目（Collector 分流）

平台有两个小队（chipdeep / tradingagents），但 Controller 的 observability 配置是**全局单例**：
一份 Key 只能落进一个项目（`projectId=chipdeep`）。为了让两个应用各自有独立项目、又能共用同一套
Worker 配置，链路里加了一层 Collector：

```text
Worker (OTLP) → agentteams-otel-collector:4318 → 按 service.name 路由 → Langfuse 项目
```

路由规则见 `otel-config.yaml`：`service.name` 匹配 `^agentteams-worker-tradingagents-.*` 的走
`trading-agents` 项目，其余（chipdeep 及将来其它应用）走 `chip-deep`。两个项目的凭据从 `.env` 读：

| 变量 | 内容 |
|:--|:--|
| `LANGFUSE_AUTH_CHIPDEEP` | `Basic base64(<chip-deep pk>:<chip-deep sk>)` |
| `LANGFUSE_AUTH_TRADINGAGENTS` | `Basic base64(<trading-agents pk>:<trading-agents sk>)` |

Controller 侧只需把 `collectorEndpoint` 指向 `http://agentteams-otel-collector:4318`。
`collectorHeaders` 仍会带着 chip-deep 的 Key 下发到 Worker，但 Collector 出站时会按路由覆盖
`Authorization`，所以不会串项目（已实测）。

**生效方式**：先 `obs_config.py apply`，再 `agt worker sleep` + `agt worker wake`。不需要重建容器——
实测 sleep/wake 会刷新容器内 `OTEL_*`，`OTEL_EXPORTER_OTLP_ENDPOINT` 变为 Collector 地址。

**验证（2026-12-08 实测）**：

```powershell
docker ps --filter name=otel-collector                # 1) Collector 在跑
docker ps --filter name=agentteams-worker --format "{{.Names}}" |
  ForEach-Object { docker exec $_ env | Select-String '^OTEL_EXPORTER_OTLP_ENDPOINT' }   # 2) 全部指向 Collector

python scripts/chat_probe.py chipdeep-lead "请只回复 pong2" 90                          # 3) 各产生一条 turn
python scripts/chat_probe.py tradingagents-lead "请只回复 pong2" 90
```

结果：`chip-deep` 项目出现 `chipdeep-lead / turn`（`07:17:24Z`），`trading-agents` 项目出现
`tradingagents-lead / turn`（`07:17:34Z`）与 `tradingagents-code-reviewer` 的 turn；两个项目互不串。

**已知限制**：平台 Dashboard 的「追踪」页只用 `projectId`（`chipdeep`）查 Langfuse，
所以页面只看得到 chip-deep 的 trace；trading-agents 的 trace 需在 Langfuse UI
（`http://127.0.0.1:3030`）里切换项目查看。要统一展示，得让 Dashboard 支持多项目。

## 停止与清理

```powershell
docker compose --env-file .env down        # 停容器，保留数据卷
docker compose --env-file .env down -v     # 连数据一起删
```

`.env` 已被 `.gitignore` 忽略；**不要**把任何 Key 写进 compose 或文档。

## 2026-12-11 排障：Collector 崩溃 → 全平台 trace 断流

**现象**：12-10 15:59（+08）之后 Langfuse 再无新 trace，两个项目都停在旧数据。

**根因（两条，叠加）**：

1. `otel-config.yaml` 里的 `filter/unknown` 用了 `traces.exclude`，0.131.0 已不认这个键，
   Collector 启动即 `cannot unmarshal` 崩溃（`RestartCount=147`，`docker ps` 显示 Restarting）。
2. 同一份改动把鉴权改成 `X-Langfuse-Public-Key / X-Langfuse-Secret-Key`，而 Langfuse 的
   `/api/public/otel` 只认 `Authorization: Basic <base64(pk:sk)>`；即便配置能启动也会 401。
   实测：`X-Langfuse-*` → 401 `Invalid credentials`；`Authorization: Basic …` → 200。

**修复**：拆掉 `filter/unknown` 与 `attributes/app`，路由改成显式白名单 + `traces/quarantine`
默认管线（未知应用只进 debug，不落任何业务项目）；鉴权回到 `.env` 的 `LANGFUSE_AUTH_*`
（含 `Basic ` 前缀的完整头），compose 原样映射为 `CHIPDEEP_AUTHORIZATION` /
`TRADINGAGENTS_AUTHORIZATION`；`file_storage` 加 `create_directory`，Collector 以 root 运行
（否则建不了队列目录）；发布 `127.0.0.1:13133` 供健康检查。**不要再给 Collector 配
`healthcheck`**：官方镜像是 distroless，没有 `sh`/`wget`，容器内探针必然 `exit -1`（曾因此
显示 `unhealthy` 2535 次）；健康状态用宿主的 `curl` 与 `scripts/langfuse_audit.py` 判定。

**验证（2026-12-11 12:08 +08）**：

```powershell
docker compose up -d --no-deps otel-collector
curl.exe -s http://127.0.0.1:13133/health                    # Server available
python scripts/chat_probe.py chipdeep-lead "…" 90            # chip-deep 项目出现 turn
python scripts/chat_probe.py tradingagents-lead "…" 90       # trading-agents 项目出现 turn
python scripts/langfuse_audit.py --hours 1                   # Collector UP，无跨项目标签矛盾
```

**平台级属性（2026-12-11 补）**：DSH 只发 `agentteams.*`，Langfuse 的 `release` /
`environment` 需要 `langfuse.*` 属性，所以 Collector 加了一层 `transform/lf_defaults`
「补缺不覆盖」：

```powershell
# .env
PLATFORM_RELEASE=platform-2026.12.06.2   # 跟 versions/platform.lock.yaml 的 revision 对齐
TRACING_ENVIRONMENT=local                # local / staging / prod
docker compose up -d --no-deps otel-collector
```

验证：发一条探针 span，读数应为 `release=platform-…`、`environment=local`。完整映射表与
「哪些字段根本不在 OTLP 语义里」见 `docs/langfuse-otel-attribute-map.md`。

**回归防线**：`python scripts/langfuse_audit.py --strict` 把「Collector 不在跑」「项目间标签
矛盾」「某项目 24h 内零 Worker」判成非零退出，可挂到 schtasks / CI。

**仍未解决（见 `docs/langfuse-audit-2026-12-10.md` §4 与属性映射表）**：`version` 无来源、
`externalId` 无 OTLP 映射（实测 4 种候选属性都不生效）、trace 级 input/output 为 v4 设计限制、
TA 3 个开发 Worker 尚未跑过任务（无数据是正常的，不是断流）。
