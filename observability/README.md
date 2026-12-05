# 可观测性

> 目标：任务失败时能在 **5 分钟内**回答"卡在哪个门、谁在做、证据在哪、花了多少 token"。
> 本仓不部署监控栈；这里定义**看什么、在哪看、什么算异常**。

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
| Manager `ready` | `agt get managers -o json` | 已知 false | 不影响执行，不阻塞；若转 true 则更新 lock 的 `requireManagerReady` |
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

```powershell
docker exec agentteams-controller sh -c "agt tracing --help"   # 按 Agent/team/session/task 查
```

判读顺序：**会话 → 工具调用 → 模型输出 → 环境错误**。
只看到模型输出没有工具调用，通常意味着 Agent 在"背答案"而不是执行。

## 5. 告警口径（人工代行）

当前没有自动告警，用 `scripts/smoke.py` 定时跑（计划任务 / CI 定时）：

- 任一 FAIL → 立刻看；
- `manager ready=false` 属已知 WARN，不要因此报警；
- 连续两次 FAIL 同一项 → 开任务修，不要靠人工重启续命。

## 6. 隐私与合规

- Trace 与日志里不得出现真实 Key、账户、行情明细。
- 排查需要贴日志时，先脱敏（`sk-`、`ghp_`、邮箱、账户 ID）。
- 任务证据落盘到业务仓，不落到本仓（平台仓不放业务数据）。
