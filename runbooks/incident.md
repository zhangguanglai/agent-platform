# Runbook：故障处理

> 先定级，再动手。**不要在生产上试错**；不确定就先降级服务并找人，而不是反复重启。

## 0. 定级

| 级别 | 判据 | 响应 |
|:--|:--|:--|
| P0 | 5 Worker 全挂 / 数据泄露 / 误合并 main | 立刻停 Agent（`agt project pause`），人类介入 |
| P1 | 单 Worker 挂 / 任务无法派发 / CI 长期红 | 30 分钟内定位，可先绕过 |
| P2 | 单个任务失败 / 评审放水 / 证据缺失 | 当天处理，记任务 |
| P3 | Dashboard 慢 / 日志噪音 | 排期 |

## 1. 快速定位

```powershell
python scripts/smoke.py                                   # 哪一项先红
docker ps --format "table {{.Names}}\t{{.Status}}"
docker logs agentteams-controller --tail 100
docker logs agentteams-worker-dev-lead --tail 50
docker exec agentteams-controller sh -c "agt get workers -o json" | Out-File -Encoding utf8 .tmp\w.json
```

## 2. 症状 → 原因 → 处理

| 症状 | 可能原因 | 处理 |
|:--|:--|:--|
| DSH 启动即退出，日志含 `E2EE` | Matrix 房间开了加密 | 关闭 E2EE，删房重建 |
| Worker 一直 `Pending` | 镜像拉取失败 / 资源不足 / Matrix 账号冲突 | 看 `docker logs agentteams-worker-<name>` 与 controller 日志 |
| Worker 收不到消息 | `groupAllowFrom` 不含发送者 | 核对 Team/Human Matrix ID 与房间成员 |
| `skillWarnings` 非空 | 技能目录缺该技能 | 上传技能后重新 apply |
| Trace 有模型调用但无工具调用 | DSH 权限模式/frozen 限制 | 查 `DSH_PERMISSION_MODE` 与任务是否越界 |
| 任务卡在同一节点超过 1 天 | 缺输入或模型反复失败 | Leader 标 `blocked`，人类补输入；不要盲目重跑 |
| 主任务一直 `planned`、`roomId=null`、handoff `queued` | handoff 到了 Leader 房间但 runtime 没消费 | `python scripts/closure_watch.py` 看 `undelivered`；确认 Leader 是否在跑别的房间；必要时 `sleep`→`wake` 后重发请求，别只重启 |
| 房间里有 `请接收这项需求…` 但 Leader 无任何事件 | Leader 的 Matrix 同步没把消息交给推理 | 同上；这类失败 controller 无日志可查，先靠 closure_watch 发现 |
| GitHub MCP 401/403 | 令牌/路由/App 权限不足 | 网关侧先测 MCP，再查 App 安装范围 |
| PR 建了但推不上去 | bot 无 `ai/**` 写权限 | 查分支保护与 App 权限 |
| 测试 `skip` 变多 | 无 `data/*.db` 或 token | 属预期；核对是否把"预期 skip"当成了通过 |
| smoke 报 digest mismatch | 镜像被静默更新（`:latest`） | 记录实际 digest，决定"回滚"还是"接受并改 lock" |
| 任务停在 `assigned`，worker 容器 `Exited` | 派发不会唤醒 Sleeping worker（上游行为） | `agt worker wake --name <worker>`；派发前先 `--prewake` |
| Worker 一启动就 `refusing to replace unmarked skill directory` | 同一秒两次推理，skill 目录被并发删除重建 | `sleep`→`wake` 重试一次；禁止 wake 后立刻重发消息，串行化 |
| Leader 报 `Message is not admitted for normal inference or tools` | DSH 会话恢复时工具集不一致 | 不要重发原消息；`agt worker sleep` → `wake`，让它重读任务 |
| 节点已执行完但状态不动、下游不触发 | 任务状态回写丢失（上游） | 记录 exec id 与日志时间，人工推进节点；按 ADR-0002 走上游 |
| 节点 `in_progress`，worker 日志停在 `inference.begin`、之后无任何工具事件 | 单次推理静默挂起（TASK-0006 在 python-dev 上实测 12 分钟） | `python scripts/closure_watch.py` 会报 `suspended`；处置是 `agt task cancel` 后重派，**重启 worker 不会自愈** |
| 节点提交 `BLOCKED`：报告说仓库不存在 / `No module named pytest` / `github.com:443` 超时 | Worker 容器里没有业务仓 / 无出网 / 工具链缺失 | 见 §6「任务 BLOCKED 先查环境三连」；**不要重试节点**，结果一样 |
| 产物页 / 文件面板报 `文件存储未配置`（HTTP 503），但任务明明有 `artifacts/` | Dashboard 进程缺 `AGENTTEAMS_FS_BUCKET`（MinIO 数据本身正常） | 见 §10「产物页显示为空」；补 env 后**重建**容器，`docker restart` 不生效 |

> 上表后四行是 2026-12-05 S-001 实跑新增。处置原则见 `docs/adr/0002-upstream-defect-handling.md`
> （L0 观测 → L1 配置绕行 → L2 补丁 → L3 上游；默认停在 L1）。

## 3. 停 Agent（P0 专用）

```powershell
# 停新任务派发（已确认的 CLI：agt project pause <project-id> --reason "...")
docker exec agentteams-controller sh -c "agt get projects"
docker exec agentteams-controller sh -c "agt project pause <project-id> --reason 'P0 incident'"

# 需要彻底停时，再停容器（会中断正在跑的任务）
docker stop agentteams-worker-python-dev
```

原则：**先停写，再查因**。Agent 在跑的时候不要手改它正在写的分支。

## 4. 恢复后必做

- [ ] `python scripts/smoke.py` 全 PASS
- [ ] 跑一次 `evals/smoke/S-001-squad-minimal-loop.md`
- [ ] 把故障写进 HANDOFF.md「已知问题」或新任务
- [ ] 如果是靠改配置绕过的，回填到 `policies/` 或 `runbooks/`，否则下次还会踩

## 5. 不要做的事

- 不要为了"先跑通"关闭门禁、注释测试、放宽 `hard_denies`。
- 不要在生产 Worker 里手工改代码（会被下一次 reconcile 覆盖）。
- 不要用 `:latest` 重启来"修"镜像问题。
- 不要吞异常：`except Exception: pass` 正是本平台要消除的东西。

## 6. 任务 BLOCKED 先查环境三连

**判据**：节点状态 `submitted` 且候选为 `BLOCKED`，报告里出现「不存在 / MISSING」「`No module named`」「`socket.timeout`」「未挂载」这类词。

这类 BLOCKED **不是 Agent 失败**，是执行环境缺东西。重试节点只会得到同样的报告，所以先做三连检查，再决定收口。

```powershell
# 1) 业务仓挂载：除了 overlay 与 /run/secrets，应该能看到业务仓
docker exec agentteams-worker-repo-analyst sh -c "ls -la /workspace 2>/dev/null; awk '{print \$5, \$9}' /proc/self/mountinfo | grep -v -E '^/(proc|sys|dev)'"

# 2) 出网：能连上 github:443 才能 clone、装包
docker exec agentteams-worker-repo-analyst sh -c "python -c \"import socket; socket.create_connection(('github.com',443),5); print('egress ok')\""

# 3) 工具链：验收命令要求的解释器与包是否真的存在
docker exec agentteams-worker-repo-analyst sh -c "python --version; git --version; python -m pytest --version" 2>&1
```

三连结果的处置：

| 结果 | 说明 | 处置 |
|:--|:--|:--|
| 只有 overlay，没有宿主路径 | 业务仓没挂进容器 | 由人类定方案（bind-mount 只读副本 vs 容器内 clone）；**不要**在 Worker 里手写代码绕过 |
| `egress ok` 打不出来 | 容器无外网 | 同上，需要平台级 egress 或内部镜像源 |
| `No module named pytest` | 工具链缺包 | 只读任务可退回 `python -m unittest`；验收要求 pytest 时必须先装 |
| 三连都正常但仍 BLOCKED | 是真问题 | 按 §2 查节点日志与 exec id |

**收口方式（以 Leader 身份，在 `agentteams-worker-dev-lead` 容器内执行）**：

```powershell
# BLOCKED 候选不能用 accept（会 409: non-success candidate cannot be accepted as completed）
docker exec agentteams-worker-dev-lead agt task reject <exec-task-id> --team chipdeep-squad `
  --submission <submission-id> --note "环境阻塞确认：<三连结论>"

# 再取消主任务，避免它永远停在 in_progress
docker exec agentteams-controller agt task cancel <main-task-id> --team chipdeep-squad `
  --reason "环境阻塞收口：<三连结论>"
```

收口时把三连的真实输出贴进 note，这样下一个人不用重跑。

**方案 A（已落地）：把仓库副本 + pytest 送进容器**

Worker 没有宿主机 bind mount、也没有 egress，但可以把宿主仓打包后 `docker cp` 进去。用 `scripts/repo_sync.py`：

```powershell
python -m pip download pytest -d .tmp/wheels      # 只在宿主有网时做一次
python scripts/repo_sync.py --repo D:\MyWorkspace\chip-deep --workers all --pytest
python scripts/repo_sync.py --workers all --status
```

- 副本在 `/workspace/<repo>`，pytest 在 `/opt/pylibs`，验收命令写成
  `PYTHONPATH=/opt/pylibs python -m pytest ...`；
- 打包排除 `data/`、缓存与 `*.db`（chip-deep 全仓 1.6GB，排除后 2.5MB）；
- 解包后执行 `git config core.autocrlf false` + `git reset --hard HEAD`，否则 Windows 工作区的
  CRLF 会让 `git status` 报出一百多个「已修改」的幻影改动；
- 副本活在容器里：`sleep`/`wake` 不丢，**重建（apply / 换镜像）后必须重跑同步**；
- 写操作仍然只发生在任务目录：Worker 产出的改动以 patch 交回宿主仓，平台不直接改业务数据。

## 7. Leader 卡住时的应急：以 Leader 身份提交 DAG

当 Leader 因 §2 的会话问题收不到主任务、但节点已经规划好时，可以**代替 Leader** 把 DAG 提交进去（这只是恢复手段，不是常规路径）。

前置：节点 JSON 必须是**无 BOM** 的 UTF-8，schema 为
`[{id, title, assignedTo, spec, dependsOn}]`（`required: id/assignedTo/spec/dependsOn`）。

```powershell
docker cp .tmp\task-nodes.json agentteams-worker-dev-lead:/tmp/task-nodes.json
docker exec agentteams-worker-dev-lead agt task plan <main-task-id> --file /tmp/task-nodes.json `
  --overview "<一句话说明>" --team chipdeep-squad
```

坑：

- 在 controller 容器里跑会 403 `assigned Team Leader required` —— 必须在 Leader 容器内。
- `Set-Content` 写出来的 JSON 带 BOM，服务端报 `plan must be valid JSON no larger than 1 MiB`；用写文件工具或 `Out-File -Encoding utf8NoBOM`。
- `--json` 内联容易在 PowerShell 里被引号吃掉，优先用 `--file`。
- 提交成功后任务房间会立刻建出来，`assignments` 里能看到接收者；这一步只解决「DAG 没提交」，不解决「Worker 环境缺东西」。

## 8. Worker 产出的改动怎么交回业务仓：repo_bridge（A+ 方案）

Worker 能在 `/workspace/<repo>` 里改代码、跑测试，但**不能 push**（没有 egress，也不该持有业务仓凭据）。
闭环方式是：Worker 产出 commit / 工作区改动 → 宿主侧抽取 patch → 宿主仓新建分支并开 PR → 业务仓自己的 CI 接手。

```powershell
# 1) 先看拿到什么（默认 dry-run，不写任何东西）
python scripts/repo_bridge.py --worker python-dev --task task-0006

# 2) 应用并开 PR（凭据只留在宿主，用 github_pat）
python scripts/repo_bridge.py --worker python-dev --task task-0006 --apply --pr `
  --host-repo D:\MyWorkspace\chip-deep
```

前置与约束：

- Worker 的任务分支必须**从 `origin/main` 切出**（`git checkout -B ai/<task> origin/main`）。
  如果从别的任务分支切，`git diff origin/main` 会把那个任务的全部改动一起带走。
- 抽取命令是 `git add -A -N` + `git diff <origin/main 或 HEAD> --binary`，
  所以工作区改动和已 commit 的改动都会被带上。
- 守卫（`MAX_FILES=3`、`MAX_LINES=400`、禁止 `data/`、`.env`、`*.db`、`secrets/`；
  内容匹配 `sk-`/`ghp_`/`AKIA`/私钥会直接拒绝）—— 触发时先让 Worker 收窄改动，不要放宽阈值。
- `--pr` 用 GitHub API 开 PR；`main` 受保护，只能合 PR，不会自动合并。
- 实测（2026-12-06）：Worker 侧 1 个文件 +14 行 → patch 591 bytes → 宿主 commit `b7ed256`
  → PR #5 → chip-deep 三条 CI 全部 success。

**已知风险**：`python-dev` 曾出现单次 `inference.begin` 后 12 分钟零工具事件（CPU 1%、容器 Running），
取消任务并重试即可；遇到这种「推理挂起」不要等，先 `agt task cancel` 再用别的 Worker 或脚本重跑。

## 9. 队列里躺着陈旧输入（⑤）：清 pending

**症状**：Manager 说「任务已创建」、Leader 房间里有「请接收这项需求…」，但 Leader 日志一条事件都没有；
或者日志里每 5 秒重复 `matrix.dispatch` / `matrix.verify_abandoned` / `poisoned_abandon_failed`。

**根因**（已读源码确认，见 `HANDOFF.md` 第 22 条）：

- 输入被正确 ingest 到 Worker 的 `runtime/matrix/state.json` 的 `pending` 里；
- `recover_message` 遇到 `execution.state == needs_verification` 直接 `return`；
  取消之后执行变终态，但**终态条目不会被移出 pending**；
- 控制器只有读接口（`GET runtime/matrix/events/{key}/execution` 等），**没有 reclaim/delete**；
- 所以队列只能从文件层清，`sleep`/`wake`、重启都不管用（重启后 pending 原样还在）。

**操作**（`scripts/release_stale_pending.py`，默认 dry-run）：

```powershell
python scripts/release_stale_pending.py                     # 先看每个 Worker 的 pending 规模
python scripts/release_stale_pending.py --worker dev-lead --apply
python scripts/release_stale_pending.py --all --apply       # 全部 Worker（逐个 sleep→清→wake）
```

它做四件事：`agt worker sleep` → 备份 `state.json` 到 `.tmp/backups/` → `pending = []`（事件文件、results、
consumer 游标都保留）→ `wake`。单个 Worker 约 40 秒。

**验证是否生效**：往该 Worker 的个人房间发一条消息，应看到

```text
inference.begin  room_id=!9gA0L4XM…   →   inference.end exit_code=0
```

## 9.1 更根本的处置：p6 镜像（0004 “最新优先”）

清队列只能打开一个窗口：`wake` 之后旧条目会随着 room 状态同步回填到 `pending`（实测 dev-lead 清成 0 后
很快回到 10 条），因此**清队列不是闭环的必要条件，也不是持久手段**。

`patches/0004-matrix-bridge-skip-terminal-and-dispatch-newest.patch` 做了两件事：

- `message_claim` 报 `message execution is terminal` 时，同样把该 key 记入 `STALE_EXECUTIONS` 并跳过
  （与 0002 的 `runtime state changed` 同路）；
- 主循环按 `input.origin_server_ts` **从新到旧**取用同一房间的输入，新消息不再排在陈旧条目后面。

实测（2026-12-06，dev-lead 跑 `v1.2.9-p6`，`pending=11` 未清理的状态）：

```text
07:44:54 runtime.ready
07:45:03 inference.begin      ← 探测消息（manager → dev-lead 个人房间）
07:45:25 inference.end
房间回复：pong
```

随后 5 个 Worker 全部灰度到 p6，均 `Running`、无 `skillWarnings`。

**代价（必须知道）**：最新优先意味着“更旧的条目”可能在消息密集时长期得不到处理（饿死）。
对“运维发一条、等一个回复”的场景可接受；对顺序敏感的多步事务，应在消息里带序号并避免并发灌入。

**实测（2026-12-06，清队列窗口内）**：

- 清 dev-lead 的 10 条 pending → 唤醒后 30 秒收到 manager 探测消息，`inference.begin` → `inference.end exit_code=0`，
  房间回复 `pong`；
- 随后跑完整 S-001（Manager 建任务 → Leader 自己建 DAG → repo-analyst → verifier → 主任务 completed），
  证据 `evals/results/S-001-20261206T073213Z.json`（`acceptance.has_40hex_sha=true`）。

**注意**：

- 清 pending 会丢该 Worker 的个人房间历史输入（任务数据、事件文件不受影响），先确认没有待处理的人工要求。
- 清完 pending 后 `consumer` 游标会让旧的 room 状态重新同步一次，pending 会回填历史条目——
  **这是常态，不是异常**；p6 之后它们不再阻塞新消息。
- 这不是根治：根治要上游在 cancel/finish 时把终态条目移出 pending（已记录到
  `docs/upstream-issues/agentteams-04-verify-mode-never-abandoned.md`）。





## 10. 产物页显示为空：`文件存储未配置`（2026-12-06 首次，2026-12-09 复核补门禁）

**症状**：`http://127.0.0.1:13000/#workbench/tasks/artifacts` 右侧文件列表红字
`文件存储未配置`，`/api/agentteams/collaboration-files/` 返回 503；但任务详情里确实有
`artifacts/<sha256>` 交付物（`agt task files list` 或 MinIO `mc ls` 都能看到）。

**根因**：Dashboard 的 MinIO bucket 只在 Next.js **进程启动时**读取
（`/app/src/lib/minio-client.ts` 的 `getMinioBucket()` = `AGENTTEAMS_FS_BUCKET || AGENTTEAMS_MINIO_BUCKET`），
缺变量时 `collaboration-files/route.ts` 直接 `error('文件存储未配置', 503)`。安装脚本创建的
`agentteams-dashboard` 容器只注入了 `AGENTTEAMS_FS_ENDPOINT/ACCESS_KEY/SECRET_KEY`，**没有 bucket**；
controller 的 embedded MinIO（`http://127.0.0.1:9000`，bucket `agentteams-storage`）一直正常，
所以「文件存在但页面为空」。

**先确认不是数据问题**：

```powershell
docker exec agentteams-controller sh -c "mc alias set local http://127.0.0.1:9000 admin <password> >/dev/null 2>&1; mc ls local/agentteams-storage/teams/<app>/shared/tasks/<task>/artifacts/"
```

**处理（改容器，不改镜像）**：

```powershell
# 1. 取现有 env，追加 bucket（其它变量原样保留；文件放 .tmp，已被 .gitignore 忽略）
docker inspect agentteams-dashboard --format "{{range .Config.Env}}{{println .}}{{end}}" |
  Set-Content .tmp\dashboard.env.new -Encoding utf8
"AGENTTEAMS_FS_BUCKET=agentteams-storage" | Add-Content .tmp\dashboard.env.new -Encoding utf8

# 2. 重建（保留 network / 端口 / 卷 / restart 策略；镜像取 lock 里 control.dashboard 的 digest）
docker stop agentteams-dashboard
docker rename agentteams-dashboard agentteams-dashboard-bak
docker run -d --name agentteams-dashboard --restart unless-stopped `
  --network agentteams-net -p 127.0.0.1:13000:3000 `
  -v agentteams-dashboard-data:/data/agentteams-dashboard `
  --env-file .tmp\dashboard.env.new `
  <lock 中 control.dashboard 的镜像 tag@digest>
```

**验证**：

```powershell
# 登录必须带尾部斜杠（否则 308 且 body 为空）；账号口令从环境变量或安装时保存的文件读取，不要回显
POST http://127.0.0.1:13000/api/auth/login/   {"username":"admin","password":"***"}
# 任务产物目录应 200 且含 artifacts/
GET  http://127.0.0.1:13000/api/agentteams/collaboration-files/?prefix=&room=<url-encoded roomId>&taskId=<taskId>
GET  http://127.0.0.1:13000/api/agentteams/collaboration-files/?prefix=artifacts/&room=...&taskId=...
python scripts/smoke.py    # 应有 [PASS] dashboard storage: bucket=agentteams-storage
```

**注意**：

- `smoke.py` 的 `dashboard storage` 检查覆盖两种情况：dashboard 缺 bucket（FAIL）、
  bucket 与 controller 的 `AGENTTEAMS_MINIO_BUCKET` 不一致（FAIL）；dashboard 容器不存在时只 WARN。
- 重装 Dashboard 若沿用旧脚本仍会复现（installer 缺陷），上游草稿见
  `docs/upstream-issues/agentteams-05-dashboard-missing-fs-bucket.md`；重装后先跑 smoke。
- 界面报错里的 `/api/agentteams/collab/files/` 不是真实路由（真实路由是 `collaboration-files`），
  不要按这个路径排查。
- 关联 issue：`#56`。

## 11. 重启后回复投递失败 / 幽灵 pending（2026-12-06，p20 起自愈）

**症状**：重建或重启 Worker 之后，Leader 能认领新消息、也能建 DAG，但
① 对个人房间/任务房间的回复投不出去；② 节点完成通知丢失，主任务停在 `in_progress`。
日志里是 `matrix.failed {"message": "worker runtime state changed"}`。

**根因**：容器重建换了进程身份，controller 侧仍保留上一代进程创建的 `pending` 操作。
认领被补丁 0004 兜住（跳过），但「投递/完成」没有兜底，事件反复失败并继续占住房派发位。

**处置（p20 之后通常自动完成）**
1. 升级/重建后确认镜像：`docker inspect agentteams-worker-<name> --format '{{.Config.Image}}'`；
2. 看启动日志是否有 `matrix.foreign_executions_cleared` 与若干
   `matrix.foreign_execution_cancelled`（补丁 0012 的自动清理）；
3. 若仍看到 `matrix.foreign_execution_cancel_failed "Worker Matrix input not found"`：
   这些是 controller 侧已经没有事件文件的「幽灵 pending」，API 删不掉，只能
   - 等它自然淘汰，或
   - 重建这个 Worker（`agt delete worker` + `agt apply -f build/<app>/agentteams.yaml`，会换新的账号态）；
4. 任务轨自检：`python scripts/closure_watch.py --min-age 5`；对话轨自检：给该 Worker 个人房间发一条
   `probe: reply pong only`，看是否在 2 分钟内回复。

**不要做**：直接 `docker restart`/`docker start` Worker（会绕过 controller，触发 `HTTP 401` 死循环）。


### 11.1 重建 Worker（拿回干净账号态）

适用于：幽灵 pending 经 API 删不掉、或某 Worker 的会话状态反复被围栏拒绝。

```bash
# 1) 备份（在 worker 容器内打包，再拷回宿主）
docker exec agentteams-worker-<name> sh -c "tar czf /tmp/b.tgz -C /root/agentteams-fs/agents/<name> runtime"
docker cp agentteams-worker-<name>:/tmp/b.tgz .tmp/<name>-runtime-<ts>.tgz

# 2) 它在团队里时，先换临时 leader：GET /api/v1/teams/<team> -> 改 role -> PUT
#    agt delete worker 直接删会 409；PUT team 删掉唯一 leader 会 400

# 3) 删 Worker
docker exec agentteams-controller agt delete worker <name>

# 4) 重建：整份渲染文件可能“报 configured 但没建”，用单文档再 apply 一次
docker exec agentteams-controller agt apply -f /tmp/_<name>.yaml
docker exec agentteams-controller agt worker wake --name <name>

# 5) 验收
docker exec agentteams-controller agt get workers -o json      # 5 个 Running
docker exec agentteams-controller agt get teams -o json        # Active，leader/readyWorkers 正确
python scripts/chat_probe.py <name> "probe: reply pong only" 120  # 10 秒内应回 pong
```

实测代价约 5 分钟；任务数据在 controller 侧，不受影响。

## 12. 休眠/唤醒截断推理 → 恢复重放（2026-12-07 实测）

**症状**：Worker 显示「休眠中」，或唤醒后长时间停在 `inference.begin` 不结束（CPU 100%、无工具事件），
期间新消息没有回应，看起来像死掉。日志里 `event_id` 以 `recovery:` 开头，`attempt` 递增（1→2→3…），
被打断时以 `inference.failed` + `InterruptedError: Worker is shutting down` 收尾。

**根因**：`agt worker sleep` / `agt update worker`（重建容器）/ `docker restart` 在 DSH 回合执行中把容器停掉，
`run_dsh` 抛 `InterruptedError`，该条消息留在 `pending`；下次 boot 会用同一 checkpoint **重跑整个回合**。
本次 `tradingagents-lead` 的 checkpoint 含 49 步工具调用，单次重放耗时 6 分 29 秒（14:45:23 → 14:52:02）。
重放期间不是死锁，但在它跑完之前新消息只能排队。

**处置（本次验证有效）**：

1. `agt worker wake --name <worker>` 之后**不要再打断**，让它把重放跑完；
2. 等到 `inference.end exit_code=0`，`runtime/matrix/state.json` 的 `pending` 会自动清空；
3. 验证三件事：
   - 个人房间发 `probe: reply pong only`，应在 10 秒内回复（本次 6 秒）；
   - 再 `sleep` + `wake` 一次，`runtime.ready` 应在 5 秒内出现（本次 4.5 秒）；
   - 新 boot 的日志里不应再出现 `recovery:` 开头的 `inference.begin`。

**规则**：

- 回合进行中不要 `sleep` / `update worker` / `restart`；先看日志最后一条是否是 `inference.begin` 没有对应的 `end`；
- 必须停时，优先 `agt task cancel` 让 execution 进终态，而不是直接停容器；
- `scripts/rotate_worker_tokens.py` 已经按这个原则跳过有 `in_progress` 任务的团队（`--force` 才覆盖）；
- 重放期间发消息只是排队，不要当成 Worker 坏了去反复 sleep/wake——每打断一次，就多一次重放。


## 13. 会话被 `not admitted` 粘住：复位 Worker 的 Matrix 状态（2026-12-09）

**症状**（在 `chipdeep-lead`、`tradingagents-verifier`、`tradingagents-lead` 各复现）：

```text
matrix.failed  {"message": "worker runtime state changed"}
matrix.poisoned_abandon_failed  {"message": "backfill or verify the room's missing history before new inference"}
turn.failed  Message is not admitted for normal inference or tools
```

表现是该 Worker 对新消息、对任务 recovery 全部不再响应；`agt update worker --image` 重建容器也救不回来。

**根因**：`/root/agentteams-fs/agents/<worker>/runtime/matrix/state.json` 里的 `consumers` / `rooms` / `pending`
绑定在某个 native start（instance_id + process_id）上。容器重建后这份快照仍指向旧 start，
控制器每次准入都与当前执行记录冲突，于是永久拒绝；而本地快照又让 bridge 无法注册新 consumer。

**复位**（1 分钟，无损）：

```powershell
python scripts/reset_matrix_state.py --worker <name> --dry-run
python scripts/reset_matrix_state.py --worker <name> --apply
```

脚本会先把原快照备份到 `evals/results/recovery/<worker>-state-<utc>.json`，
只清空 `pending` / `consumers` / `rooms`，保留 `schema_version` / `kind` / `member_prefix` / `active_start`，
然后重启容器。Worker 会注册新的 native consumer、重新 sync 并补齐房间历史。

**判据**：`docker logs agentteams-worker-<name>` 出现 `runtime.ready` 后，发一条探针消息应看到
`inference.begin` → `inference.end exit_code 0`（chipdeep-lead 实测 60 秒内完成）。

**注意**：复位只修复「Worker 能再工作」，不会重放已消费的 handoff。若某个执行节点因此卡在
`in_progress`，仍需 Leader `replan` 该节点或重建任务。
