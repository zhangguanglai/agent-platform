# Dashboard 产物页 503「文件存储未配置」：补齐回归门禁与重装防护

## 背景

2026-12-06 反馈 `http://127.0.0.1:13000/#workbench/tasks/artifacts` 产物页为空，右侧红字
`文件存储未配置`，接口 `/api/agentteams/collaboration-files/` 返回 503。

根因是 Dashboard 进程缺 `AGENTTEAMS_FS_BUCKET`：`/app/src/lib/minio-client.ts` 的
`getMinioBucket()` 只读 `AGENTTEAMS_FS_BUCKET || AGENTTEAMS_MINIO_BUCKET`，安装脚本创建的
`agentteams-dashboard` 容器只注入了 endpoint / access key / secret key，没有 bucket；
MinIO 数据本身一直正常（controller 内嵌 `127.0.0.1:9000`，bucket `agentteams-storage`）。

当时已在运行态重建容器补上该 env，产物页恢复。但 **2026-12-09 复核发现**：

- `HANDOFF.md` §6.1 第 25 条声称「`scripts/smoke.py` 新增 `dashboard storage` 检查」和
  「`runbooks/incident.md` §10」——main 上这两处**都不存在**，门禁与手册从未落库；
- 运行态修复只存在于容器环境变量里，重装 / 重建 Dashboard 即复现，且没有任何检查会报警。

因此需要一个正式的、可重复验证的闭环：把这次故障变成 smoke 门禁 + 处置手册 + 上游缺陷登记。

## 目标

1. `smoke.py` 能主动发现「Dashboard 缺 bucket」与「bucket 与 controller 不一致」；
2. 重装后按 `runbooks/incident.md` 能定位并修复，不用再从 Next 源码反推；
3. 向上游登记 installer 未注入 bucket 的缺陷（L1 绕行已够，但要让上游修根因）。

## 范围

- `scripts/smoke.py`：新增 `storage_verdict()` 纯函数 + `check_dashboard()` 里的
  `dashboard storage` 检查（live 模式；`--offline` 不跑 Docker）。
- `runbooks/incident.md`：新增 §10（症状 / 根因 / 重建命令 / 验证 / 注意），症状表加一行。
- `docs/upstream-issues/agentteams-05-dashboard-missing-fs-bucket.md`：上游草稿；
  `docs/upstream-issues/README.md` 索引补一行。
- `HANDOFF.md` §6.1 第 25 条：把过期的「已加」改为复核结论与真实产物指向。
- `tasks/requests/PLAT-0005-dashboard-artifact-bucket-guard.md`：本需求稿。

## 验收标准

- **AC-1** `python scripts/smoke.py` 输出 `[PASS] dashboard storage: bucket=agentteams-storage`
  （当前容器）。
- **AC-2** 负例可复现：`storage_verdict({}, {})` 返回 `fail` 且 detail 含「文件存储未配置」；
  `storage_verdict({'AGENTTEAMS_FS_BUCKET': 'a'}, {'AGENTTEAMS_MINIO_BUCKET': 'b'})` 返回 `fail`（不一致）。
- **AC-3** 手册可用：`runbooks/incident.md` 有 §10 且症状表指向它；§10 含重建命令与 200 验证命令。
- **AC-4** 上游草稿进入 `docs/upstream-issues/` 并被 README 索引，内容包含现象、复现、期望。
- **AC-5** 门禁全绿：`render.py --check` / `build_skills.py --check` / `selftest.py` /
  `smoke.py --offline`；PR 的 CI `static` 绿。
- **AC-6** 不修改 AgentTeams / DSH 源码；不提交任何凭据；运行态容器配置不在本 PR 改动范围内
  （已在 2026-12-06 out-of-band 修复，HANDOFF 中注明）。

## 风险与回滚

- 风险：`dashboard storage` 在 dashboard 容器不存在时只 WARN 不 FAIL，避免 P2 场景把 smoke 卡死；
  controller env 读不到时只 WARN（无法比对）。
- 回滚：revert 本 PR 即可；检查全部是只读 `docker inspect`，不影响运行态。
