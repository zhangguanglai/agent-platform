# Runbook：回滚

> 回滚是**预期能力**，不是失败。判断标准：升级后 smoke 不全绿、或闭环场景退化，就地回滚，不调试。

## 1. 平台回滚（版本级）

```powershell
# 1) 找到 N-1 快照
dir releases\platform.lock.*.yaml

# 2) 恢复 lock
copy releases\platform.lock.<old-revision>.yaml versions\platform.lock.yaml

# 3) 用旧 digest 重起受影响平面
docker run ... <repo>:<old-tag>@sha256:<old-digest>

# 4) 验证
python scripts/render.py --check
python scripts/smoke.py
```

关键：**回滚必须靠 digest，不靠 tag**。`:latest` 回不去。

## 2. 资源回滚（Team/Worker 级）

顺序与创建相反：Human → Team → Worker。

```powershell
docker exec agentteams-controller sh -c "agt delete team chipdeep-squad"
docker exec agentteams-controller sh -c "agt delete worker chipdeep-python-dev"
```

- 删 Team 不会自动删 Worker，必须单独删。
- 删完跑 `docker ps -a --filter name=agentteams` 确认没有残留容器。

## 3. 仓库回滚（业务仓）

| 场景 | 动作 |
|:--|:--|
| PR 未合并 | 关闭 Draft PR，删 `ai/**` 分支 |
| 已合并但未发布 | `git revert <sha>` 走新 PR；不改历史 |
| 已发布 | 先回退部署镜像到上一 tag，再 revert 代码 |

- `main` 永远不用 `reset --hard` + force-push。
- Agent 分支可以删，但删之前把证据（`test-report.md`）复制到任务目录或 Issue。

## 4. 回滚后必做

- [ ] `python scripts/smoke.py` 全 PASS
- [ ] 跑 `evals/smoke/S-001-squad-minimal-loop.md`
- [ ] 在 HANDOFF.md 记：什么版本、为什么回滚、观察到什么
- [ ] 开任务调查根因（回滚不等于结案）

## 5. 不可回滚的东西

- 已经合并进 `main` 并对外发布的语义变更 → 只能前进修复。
- 已经泄露的凭证 → 回滚无效，必须轮换（`agt rotate`）。
- 已被 Agent 写入生产数据 → 回滚代码无效，按数据恢复流程处理。

遇到以上任一条，**先叫人**。
