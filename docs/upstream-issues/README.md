# 上游 issue 草稿

这里放的是**已经写好、尚未提交**的上游缺陷报告。之所以留在本仓而不是直接开 issue：

- 本仓没有上游仓库的写权限（AgentTeams 与 DSH 都是上游）；
- issue 需要平台版本/digest、复现命令、日志片段三者齐全，缺一项维护者就会先问一遍，来回收窄；
- 先在本仓评审一遍，避免把“我们配错了”写成 bug。

提交时按文件里的 `Title` / `Labels` 填，正文从 `## 环境` 一节开始复制即可。

| 文件 | 目标上游 | 症状 | 严重度 |
|:--|:--|:--|:--|
| `agentteams-01-assignment-does-not-wake-sleeping-worker.md` | AgentTeams | 派发给 Sleeping Worker 的节点永远不动 | 高（阻塞一切无人值守） |
| `agentteams-02-node-status-never-written-back.md` | AgentTeams | Worker 跑完了，节点还是 `assigned` | 高（阻断收口与验收） |
| `dsh-01-prepare-skills-dir-race.md` | DSH / teamharness 适配层 | 并发唤醒后 `refusing to replace unmarked skill directory` | 中（可串行绕行） |
| `dsh-02-session-recovery-message-not-admitted.md` | DSH | 容器重启后会话恢复失败，且重发会再命中 | 中（可 sleep→wake 绕行） |
| `dsh-03-message-not-admitted-after-failed-turn.md` | DSH / teamharness 适配层 | 一次失败的 turn 之后整段会话不可用，任务静默停在 planned，重发同一条消息仍命中 | 高（静默丢任务，需重建容器） |
| `agentteams-03-ingested-inputs-never-dispatched.md` | AgentTeams | 消息已 ingest 进 `runtime/matrix` 却永不 claim，且所有跳过分支都不打日志 | 高（静默丢工作、不可观测） |
| `agentteams-05-dashboard-missing-fs-bucket.md` | AgentTeams（dashboard installer） | 安装脚本不给 Dashboard 注入 `AGENTTEAMS_FS_BUCKET`，产物页固定 503「文件存储未配置」 | 中（产物页不可用，数据无损） |

证据都来自本仓 `evals/results/S-001-*.json` 与 `docker logs`，时间戳是 UTC。

## 提交前的检查清单

- [ ] 复现步骤能在干净平台上重放（至少一次）；
- [ ] 版本与 digest 与本仓 `versions/platform.lock.yaml` 一致；
- [ ] 日志里的 Matrix token / LLM key 已删除（只保留 `event`、`timestamp`、错误文本）；
- [ ] 写清“我们目前怎么绕行”，避免维护者以为完全不可用。
