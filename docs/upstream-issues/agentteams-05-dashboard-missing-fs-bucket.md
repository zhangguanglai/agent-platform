# AgentTeams：Dashboard 容器未注入 `AGENTTEAMS_FS_BUCKET`，产物页固定 503

- **组件**：`agentteams-dashboard` v1.4.4（Next.js，`/app/src/app/api/agentteams/collaboration-files/route.ts`）
- **严重度**：中（产物页 / 文件面板不可用；任务数据与 MinIO 对象本身不丢，易被误判为“凭据错误”）
- **发现环境**：dashboard `v1.4.4@sha256:3a19a2503b0e3367fd13ad9a5002f0f8423d44d5fa5919ff8825a5b96def8f2a`，
  controller `v1.2.9`（embedded MinIO，bucket `agentteams-storage`）

## 现象

打开 `#workbench/tasks/artifacts`，右侧文件列表报 `文件存储未配置`；
对应接口返回 HTTP 503，body 只有这一句。任务本身 `completed`，`artifacts/<sha256>` 在 MinIO 里
`mc ls` 可见，`agt task files list` 也正常——只有 Dashboard 的产物面板是空的。

## 根因

1. `/app/src/lib/minio-client.ts` 的 `getMinioBucket()` 只读
   `process.env.AGENTTEAMS_FS_BUCKET || process.env.AGENTTEAMS_MINIO_BUCKET || null`；
2. `collaboration-files/route.ts` 在 `if (!bucket) return error('文件存储未配置', 503)` 处直接返回；
3. 安装脚本创建的 dashboard 容器只注入了 `AGENTTEAMS_FS_ENDPOINT` / `AGENTTEAMS_FS_ACCESS_KEY` /
   `AGENTTEAMS_FS_SECRET_KEY`，**没有注入 bucket**（controller 侧的 `AGENTTEAMS_MINIO_BUCKET` 是有的）。

因此这是安装脚本的遗漏，而不是配置错误或权限问题；对只部署 dashboard 的用户，产物页开箱即坏。

## 复现

```bash
docker inspect agentteams-dashboard --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -i bucket
# 期望看到 AGENTTEAMS_FS_BUCKET / AGENTTEAMS_MINIO_BUCKET；实际为空
docker exec agentteams-dashboard env | grep -i bucket   # 同样为空
curl -s -o /dev/null -w '%{http_code}\n' \
  'http://127.0.0.1:13000/api/agentteams/collaboration-files/?team=<team>&prefix='
# 503
```

补上变量后必须**重建**容器（`docker restart` 不生效，Next 只在进程启动时读 env），接口即恢复 200。

## 期望行为

任选其一，但要让默认安装可用：

1. installer 在创建 dashboard 容器时显式注入 `AGENTTEAMS_FS_BUCKET`（与 controller 的
   `AGENTTEAMS_MINIO_BUCKET` 取同一个值）；
2. 或 dashboard 在未显式配置时回退到 controller 的默认 bucket 名；
3. 至少把 503 的文案写得更可诊断，例如
   `file storage not configured: set AGENTTEAMS_FS_BUCKET`，并在启动日志里 WARN，而不是首屏静默为空。

## 我们的现状

- 运行态已通过重建容器注入 `AGENTTEAMS_FS_BUCKET=agentteams-storage` 修复（2026-12-06）；
- 平台侧加了 `smoke.py` 的 `dashboard storage` 检查（缺 bucket / 与 controller 不一致直接 FAIL），
  处置手册见 `runbooks/incident.md` §10，关联 issue `#56`；
- 升级 Dashboard 时必须重放这一步，否则产物页回到「空的」状态。上游修好后可删除本地绕行。
