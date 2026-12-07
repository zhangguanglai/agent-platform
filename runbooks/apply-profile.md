# Runbook：把 profile 应用到控制面

> 目标：把 `profiles/<app>/` 的改动变成控制面上的 Worker/Team/Human。
> 顺序敏感：**Worker → Team → Human**。`agt apply` 没有 `--dry-run`、没有 `--prune`。

## 1. 本地校验（不连平台）

```powershell
python scripts/render.py --check          # 配置合法 + 与 lock 一致
python scripts/build_skills.py --check    # dist 与 skills.lock.yaml 一致
python scripts/smoke.py --offline         # 静态门禁
```

任一条 FAIL 就停下，不要带着错配置去 apply。

## 2. 渲染

```powershell
python scripts/render.py --app chip-deep
# 产物：build/chip-deep/agentteams.yaml（7 个 doc，按 Worker* → Team → Human 排序）
```

## 3. 技能包

```powershell
python scripts/build_skills.py            # 重建 dist/*.zip + skills.lock.yaml
```

上传技能（二选一，按当前环境）：

```powershell
# A. 通过 Controller 发布到资产目录（v1.2.9 的 agt 有该命令：agt skill publish -f <zip>）
docker cp skills/dist/chipdeep-guardrails.zip agentteams-controller:/tmp/
docker exec agentteams-controller sh -c "agt skill publish -f /tmp/chipdeep-guardrails.zip"

# B. 直接放进 Worker 技能目录（无 Controller 发布通道时；先备份原目录）
docker cp agentteams-controller:/root/worker-skills .\backup\worker-skills
docker cp skills/src/chipdeep-guardrails agentteams-controller:/root/worker-skills/chipdeep-guardrails
```

> 6 个 `chipdeep-*` 技能是历史手工放置的，`skills/builtin.yaml` 只登记**上游内置**技能。
> 上传后确认 `ls /root/worker-skills` 包含新目录。
> `-f` 需要一个**恰好一个顶层目录**的 ZIP；`scripts/build_skills.py` 产出的就是这种结构。

### 3.1 Worker 名全局唯一 + 技能怎么才算真到位（2026-12-07 教训）

- **Worker 名在平台上全局唯一，且同名即覆盖**。`agt apply` 遇到同名 Worker 不是报错，而是把它的
  identity/skills 改成新配置；随后建 Team 才会以 `already a member of Team X` 失败——此时伤害已经造成。
  所以 `render.py` 会跨 profile 检查重名；新增应用时先想清楚前缀（如 `ta-*`）。
- `agt skill publish -f <zip>` **只写资产目录**，不会进 Worker；`agt get workers -o json` 里
  仍会出现 `Skill assignment warning: ... Worker copy missing`。
- 真正生效的三步：把技能目录放到 controller `/root/worker-skills/<skill>/`（含 `SKILL.md`）→
  重 `agt apply`（warning 清零）→ `agt worker sleep --name X` 再 `agt worker ensure-ready --name X`，
  技能才会物化到 `/root/agentteams-fs/agents/<worker>/skills/<skill>`。
  不重启的 Worker 目录是空的，但 controller 上层已不报 warning——**验收要进容器看目录**。

## 4. 应用

```powershell
docker cp build/chip-deep/agentteams.yaml agentteams-controller:/tmp/app.yaml
docker exec agentteams-controller sh -c "agt apply -f /tmp/app.yaml"
```

- 先确认人类账号存在：`docker exec agentteams-controller sh -c "agt get humans"`
- YAML 里的 `admin` / `@admin:...` 是占位，必须换成真实 Matrix 用户。
- Worker 只能属于一个 Team；Team 有且只有一个 `team_leader`。

## 5. 核对

```powershell
docker exec agentteams-controller sh -c "agt get workers -o json"
docker exec agentteams-controller sh -c "agt get teams -o json"
python scripts/smoke.py
```

期望：5 Worker `phase=Running`、`skillWarnings` 为空、Team `phase=Active`、`leaderReady=true`。

## 6. 常见失败

| 现象 | 原因 | 处理 |
|:--|:--|:--|
| Worker 一直 `Pending` | 镜像拉取失败/资源不足/Matrix 账号冲突 | `docker logs agentteams-worker-<name>`；查 controller 日志 |
| `skillWarnings` 非空 | 技能名不在 `/root/worker-skills` | 先上传技能，再 apply |
| Worker 收不到消息 | `groupAllowFrom` 不含发送者 | 核对 Team/Human 的 Matrix ID 与房间成员 |
| Team 建了但没有 Leader | `team_leader` 未匹配 Worker 名 | 检查 `team.yaml` 的 `team_leader` 与 `workerMembers` |

## 7. 回滚

删除顺序与创建相反：Human → Team → Worker（删 Team 不会自动删 Worker）。

```powershell
docker exec agentteams-controller sh -c "agt delete team chipdeep-squad"
docker exec agentteams-controller sh -c "agt delete worker <name>"
```

删完必须再跑一次 `python scripts/smoke.py`，确认没有残留容器。
