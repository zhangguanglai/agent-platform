# AgentPlatform

## 这个仓是什么

AgentTeams + DSH 的控制面配置仓。它管理多个业务应用的 Agent 研发小队配置，不存放业务代码。

## 四层架构

```text
AgentPlatform（配置面）
  → AgentTeams（控制面，上游，不 fork）
  → DSH Worker（执行面，上游，锁镜像 digest）
  → chip-deep / tradingagents（业务面，各自独立仓）
```

## 硬约束

- 不修改 AgentTeams / DSH 上游源码；补丁只放 `patches/`，构建镜像并锁 digest。
- 不提交任何 token、密码、`.env`、数据库、行情数据。
- 一个应用一个 Team、一个 Gateway Consumer、一个 MinIO 前缀、一个 Matrix Space。
- 业务仓只通过 Git + CI + PR 与平台交互，平台不直接改业务数据。
- Agent 只写 `ai/**` 分支；`main` 必须 PR + CI + 人类批准。
- 不自动合并、不自动发布、不改生产数据。
- 升级只改 `versions/platform.lock.yaml`，一次只升一个平面，保留 N-1 回滚。

## 目录职责

| 目录 | 内容 |
|---|---|
| `profiles/<app>/` | 应用级 Team/Worker/Skills/Prompt 配置 |
| `skills/src/` | 技能源码（SKILL.md） |
| `skills/dist/` | 构建出的 ZIP（可提交或发布） |
| `prompts/` | Manager / Leader / Worker 提示词 |
| `policies/` | 权限、分支保护、审批矩阵 |
| `tasks/templates/` | 任务 spec/acceptance/result 模板 |
| `evals/` | smoke 与场景回归 |
| `scripts/` | render / apply / smoke / rollback |
| `versions/` | 平台版本锁 |
| `runbooks/` | 安装、升级、故障处理 |
| `docs/adr/` | 架构决策记录 |

## 当前状态

见 `HANDOFF.md`。先读它，再开始工作。需要全局视角时读 `docs/architecture.md`（一条任务从上到下的完整路径与已知断点）。

变更走 `docs/delivery-flow.md` 的标准闭环：Issue → `ai/**` 分支 → 门禁 → PR（`Closes #N`）→ CI 绿 → 人工合并 → 回填 HANDOFF。

## 验证

```powershell
python scripts/render.py --check
python scripts/smoke.py
```

在没有脚本之前，至少验证：

- 所有 YAML 可解析；
- `agt get workers` 与 `agt get teams` 正常；
- 5 个 Worker Running、`skillWarnings` 为空；
- 能创建一个最小 task 并完成。
