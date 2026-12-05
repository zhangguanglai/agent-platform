# Runbook：安装控制面

> 适用：AgentTeams v1.2.9 / Dashboard v1.4.4，Windows + Docker Desktop（Linux 容器）。
> 只描述可执行步骤；未验证的步骤会明确标注"待验证"。

## 0. 前置检查

| 项 | 命令 | 通过标准 |
|:--|:--|:--|
| Docker 可用 | `docker info` | Server 正常，能起 Linux 容器 |
| 端口空闲 | `netstat -ano \| findstr "8090 13000 18080 18088"` | 无占用 |
| 磁盘 | `docker system df` | ≥20GB 可用 |
| Python | `python --version` | 3.12+（跑本仓脚本） |
| 模型网关 | `curl -s <gateway>/v1/models` | 200 且能看到目标模型 |

Windows 官方安装包不支持虚拟机场景，**只用 Docker Desktop**。

## 1. 安装（Linux 主机推荐）

```bash
curl -fsSL https://agentteams.cloud/install.sh | \
  AGENTTEAMS_VERSION=v1.2.9 \
  AGENTTEAMS_DASHBOARD_VERSION=v1.4.4 \
  bash
```

Windows/Docker Desktop 下按内部安装手册逐容器起：controller → manager → dashboard → workers，
镜像一律用 `versions/platform.lock.yaml` 里的 `repo:tag@sha256:...`，不要用 `:latest` 起。

## 2. 安装后必须确认的四个入口

| 入口 | 地址 | 用途 |
|:--|:--|:--|
| Dashboard | http://127.0.0.1:13000 | 看 Team/Worker/Trace |
| Element | http://127.0.0.1:18088 | 进房间对话、审批 |
| Gateway | http://127.0.0.1:18080 | 模型与 MCP 路由 |
| Controller | http://127.0.0.1:8090 | `agt` API |

## 3. 模型与网关

1. 真实 API Key 只配在 Higress/AI Gateway，**不进 Worker**。
2. 每个 Worker 用独立的消费者令牌（consumer token）。
3. 记下网关的**真实模型 ID**（API 里的 ID，不是营销名），写进 `profile.yaml` 的 `spec.model`。
4. DSH 侧环境变量（已固化在 `platform.lock.yaml` 的 `worker.env`）：

```text
AGENTTEAMS_MODEL_MAX_TOKENS=16384       # reasoning 计入，截断会被判失败
AGENTTEAMS_DSH_TASK_TIMEOUT_SECONDS=3600
DSH_PERMISSION_MODE=workspace-write
```

> 超时不要靠调大掩盖卡死：长任务应先确认测试/构建本身是否合理。

## 4. Matrix 必须关闭 E2EE

DSH 启动即退出、日志含 `E2EE` → 说明房间开了加密。建房间时关闭加密，已加密的删房重建。

## 5. 安全核对

- [ ] Worker 只有消费者令牌，无真实模型 Key / GitHub PAT
- [ ] `expose` 路由未暴露公网（默认无认证）
- [ ] Dashboard/Element 只监听本机或内网
- [ ] 本仓 `.env`、`agentteams-manager.env` 未入库

## 6. 验收

```powershell
python scripts/smoke.py
```

期望：0 error；`manager ready=false` 为已知 WARN（不影响 Worker 执行）。
