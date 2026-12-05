# Runbook：升级一个平面

> 铁律：**一次只升一个平面**，改 `versions/platform.lock.yaml`，保留 N-1 可回滚。
> 升完必须能回答：旧 digest 是什么、怎么退回去、退回去要几步。

## 0. 升级前

```powershell
python scripts/smoke.py                    # 基线必须全 PASS，否则先修
copy versions\platform.lock.yaml releases\platform.lock.<revision>.yaml
docker image inspect <old-ref> --format '{{json .RepoDigests}}'   # 记录旧 digest
```

## 1. 选平面

| 平面 | 影响 | 风险 |
|:--|:--|:--|
| `control`（controller/dashboard） | 全部 Worker 的编排与 API 契约 | 高：manifest apiVersion 可能变 |
| `manager` | 任务派发与汇总 | 中：`:latest` 无版本标签，必须锁 digest |
| `worker`（DSH） | 执行能力与权限模式 | 中：DSH 实验性，环境变量可能失效 |
| `llm` | 模型 ID 与网关 | 低：改 ID 即可回退 |

## 2. 取新 digest

```powershell
docker pull <repo>:<new-tag>
docker image inspect <repo>:<new-tag> --format '{{json .RepoDigests}}'
```

把 `repo:tag@sha256:<new>` 写进 lock 对应 plane 的 `images`，同时：
- 更新该 plane 的 `version`；
- 在 `rollback.previous` 填旧快照的 revision；
- `metadata.revision` 递增（格式 `YYYY.MM.DD.<n>`）。

## 3. 应用与验证

```powershell
python scripts/render.py --check           # lock 改了要重新渲染校验
python scripts/smoke.py
```

升级 `control` 时额外确认：
- `agt get workers` 的 `apiVersion` 仍是 `agentteams.io/v1beta1`；
- `agt version` 与 lock 一致；
- Dashboard 能打开，Team 仍 `Active`。

## 4. 判定

- 全 PASS → 提交 lock 变更 + 更新 HANDOFF.md「平台运行态」段。
- 任一 FAIL → 立刻回滚（见 `runbooks/rollback.md`），不要"再调调看"。

## 5. Manager 的特殊处理

上游只发 `:latest`，无版本标签。因此：

1. 升级前必须 `docker inspect` 取当前运行镜像 digest 并写入 lock（`pinStrategy: digest-of-running-image`，`tagPinned: false`）；
2. 升级后如果 digest 与 lock 不一致，视为**静默漂移**，smoke 会报 FAIL；
3. 不允许用 `:latest` 直接重启来"升级"。

## 6. 记录

在 HANDOFF.md 写：

```text
2026-12-06 升级 worker: v1.2.9@sha256:1c33... -> v1.2.10@sha256:9f2e...
验证：smoke.py 全 PASS，S-001 通过
回滚：releases/platform.lock.2026.12.05.1.yaml
```
