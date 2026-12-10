# AgentPlatform

AgentTeams + DSH 的控制面配置仓。**不存放业务代码**，只管理各业务应用的 Agent 研发小队配置。

```text
AgentPlatform（配置面，本仓）
  → AgentTeams（控制面，上游，不 fork）
  → DSH Worker（执行面，上游，锁镜像 digest）
  → chip-deep / tradingagents（业务面，各自独立仓）
```

## 快速开始

```powershell
python scripts/render.py --check      # 只校验：YAML、引用、与 build/ 是否有漂移
python scripts/render.py --app chip-deep   # 渲染出 build/chipdeep/agentteams.yaml
python scripts/smoke.py               # 静态 + 平台活体冒烟
python scripts/smoke.py --offline     # 只跑静态部分（无 Docker 时）
python scripts/build_skills.py --check     # 技能包与 skills.lock.yaml 是否一致
python scripts/selftest.py            # 反证：故意改坏配置，确认上面的门禁真的会 FAIL
python scripts/test_closure_watch.py  # 纯函数回归：推理挂起/无活动/正常长推理的判定边界
python scripts/smoke_task.py          # S-001 派发冒烟（默认 dry-run，只打印将要发什么）
python scripts/smoke_task.py --apply  # 真派发：自动播种沙箱（仓库+pytest）、发只读任务并等结果
python scripts/git_push.py origin main --dry-run   # 先看会推什么（token 从 $env:GITHUB_PAT 取）
python scripts/closure_watch.py         # 只读：列出卡住的任务/节点/未投递 handoff/推理挂起（--suspend-window 默认 10 分钟）
python scripts/chat_probe.py chipdeep-lead "probe: reply pong only" 120   # 对话轨自检：等到房间里的回复
python scripts/dispatch_probe.py --worker chipdeep-lead   # 只读：worker 里“已接收但从未派发”的 Matrix 输入
python scripts/release_stale_pending.py             # 只读：看各 Worker 的陈旧 pending 规模（默认 dry-run）
python scripts/release_stale_pending.py --worker chipdeep-lead --apply   # 清队列：sleep → 备份 → pending=[] → wake
python scripts/repo_sync.py --repo D:\MyWorkspace\chip-deep --workers all --pytest   # 把业务仓副本 + pytest 送进 worker
python scripts/repo_sync.py --workers all --status   # 只查各 worker 的仓库与 pytest 状态
python scripts/repo_sync.py --exec exec-abc123 --pytest   # 只给这一次执行的工作区播种（节点沙箱）
python scripts/repo_sync.py --repo D:\MyWorkspace\agent-platform --name agent-platform --exec exec-abc123 --pytest --deps "pytest,pyyaml"   # 把平台仓也种进沙箱
python scripts/watch_task_sandbox.py --pytest --interval 2   # 轮询新执行目录并自动播种（跑 S-001 时挂着）
python scripts/repo_bridge.py --worker chipdeep-python-dev --task task-0006            # 抽 worker 侧改动（默认 dry-run）
python scripts/repo_bridge.py --worker chipdeep-python-dev --task task-0006 --apply --pr   # 应用到宿主仓并开 PR
python scripts/intake.py --list                 # 看 backlog（GitHub Issues → 平台需求的记录）
python scripts/intake.py --pull                 # 拉取带 agent:ready 标签的 issue（dry-run）
python scripts/intake.py --pull --apply --limit 3   # 真发：写 spec + 交给 Manager
python scripts/intake.py --status --comment     # 用平台任务状态回填 backlog，并把任务号写回 issue
python scripts/intake.py --new-issue tasks/requests/TASK-0004-intraday-silent-errors.md --apply   # 从本地需求稿直接建 issue
# 改本仓的 issue 打 agent:local：登记 backlog 但不派发给 Worker（沙箱里没有 platform 仓）
```

应用资源清单（先 Worker → Team → Human）：

```powershell
docker cp build/chipdeep/agentteams.yaml agentteams-controller:/tmp/agentteams.yaml
docker exec agentteams-controller sh -c "agt apply -f /tmp/agentteams.yaml"
```

> `agt apply` **没有** `--dry-run` / `--prune`，且顺序敏感：Worker → Team → Human。
> 因此渲染产物固定按此顺序输出文档流。

## 目录

| 目录 | 内容 |
|---|---|
| `profiles/<app>/` | 应用级 Team / Worker / Skills 绑定 / 人 |
| `skills/src/` | 技能源码（`SKILL.md`，唯一事实源） |
| `skills/dist/` | 构建出的 ZIP（由 `scripts/build_skills.py` 生成，可提交） |
| `prompts/` | Manager / Leader / Worker 公共提示词片段 |
| `policies/` | 权限、分支保护、审批矩阵 |
| `tasks/templates/` | 任务 spec / acceptance / plan / result 模板 |
| `evals/` | 冒烟用例与场景回归清单 |
| `scripts/` | render / smoke / build_skills / 迁移导入 |
| `versions/` | 平台版本锁（镜像 digest） |
| `runbooks/` | 安装、升级、故障处理 |
| `docs/architecture.md` | **从上到下的架构总览**（一条任务怎么走完、哪里会断） |
| `docs/adr/` | 架构决策记录 |
| `docs/upstream-issues/` | 上游缺陷草稿（AgentTeams / DSH） |
| `observability/` | 指标与日志口径；`observability/tracing/` 是本机 Langfuse 栈 |

## 硬约束

见 `AGENTS.md`。要点：不 fork 上游、不提交密钥/数据、一应用一 Team/Consumer/MinIO 前缀/Space、
Agent 只写 `ai/**`、不自动合并与发布、升级只改 `versions/platform.lock.yaml` 且一次一个平面。

## 交付流程

变更走 `docs/delivery-flow.md` 的标准闭环：Issue → `ai/**` 分支 → 门禁 → PR（`Closes #N`）→ CI 绿 → 人工合并 → 回填。
它靠四层强制（工具默认路径、`pr-guard` CI、分支保护、`scripts/flow_audit.py` 审计），细节见
[docs/delivery-flow-guard.md](docs/delivery-flow-guard.md)。

## 当前状态

见 `HANDOFF.md`；先建立全局坐标的话，读 `docs/architecture.md`。
