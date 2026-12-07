# AgentPlatform 架构总览（从上到下串起来）

> 这份文档回答一个问题：**一条需求从人说出口，到代码合进业务仓，中间经过了谁、留下了什么、在哪里会断。**
>
> 它不重复 `AGENTS.md` 的目录职责，也不重复 `HANDOFF.md` 的当前进度。读法：
> 先看 [§2 全景](#2-全景一条链) 建立坐标，再看 [§4 一次任务的完整路径](#4-一次任务的完整路径从一句话到一次合并)，
> 需要排查时直接跳 [§9 失败模式地图](#9-失败模式地图实测过的断点)。

- 相关文档：决策记录 [`docs/adr/`](adr/)；运行手册 [`runbooks/`](../runbooks/)；可观测 [`observability/README.md`](../observability/README.md)；当前进度 [`HANDOFF.md`](../HANDOFF.md)。
- 文档里的地址、端口、容器名、digest 均是**本机实跑核对过**的值，不是示意。

---

## 1. 一句话

> **配置面声明意图，控制面调度任务，执行面写代码，业务面经 PR 收口；四个平面之间只通过 Git、Matrix 事件、任务 DAG 和 OTLP 四种协议交互。**

任何越界（平台直接改业务数据、Worker 直接推 `main`、Agent 之间直接改对方工作区）都是架构错误，不是操作失误。

---

## 2. 全景：一条链

```text
 人（chipdeep-owner / 管理员）
   │  ① 写需求（task-<id> 七件套），或直接在 Dashboard / Matrix 里说一句话
   ▼
┌──────────────────────────── 配置面：AgentPlatform 本仓 ────────────────────────────┐
│  profiles/<app>/            版本声明 + 团队/Worker/技能/Prompt 意图                │
│  versions/platform.lock.yaml 四个镜像的 repo:tag@sha256（唯一版本事实源）           │
│  scripts/render.py          profiles → build/<app>/agentteams.yaml（可 diff）       │
│  scripts/smoke.py · selftest.py · dispatch_probe.py · closure_watch.py  只读校验    │
│  policies/ tasks/templates/ prompts/ evals/ runbooks/ docs/adr/                    │
└──────────────────────────────────────┬────────────────────────────────────────────┘
                                       │ ② render --check → agt apply -f（声明式，可回滚）
                                       ▼
┌──────────────────────── 控制面：AgentTeams（上游，固定版本，不 fork）────────────────┐
│  controller  agentteams-controller:8090（容器内）                                  │
│    · 资源库（Team/Worker/Manager/Human/Task）、版本与 digest 校验                  │
│    · Matrix homeserver :6167（对外 127.0.0.1:18080），房间/事件                    │
│    · MinIO 前缀、Gateway Consumer、技能仓库 /root/worker-skills                     │
│  manager     agentteams-manager（容器名），runtime=deepseek-harness                 │
│    · 收人话 → 建主任务 → 把 handoff 投给 Team Leader                               │
│  dashboard   http://127.0.0.1:13000（Next.js，只读运维台 + 配置入口）               │
└──────────────────────────────────────┬────────────────────────────────────────────┘
                                       │ ③ 任务 DAG（task → nodes）/ Matrix 消息 / 房间事件
                                       ▼
┌────────────────────── 执行面：DSH Worker（上游运行时，锁镜像 digest）────────────────┐
│  5 个容器，按需启停（空闲 scale-to-zero）：                                         │
│    agentteams-worker-dev-lead       team_leader  拆节点、派活、收口                │
│    agentteams-worker-repo-analyst   仓库/影响面                                    │
│    agentteams-worker-python-dev     实现                                           │
│    agentteams-worker-verifier       独立复跑                                       │
│    agentteams-worker-code-reviewer  只读评审                                       │
│  每个容器 = runtime_supervisor + matrix_bridge + receipts + health                 │
│    · matrix_bridge 收房间消息 → 调 DSH headless run（每任务一次）→ 回写任务状态     │
│    · 技能来自 /root/worker-skills，工作区 /root/agentteams-fs/agents/<name>/        │
└──────────────────────────────────────┬────────────────────────────────────────────┘
                                       │ ④ clone / branch ai/** / commit / push / PR
                                       ▼
┌──────────────────────── 业务面：chip-deep（独立仓，冻结窗口内只读）──────────────────┐
│  只经 Git + CI + PR 与平台交互；main 受保护；任务证据落 .agent/tasks/<task>/         │
└────────────────────────────────────────────────────────────────────────────────────┘

         观测面（横切，不属于任何一层）：Matrix 房间 · 任务表 · 容器日志 · OTLP → Langfuse
```

四条链路的协议边界：

| 链路 | 协议 | 谁写给谁 |
|:--|:--|:--|
| 配置 → 控制面 | 声明式 YAML（`agt apply -f`） | 人/CI → controller |
| 控制面 → 执行面 | 任务 DAG（`runtime/task` RPC）+ Matrix 房间消息 | manager / leader → worker 容器 |
| 执行面 → 业务面 | **worker 产 diff → 宿主 `repo_bridge.py` → 业务仓 PR**（A+，见 §2.1） | worker 不持有凭据；push 发生在宿主 |
| 执行面 → 观测面 | OTLP/HTTP（直连 Langfuse，无 Collector） | worker → `agentteams-tracing-*` |

### 2.1 仓间交互矩阵（谁读谁、谁写谁、用什么身份）

先纠一个常见误解：**控制面与执行面不是本仓维护的“仓”**，它们是两个上游镜像
（`versions/platform.lock.yaml` 锁 digest）。所以“四仓”严格说是：

```text
配置仓 agent-platform（我们维护）
   ├─ 声明 ─► 控制面 AgentTeams（镜像，上游）
   │              └─ 派任务 ─► 执行面 DSH（镜像，上游）
   │                              └─ 产 diff ─► 业务仓 chip-deep（独立仓）
   └─ 只经 PR 读业务仓的合并结果，从不直接写
```

| # | 链路 | 方向 | 协议 / 形态 | 身份与凭证 | 同步性 | 断了的样子 |
|:--|:--|:--|:--|:--|:--|:--|
| 1 | 配置 → 控制面 | 本仓 → controller | `agt apply -f build/<app>/agentteams.yaml`（声明式 YAML） | controller 容器内 `cli-token` | 同步，秒级 | `agt apply` 报错；运行态保持旧值 |
| 2 | 人 → Manager | 人 → manager 容器 | Matrix `PUT /rooms/<room>/send/m.room.message` | admin 账号（在 manager 容器 env，不落宿主机文件） | 同步，约 15–60 秒回执 | 房间里有字，没有任何任务 |
| 3 | Manager → 控制面 | manager → controller | `mcp__teamharness__task` → `runtime/task` RPC | manager 的 Matrix token | 同步 | 主任务 `planned`、`nodes=[]` |
| 4 | 控制面 → 执行面（唤醒） | controller → worker 容器 | 派发 + `agt worker wake`（**实测派发不唤醒**，§9-①） | controller 内部 | 异步 | 容器 `Exited`、节点停 `assigned` |
| 5 | Leader → Worker | chipdeep-lead → 4 个 worker | 任务 DAG（`runtime/task`）+ 房间消息 | leader / worker 的 Matrix token | 异步 | 节点 `assigned` 不动（§9-④/⑤） |
| 6 | Worker → 业务仓 | **worker → 宿主 → 业务仓**（A+） | worker 只产 `git diff`；宿主 `repo_bridge.py` 做守卫、apply、commit、push、开 PR | `github_pat` **只在宿主**，容器内没有 | 半自动（人触发脚本） | patch 被守卫拒（>3 文件/>400 行/数据目录）；PR 建不出 |
| 7 | 执行面 → 观测面 | worker → Langfuse | OTLP/HTTP `/api/public/otel`，头带 `x-langfuse-ingestion-version: 4` | Langfuse pk/sk（Basic） | 异步批量 | `events_full` 不增长、`agt tracing` 空 |
| 8 | 本仓 → GitHub | 宿主 → GitHub | `git_push.py`（git）+ PR REST | `github_pat`（需 Workflows 权限） | 手动 | push 被分支保护拒、PR 建不出 |

一条写代码任务的时序（Mermaid，GitHub 可直接渲染）：

```mermaid
sequenceDiagram
    autonumber
    actor H as 人（chipdeep-owner）
    participant GH as GitHub Issues（chip-deep）
    participant I as 宿主 intake.py / backlog
    participant M as Manager 容器
    participant K as controller
    participant L as chipdeep-lead
    participant W as worker（如 chipdeep-python-dev）
    participant B as 宿主 repo_bridge.py
    participant R as 业务仓 chip-deep
    participant CI as 业务仓 CI

    H->>GH: 建 issue（agent-task 模板：TASK-ID/目标/范围/验收/风险）
    H->>I: python scripts/intake.py --pull --apply（打 agent:ready）
    I->>I: 写 tasks/backlog/<app>/backlog.json + spec.md
    I->>M: Matrix 发送结构化需求（含任务 ID 与验收）
    M->>K: mcp task create → 主任务 task-<hex>
    K-->>L: handoff queued（runtime/task 通知）
    Note over K,L: 最脆的一跳：queued 可能永远不变 delivered（§9-⑤）
    L->>K: task plan 拆 DAG，节点 assigned
    K-->>W: 派发（实测不会唤醒 Sleeping worker，§9-①）
    W->>W: DSH run：读 /workspace 仓副本、跑 pytest、产 diff、写证据
    W-->>B: 宿主 docker exec 抽 patch（worker 无凭据）
    B->>B: 守卫 R4：≤3 文件、≤400 行、禁 data/.env/*.db/密钥
    B->>R: apply → commit on ai/<task> → push → 开 PR
    R->>CI: 触发流水线（语法/单测/静态检查）
    CI-->>H: checks 全绿（R5）
    H->>R: 人类复核 + 合并（G6）
    H->>I: python scripts/intake.py --status --comment
    I->>GH: 评论任务号 + 状态回写（R8 审计线闭合）
    Note over H,R: 发布（G7）是人的动作，Agent 无发布权限
```

配置仓只出现在链路 1 与“本仓 → GitHub”（改 `profiles/` → render → apply → PR），
**它从不直接写业务仓**；业务仓对平台的“反向”也只有 PR 状态可读。

**判定顺序**：先看任务表（`agt task get`），再看房间事件（Matrix 历史），再看
推理（Langfuse trace），最后看环境（`docker logs`）。四层依次收窄，跳步会误判。

### 2.2 一个应用、多个代码仓（ADR-0003，规划中）

第 4 层业务应用可能拆成多个仓（后端 / 前端 / 部署）。平台的处理方式：

```text
应用 appId ──┬── 一个 Team（chipdeep-squad / tradingagents-squad）
             ├── 一个 Gateway Consumer + 一个 MinIO 前缀 + 一个 Matrix Space
             ├── 一组 Worker（共享 skills / prompts / guardrails）
             └── N 个仓（spec.repos[]）
                   ├── backend  role: primary    → 任务默认目标
                   ├── web      role: secondary
                   └── infra    role: infra
```

规则（详见 [ADR-0003](adr/0003-multi-repo-app-model.md)）：

1. **不按仓拆 Team**：仓是任务级属性，不是组织边界。
2. **一个任务只改一个仓**：任务 spec 带 `repo: <id>`；跨仓改动拆成多个任务，用 `dependsOn` 串成 DAG，
   不做跨仓原子提交。
3. **同步与 PR 都按仓路由**：`repo_sync` 把每个仓放到 `/workspace/<basename>` 与沙箱 `./<basename>`；
   `repo_bridge` 只从任务指定的仓抽 patch、只向该仓开 PR。
4. **业务仓不进版本锁**：`versions/platform.lock.yaml` 只锁平台镜像与补丁，业务版本由业务仓自己的 tag 表达。
5. **issue 路由靠标签**：`app:<appId>` + `repo:<id>`；缺省取 `primary`，不猜。

现状：`spec.repo`（单仓）仍是合法写法，render 会把它归一成 `repos[0]`；
多仓改造按 [issues #31–#34](https://github.com/zhangguanglai/agent-platform/issues/31) 推进，
第二个应用的接入见 [tradingagents-onboarding.md](planning/tradingagents-onboarding.md)。

---

## 3. 四条硬边界（ADR-0001）

1. **配置仓不跑业务代码**：本仓只有 YAML / Python 脚本 / Markdown。业务逻辑永远在业务仓。
2. **运行态不手改**：Controller 里的 Team/Worker 由 `agt apply` 决定；`docker exec` 改容器内的东西只允许用于**只读取证**，改了就记进 `patches/` 或当事故复盘。
3. **业务只经 Git + CI + PR**：平台不直接写业务数据库、不改业务分支、不替业务打 tag。
4. **上游不 fork**：AgentTeams / DSH 缺陷先 L0 观测 → L1 配置绕行 →（有到期日）L2 `patches/` + 自建镜像锁 digest → L3 上游 issue，见 [ADR-0002](adr/0002-upstream-defect-handling.md)。

租户隔离是一维的，且**一个应用一套**：

```text
一个应用 = 一个 Team（chipdeep-squad）+ 一个 Gateway Consumer + 一个 MinIO 前缀（chipdeep-squad/）+ 一个 Matrix Space
```

这条规则让"扩到第二个应用（tradingagents）"变成复制配置，而不是改平台代码。

---

## 4. 一次任务的完整路径（从一句话到一次合并）

以 S-001 只读任务为例，标出每一步**实际产生的东西**，方便任何时刻定位"现在到哪了"。

| # | 步骤 | 实际组件 | 留下的痕迹 | 断了会怎样 |
|:--|:--|:--|:--|:--|
| 1 | 人在 Manager 房间说需求 | Matrix `!wzoGY695…` + manager 容器 | `message.received` 事件 | 无任务产生，房间里有话没人接 |
| 2 | Manager 建主任务 | `mcp__teamharness__task(action=create)` | `task-<hex>`，`title`/`spec` | 任务 `planned` 且 `nodes=[]` |
| 3 | handoff 投给 Leader | controller 的 `runtime/task` 通知队列 | `notifications.handoff={status:"queued", recipient:"chipdeep-lead"}` | **queued 永远变不成 delivered**（§9-⑤） |
| 4 | Leader 收到并拆 DAG | `chipdeep-lead` 的 matrix_bridge + DSH run | `exec-<hex>` 节点，`dependsOn` 链 | 主任务停在 `planned` |
| 5 | 节点派给某个 Worker | 任务 DAG + Worker 房间 | 节点 `assigned`，Worker 容器被拉起 | 容器不启动 = 派发不唤醒（§9-①） |
| 6 | Worker 执行 | `agentteams-worker-<name>` + DSH run | 日志 `task.begin`→`inference.begin`→`tool.begin`；OTLP trace | 首轮可能撞技能目录竞态（§9-②） |
| 7 | Worker 写业务仓 | 业务仓 `ai/<task-id>-<slug>` | commit + 任务目录七件套（`spec/acceptance/plan/progress/test-report/review/result`） | 只写平台仓或写数据目录 = 越界 |
| 8 | 节点回写检查/验证 | `agt task complete` / `turn.failed` | 节点状态 `completed`/`failed`，`executions[]` | **日志有事件、任务表仍 `assigned`**（§9-④） |
| 9 | Leader 收口 | 主任务 `submitted` | 汇总结果 + 证据链接 | 主任务永远 `in_progress` |
| 10 | 人类复核 + 合并 | GitHub PR + 分支保护 | PR #，CI 结果，merge commit | 平台不得自动合并 |
| 11 | 发布 | 人类执行（G7 专属） | release 记录 | Agent 无发布权限 |
| 12 | 观测 | OTLP → Langfuse；`agt tracing` | 一个 turn 一条 trace，`coverage=turn,model,tool` | 只能靠 `docker logs` 猜 |

**判断"卡在哪"的入口**：任务表看状态（`agt task get`），房间看消息（Matrix 房间历史），
Trace 看模型/工具（Langfuse），日志看环境错误（`docker logs agentteams-worker-<name>`）。
四者顺序不能反——先状态，再事件，再推理，最后环境。

### 4.1 企业级交付流程（R0–R8：从需求池到发布）

上面那张表是“一条任务在平台内部怎么走”。企业里跑一条需求，还要有**需求池、门禁、审计线、回滚路径**。
本仓把它们固化成 9 个阶段；每个阶段的产物都是可核对的文件或记录，而不是“某人说做完了”。

| 阶段 | 入口 / 触发 | 谁负责 | 产物（证据） | 门禁 | 不通过时回到 |
|:--|:--|:--|:--|:--|:--|
| **R0 需求入池** | GitHub Issue（`agent-task` 模板，必填 任务 ID / 目标 / 范围 / 验收 / 风险） | 需求方 | `tasks/backlog/<app>/backlog.json` + 每号一份 `spec.md` | 无 `### 验收标准` 不得入池；`agent:hold` 一票阻断 | 退回需求方补验收 |
| **R1 派发** | `python scripts/intake.py --pull --apply` | 平台 | backlog `state=dispatched`、`task_id` 回填 | `closure_watch.py` 不得报 `undelivered` | 唤醒 Leader 后重发 |
| **R2 拆解** | Leader `task plan` 出 DAG | Team Leader | `exec-<hex>` 节点 + `overview` | 每个节点必须有独立验收；单任务 ≤3 模块 | Leader 重拆 |
| **R3 执行** | 节点派给 Worker | Worker | 分支 `ai/<task-id>-<slug>`、`progress.md`、`test-report.md`、diff | `pytest` 全绿；`git status` 干净；不碰 `data/` | 返工，最多 2 次 |
| **R4 交付** | `python scripts/repo_bridge.py --apply --pr` | 宿主脚本 + 人 | `evals/results/bridge-*.json`、业务仓 PR | ≤3 文件 / ≤400 行 / 禁 `data/`、`.env`、`*.db`、密钥 | 收窄改动重出 patch |
| **R5 复核** | 业务仓 CI + `chipdeep-code-reviewer` + `verifier` | CI / 评审者 | `review.md`、CI checks 全绿、独立复跑记录 | CI 红 = 不合并；评审只读不得改代码 | 回 R3 |
| **R6 合并** | 人类批准（**G6**） | 人 | merge commit | 分支保护：`main` 只接 PR | 关 PR 或返工 |
| **R7 发布** | 人类执行（**G7**） | 人 | release 记录 | Agent 无发布权限；保留 N-1 | 回滚到 N-1 |
| **R8 回溯** | `intake.py --status --comment` | 平台 | issue 评论（带任务号）、backlog 状态、trace | 状态必须与 `agt task get` 一致 | 对账后修正 |

```mermaid
flowchart LR
    A["R0 Issue 入池<br/>agent-task + 验收"] --> B["R1 intake 派发<br/>backlog→Manager"]
    B --> C["R2 Leader 拆 DAG"]
    C --> D["R3 Worker 执行<br/>/workspace + pytest"]
    D --> E{"R4 守卫<br/>≤3 文件 ≤400 行<br/>无数据/密钥"}
    E -->|拒绝| D
    E -->|通过| F["R4 repo_bridge<br/>PR 到业务仓"]
    F --> G{"R5 CI + 评审"}
    G -->|失败| D
    G -->|通过| H{"R6 人类合并<br/>分支保护"}
    H -->|批准| I["R7 人类发布<br/>保留 N-1"]
    H -->|驳回| D
    I --> J["R8 状态回写 issue<br/>backlog=trace=任务表一致"]
```

**三条审计线**，用 `TASK-xxxx` 串起来，任何一条断了都说明流程被绕过：

| 线 | 载体 | 能回答的问题 |
|:--|:--|:--|
| 需求线 | GitHub Issue → `tasks/backlog/<app>/` | 这个需求谁提的、验收是什么、当前什么状态 |
| 执行线 | `agt task get` → Langfuse trace → 容器日志 | 谁在跑、跑了多久、卡在哪一层 |
| 交付线 | `ai/**` 分支 → PR → CI → merge commit → release | 改了哪几行、谁批的、什么时候进的 `main` |

**回滚矩阵**（每层都有自己的退路，不必等到最后才想）：

| 改了什么 | 怎么回 | 影响面 |
|:--|:--|:--|
| 配置（`profiles/`） | `git revert` → `render.py` → `agt apply` → `sleep`/`wake` | 只影响 Team/Worker 行为 |
| 平台版本（`platform.lock.yaml`） | 改回上一版 digest → 一次只升一个平面 | 控制面/执行面 |
| 业务代码 | revert PR / 新 PR | 业务仓 `main` |
| 已发布版本 | 回滚到 N-1 release | 生产 |

---

## 5. 四个平面各自的产物

| 平面 | 谁维护 | 交付物 | 验收方式 |
|:--|:--|:--|:--|
| 配置面 | 本仓 + 人/CI | `build/<app>/agentteams.yaml`、技能 ZIP、`versions/platform.lock.yaml` | `render --check`、`build_skills --check`、`selftest.py`、`smoke.py --offline` |
| 控制面 | AgentTeams 上游 | 运行中的 Team/Worker/Manager、Matrix 房间、任务表 | `smoke.py`（容器、digest、worker 健康、team、manager、dashboard、contract） |
| 执行面 | DSH 上游 | 业务仓的 `ai/**` 分支、任务证据、trace | verifier 独立复跑 + reviewer 只读评审 + 人类合并 |
| 业务面 | 业务团队 | 合并进 `main` 的代码、release | 业务仓自己的 CI + 人类批准 |

**只有配置面和执行面会在本仓留下 commit**；控制面与业务面的"产物"是运行态和另一个仓的历史。

---

## 6. 配置怎么变成运行态

```powershell
# 1. 改意图：profiles/<app>/profile.yaml、workers/*.yaml、team.yaml
# 2. 本地校验（不碰平台）
python scripts/render.py --check          # schema + 交叉引用 + 密钥扫描
python scripts/build_skills.py --check    # 技能 ZIP 布局与哈希
python scripts/selftest.py                # 故意改坏，证明门禁真的会 FAIL
python scripts/smoke.py --offline         # 以上三件事的编排

# 3. 渲染成可 diff 的清单
python scripts/render.py                  # → build/<app>/agentteams.yaml（顺序固定，带生成头）

# 4. 上线（声明式，幂等）
docker cp skills/dist/<skill>.zip agentteams-controller:/root/worker-skills/   # 技能先发
docker exec -i agentteams-controller agt apply -f /tmp/agentteams.yaml          # 资源后发

# 5. 活体验证
python scripts/smoke.py

# 6. 走 PR，不直推 main
python scripts/git_push.py --branch ai/<change> --create --pr
```

三条容易忘的规则：

- **`build/` 不进 Git**：它是渲染产物，diff 只用于审查，事实源永远是 `profiles/`。
- **identity 的注入点在 `render.py`**：`spec.runConstraints.leader/worker` 会被拼到每个 Worker 的 `identity` 前面；改 `prompts/*.md` 不会影响线上，改 `profile.yaml` + apply + `sleep`/`wake` 才会。
- **技能发布是独立动作**：`agt skill publish -f <zip>` / 拷进 `/root/worker-skills`，与 `agt apply` 不是同一件事。

---

## 7. 版本与升级

`versions/platform.lock.yaml` 是**唯一版本事实源**，四个平面各锁一个镜像：

| 平面 | 镜像 | 现值 |
|:--|:--|:--|
| control.controller | `agentteams-embedded` | `v1.2.9@sha256:d21b3cb2…` |
| control.dashboard | `agentteams-dashboard` | `v1.4.4@sha256:3a19a250…` |
| manager.manager | `agentteams-harness-deepseek` | `v1.2.9@sha256:1c335122…`（回滚位存 QwenPaw `:latest` digest） |
| worker.worker | `agentteams-harness-deepseek` | `v1.2.9@sha256:1c335122…` |

规则：**一次只升一个平面**，先锁 digest 再 apply，保留 N-1 回滚位；`tag` 只是说明，`digest` 才是事实。
运行时配置（`spec.worker.env`、Manager 切换）也在锁里声明，避免"线上改了、文档没记"。

升级后的固定顺序：升 DSH → 跑 S-001 → 升 AgentTeams。理由见 [ADR-0002](adr/0002-upstream-defect-handling.md)：
执行面的缺陷最多，先换它、先验它，出问题时回滚面最小。

---

## 8. 观测面：三个视角 + 一条追踪链

| 视角 | 看什么 | 入口 |
|:--|:--|:--|
| 业务闭环 | 卡在哪个门、证据齐不齐、返工几次 | 业务仓 `.agent/tasks/<task>/` |
| 编排运行 | 每个 turn 的模型/工具调用、耗时、错误 | Langfuse `http://127.0.0.1:3030`；Dashboard `#console/governance/tracing` |
| 容器健康 | 重启、OOM、认证失败、技能告警 | `docker ps`、`docker logs`、`python scripts/smoke.py` |

追踪链路（本机自建，2026-12-05 打通）：

```text
Worker(DSH) ──OTLP/HTTP──▶ agentteams-langfuse-web:3000/api/public/otel ──▶ ClickHouse
   ▲ 环境变量由 Controller 注入                    │
   │ OTEL_EXPORTER_OTLP_ENDPOINT / _HEADERS        └──▶ Dashboard / agt tracing 查询
```

一个 turn 的 trace 带 `agentteams.worker.name`、`agentteams.team.id`、`agentteams.event.id`、
`room:` 标签，可以把"任务 → 房间事件 → 推理过程"三者对上。**没有 trace 时不要去猜模型**，
先看 Worker 有没有 `OTEL_*` 环境变量。

---

## 9. 失败模式地图（实测过的断点）

这些不是假想风险，是 2026-12-05 实跑踩出来的，按"从下游到上游"排列：

| # | 症状 | 根因 | 处置层级 | 现成工具 |
|:--|:--|:--|:--|:--|
| ① | 节点 `assigned`，Worker 容器 `Exited`，无人唤醒 | 派发链路不唤醒 Sleeping Worker | L1：派发前 `agt worker wake` + `wait-ready`；L3 issue | `scripts/smoke_task.py --prewake`、`scripts/closure_watch.py` |
| ② | 首轮推理失败：`refusing to replace unmarked skill directory` | 镜像内 `prepare-skills.js` 的 marker/`stat`/`rm` TOCTOU | L1：串行化（wake→Ready→再发）；L2 才考虑文件锁 | 日志 grep 该错误串 |
| ③ | Leader 恢复后 `Message is not admitted …`；重发原消息必再失败 | 会话恢复状态机不接受旧消息 | L1：`sleep`→`wake` 重建会话，**不重发** | `runbooks/incident.md` |
| ④ | 日志有 `inference.begin`，任务表仍 `assigned` | 节点状态回写缺失 | L0 先定位回写丢在哪 | `agt task get`、`closure_watch.py` |
| ⑤ | 主任务 `planned`、`roomId=null`、`handoff=queued` 永久不动 | 已 ingest 的消息不进入 dispatch（`pending_sources` 静默 `continue`） | L0：`dispatch_probe.py` 取证；L3 issue（`agentteams-03`） | `scripts/dispatch_probe.py` |
| ⑥ | Worker 起来后每 2 秒 `matrix.failed … HTTP 401` | 用 `docker start` 绕过 controller 启动路径，托盘 token 没同步 | 只用 `agt worker wake`；已起的先 `sleep` 再 `wake` | `runbooks/incident.md` |
| ⑦ | 平台空闲，smoke 报 5 个 Worker 挂了 | scale-to-zero 是**正常态** | 已修：只对 `phase!=Sleeping` 的缺失判 FAIL | `smoke.py` |

处置阶梯（[ADR-0002](adr/0002-upstream-defect-handling.md)）：**L0 观测 → L1 绕行（默认停这）→ L2 补丁（≤100 行、单一行为、带测试、有到期日）→ L3 上游**。
90% 的问题应该停在 L1；停在 L0 不动是失职，直接跳 L2 是负债。

---

## 10. 业务侧：门禁与任务目录

```text
G0 受理 ─ G1 派发 ─ G2 执行 ─ G3 自检 ─ G4 verifier 独立复跑 ─ G5 reviewer 只读评审
                                                              └─ G6 合并（仅人类）─ G7 发布（仅人类）
```

- 任务目录七件套：`spec.md` `acceptance.md` `plan.md` `progress.md` `test-report.md` `review.md` `result.md`，模板在 [`tasks/templates/`](../tasks/templates/)。
- 硬上限：单任务 **≤400 行 diff、≤3 个模块**；冻结逻辑只读；只写 `ai/**`；`main` 必须 PR + CI + 人类批准。
- 返工不超过 2 次；连续 3 个任务一次通过率 <50% 必须停下来复盘，而不是加大并发。

平台与业务仓的唯一交互面是 **Git**：平台不知道业务代码长什么样，只知道"哪个 task、哪个分支、哪些证据文件"。

---

## 11. 一页速查

```powershell
# 健康
python scripts/smoke.py                      # 0 error 才算健康（1 warning 是已知项）

# 平台
docker exec -i agentteams-controller agt get workers
docker exec -i agentteams-controller agt get teams
docker exec -i agentteams-controller agt task get <task-id> --team chipdeep-squad

# 卡住排查（只读）
python scripts/closure_watch.py              # 任务级：sleeping / turn_failed / suspended / undelivered
python scripts/dispatch_probe.py             # bridge 级：pending 里哪些从未被领取

# 需求入口（GitHub Issues → backlog → Manager）
python scripts/intake.py --pull --apply      # 拉 agent:ready 的 issue，写 backlog 并派发
python scripts/intake.py --status --comment  # 用平台任务状态回填 backlog，并把任务号写回 issue

# 追踪
docker exec -i agentteams-controller agt tracing list --team chipdeep-squad --limit 10
docker exec agentteams-controller python3 /tmp/obs_config.py traces --limit 5

# 改动
python scripts/render.py --check && python scripts/smoke.py --offline
python scripts/git_push.py --branch ai/<change> --create --pr
```

| 地址 | 用途 |
|:--|:--|
| `http://127.0.0.1:13000` | Dashboard（运维、任务、配置入口） |
| `http://127.0.0.1:3030` | Langfuse（trace 查询） |
| `http://127.0.0.1:18080` | Matrix homeserver（Element 在 18088） |
| `controller:8090` | Controller API（仅容器网络，配 `/var/run/agentteams/cli-token`） |

---

## 12. 现状边界（诚实版）

- 配置面 **🟢 完整**：lock + render + 三道门禁 + ADR + runbook，且门禁能自证会失败。
- 需求面 **🟢 可用**：GitHub Issue（`agent-task` 表单）→ `intake.py` → `tasks/backlog/<app>/` → Manager，
  已用真实 issue 跑通（chip-deep#7 / TASK-0004 → 主任务 `task-da419114…`，R0→R1 通）。
- 控制面 **🟢 可用**：3 常驻 + 5 按需，Manager 已切 DSH 且 `ready=true`，trace 链路通。
- 执行面 **🟡 半通**：能派发、能执行、能产出证据；**Leader 收口与节点回写不稳**（§9 ④⑤）。这是当前唯一的主线缺陷。
- 业务面 **🟡 冻结**：chip-deep 处于冻结窗口，只有 `ai/task-0003-path-authority` 一条历史分支；tradingagents 尚未接入。

一句话：**架构与门禁是完整的，平台的"最后一百米"（收口）还在修。**
在 §9 ④⑤ 修完之前，不要把本平台当成"可以无人值守跑业务迭代"的系统。
