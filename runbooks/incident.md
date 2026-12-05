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
