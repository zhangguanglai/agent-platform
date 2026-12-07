# Runbook：按命名规范重命名一个小队

适用：`docs/naming.md` 修订后需要把现有小队迁到新名字（例如 chipdeep / tradingagents）。
Worker **不能原地改名**，`spec.name` 兼任容器名与 agent 目录，只能删除重建。

> 规范本身见 [docs/naming.md](../docs/naming.md)，决策见 [ADR-0004](../docs/adr/0004-naming-standard.md)，
> 重命名属于 `policies/change-classes.yaml` 里的 **C 类**（集群级、可回滚、需人类批准）。

## 0. 先算清楚影响面

| 对象 | 会变什么 | 不变什么 |
|:--|:--|:--|
| Worker | 名字、容器名、agent 目录、DM 房间 | 角色职责、技能、identity |
| Team | 名字 = 租户（MinIO 前缀 / Gateway ConsumerKey / Matrix Space） | 成员构成 |
| Human | Matrix 用户名 | 审批身份（按新名重建） |

房间历史、任务历史、backlog 里的旧名字**不会迁移**，请把它们当作历史档案。

## 1. 冻结与快照

```powershell
# 平台现状（用 python 捕获，PowerShell 的 > 会写出 UTF-16 BOM）
python -c "import json,subprocess; open('.tmp/pre-rename/workers.json','w',encoding='utf-8').write(json.dumps(json.loads(subprocess.run(['docker','exec','agentteams-controller','agt','get','workers','-o','json'],capture_output=True,text=True,encoding='utf-8').stdout),indent=2))"

# 每个 Worker 的 runtime/（会话、事件游标、pending 队列）
New-Item -ItemType Directory -Force .tmp\pre-rename\state | Out-Null
foreach($w in @('dev-lead')){ docker exec "agentteams-worker-$w" sh -c "tar czf /tmp/state.tgz -C /root/agentteams-fs/agents/$w runtime"; docker cp "agentteams-worker-$w`:/tmp/state.tgz" ".tmp\pre-rename\state\$w.tgz" }
```

`.tmp/` 已在 `.gitignore` 里；这些 tar 含会话与 token，**不要提交**。

## 2. 改配置并渲染

1. `git mv profiles/<old> profiles/<squad>`，改 `profile.yaml` 的 `metadata.name`/`spec.appId`/`tenancy`、
   worker 文件的 `metadata.name` 与 `spec.name`、human 的 `metadata.name`。
2. `python scripts/render.py --check` —— `naming:` 开头的错误都来自命名规范，改到 0 error。
3. `python scripts/selftest.py` —— 13 项必须全 PASS（含两个命名反证用例）。

## 3. 新建（apply）

```powershell
docker cp build\<squad>\agentteams.yaml agentteams-controller:/tmp/new.yaml
docker exec agentteams-controller agt apply -f /tmp/new.yaml
```

**apply 是 upsert，不是删旧建新**：它只新建新名字的对象。旧 Worker 若正好同名（迁移早期常见）
会被直接覆盖，所以先确认目标名字在平台上不存在。

## 4. 删旧

```powershell
# 先删 Team（不会级联删 Worker，只会把它们变成 team=-）
docker exec agentteams-controller agt delete team <old-squad>
# 再删 Worker（位置参数，没有 --name）
foreach($w in @('old-lead','old-verifier')){ docker exec agentteams-controller agt delete worker $w }
docker exec agentteams-controller agt delete human <old-owner>
```

## 5. 验证

```powershell
docker exec agentteams-controller agt get workers          # 新名字 Running
docker exec agentteams-controller agt get teams            # 两个 Team Active、LeaderREADY
python scripts/smoke.py --offline                          # 配置面
python scripts/smoke.py                                    # 活体：Worker 计数、digest、warnings
```

逐项确认：

- [ ] 每个新 Worker `Running`、`skillWarnings` 空；
- [ ] Team `Active` 且 `LeaderReady: true`；
- [ ] 技能目录 `/root/agentteams-fs/agents/<worker>/skills/` 与期望数量一致（不同步就 `sleep` + `ensure-ready`）；
- [ ] identity 里含「平台运行约束」；
- [ ] `agt get humans` 只剩 `<squad>-owner` 与 `admin`。

## 6. 收尾

- `HANDOFF.md` §6.1 记一条（旧名 → 新名、归档路径、结果）；
- 旧名字残留在 `docs/`、`runbooks/`、`policies/` 里的，用 `grep -rn "<old>"` 逐个改；
- 提醒人类：旧 DM 房间与旧 backlog 条目仍是旧名字，新任务一律用新名字。

## 7. 回滚（N-1）

`.tmp/pre-rename/state/*.tgz` 是旧 Worker 的运行时快照；要回滚就重新 apply 旧配置
（`git show <before>:profiles/<old>/…` 渲染）并重复第 3–5 步，**不要**试图把 tar 解回新 Worker 目录。
