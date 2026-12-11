# AgentPlatform 交接文档

> 版本：2026-12-05  
> 旧工作区：`D:\MyWorkspace\Agent-Harness-Learning`  
> 新工作区：`D:\MyWorkspace\AgentPlatform`  
> 用途：把当前会话的目标、状态、决策、路径和下一步交接给新工作区的新 session。

---

## 0. 先读这一段

DSH 的 workspace 是绑定目录的持久记录，session 的 `cwd` 在创建时写入后不可变。  
因此**旧 session 不能直接搬到新工作区**；本文件就是上下文交接载体。

在新 session 中按以下顺序读：

1. `AGENTS.md`
2. `HANDOFF.md`（本文件）
3. `versions/platform.lock.yaml`

然后先验证环境（`python scripts/smoke.py`），再继续任务，不要重复已完成的工作。

---

## 1. 一句话状态

平台闭环**只跑通了一半**：派发与执行可用，Leader 收口不可用（S-001 实跑证据见 `evals/results/S-001-20261205-blocked.json`）；工作台仓已推到 GitHub 并通过 CI（PR #1–#12 均已合并进 `main`），剩下的是**修收口缺陷、接第二个应用**。

- **A+ 业务改动闭环已实测打通（2026-12-06）**：Worker 侧改代码并 commit → `scripts/repo_bridge.py` 抽 patch → 宿主仓 commit → chip-deep **PR #5** → 业务仓 CI 三条全绿。Worker 不需要 egress，也不需要业务仓凭据。

- 常驻 3 容器（controller/manager/dashboard）+ 5 Worker 容器按需启停；Manager 已切 DSH，`ready=true`（2026-12-05 复测）。
- `AgentPlatform` 已 `git init`，P1 脚手架（profiles/skills/lock/render/smoke/ADR/policies/prompts/runbooks/evals）已落地；远端 `origin` = `https://github.com/zhangguanglai/agent-platform`；`main` 受保护，**改动走 `ai/**` 分支 + PR**（`scripts/git_push.py --branch ai/xxx --create --pr`）。PR **#1**、**#2** 均已合并，`main` CI 全绿。
- 运行约束已从“文档里的提示词”变成**线上 Worker 的 identity**：`spec.runConstraints` 由 `render.py` 注入，2026-12-05 已 `agt apply` 并对 5 个 Worker `sleep`→`wake` 生效（派发前 `ensure-ready`、同 Worker 串行、恢复用 `sleep`→`wake` 不重发）。
- 门禁已可自证：`scripts/selftest.py` 故意改坏配置，验证 `render.py` / `build_skills.py` 真的会 FAIL（8/8 通过，含“密钥扫描不误报任务 ID”）。
- `scripts/smoke_task.py` 已能真派发 S-001 只读任务（经 Matrix admin 身份发消息给 Manager 房间，非 `agt message`）；**实跑结果：worker 真跑了，节点收口没发生**（§6.1 第 7–10 条）。
- `chip-deep` 的 `ai/task-0003-path-authority` **已 rebase 并已推到 `origin`**（外部完成，非本 session）；PR 是否存在未知（本机无 `gh`、无 GitHub 网页登录）。
- GitHub 访问已定方案：**GitHub App + token**，token 从环境变量 `github_pat` 取（`scripts/git_push.py` 负责注入，不落盘）；GitHub MCP 仍未配置。
- 追踪已打通：本机自建 **Langfuse v3**（`observability/tracing/`，7 个容器，直连 OTLP 不经 Collector），Controller 配置 `revision=76135460…` 已 apply 到 5 个 Worker，实测一次真实 turn 产生 trace（`coverage=turn,model,tool`），`agt tracing list` 与 Dashboard `#console/governance/tracing` 均能查到。

---

## 2. 四层架构（已定）

```text
配置面    AgentPlatform 工作台仓（本仓，待建）
   │ 渲染 / 版本锁 / apply
控制面    AgentTeams（上游，固定版本，不 fork）
   │ 任务 DAG / Matrix / Gateway
执行面    DSH Worker（上游运行时，固定镜像）
   │ clone / branch / commit / PR
业务面    chip-deep、tradingagents……（各自独立仓）
```

### 解耦规则

1. 业务仓不感知 AgentTeams/DSH，只依赖 Git + CI + `AGENTS.md`。
2. 平台不 vendor 业务代码；只通过 `app_id`、repo、base SHA、branch 交互。
3. 一应用一 Team、一 Matrix Space、一 MinIO 前缀、一 Gateway Consumer。
4. 应用差异只放在 `profiles/<app>/` 的 YAML、Skills、Prompt，不写进平台代码。
5. AgentTeams/DSH 不 fork；必须打补丁时放 `patches/`，构建镜像并锁 digest。
6. 升级只改 `platform.lock.yaml`，一次只升一个平面。

---

## 3. 仓库、分支与推送状态

### 3.1 `chip-deep`（业务仓）

路径：`D:\MyWorkspace\chip-deep`  
远端：`git@github.com:zhangguanglai/chip-deep.git`

| 分支/内容 | 状态 |
|---|---|
| `main` | 本地 `10ae783`，落后 `origin/main` 8 个提交；远端 `89861f0`（本地 main 未更新，勿直接 push） |
| `ai/task-0001-fix-f821` | 已通过 PR #1 合并；远端分支已删除 |
| `ai/task-0002-cli-contract` | 已通过 PR #2、#3 合并；远端分支已删除 |
| `ai/task-0003-path-authority` | **已 rebase 到 `origin/main` 并已推送**，HEAD `2892081`，与远端同步（`0 5`：落后 main 0，领先 5） |

当前分支：

```text
ai/task-0003-path-authority
2892081 docs(task-0003): remap evidence hashes after rebase
```

注意：

- rebase 与 push 是**外部会话完成**的（本 session 未执行）；rebase 后证据哈希已重录。
- 剩余动作：开 Draft PR（需 GitHub 访问权限）。本机无 `gh`、无 GitHub token，PR 状态未知。
- 本地 `main` 仍落后 8 个提交，需要 `git pull --ff-only` 更新（不影响 `ai/` 分支）。

### 3.2 `AgentPlatform`（工作台仓，已建，已推 GitHub，PR #1/#2 已合并）

路径：`D:\MyWorkspace\agent-platform`（**小写**；旧文档里的 `D:\MyWorkspace\AgentPlatform` 不存在）。

当前：**已 `git init -b main`，P1 脚手架已落地并通过静态门禁，首个 commit `0fe7713` 已在本地提交**；尚无远端、未 push。

远端（**待人类决定**，不要自行创建）：

```text
git@github.com:zhangguanglai/agent-platform.git
```

已验证可用的命令：

```powershell
python scripts/render.py --check        # PASS 0 error
python scripts/build_skills.py --check  # PASS 6 skills
python scripts/selftest.py              # PASS 7/7：门禁确实会拦住坏配置
python scripts/smoke.py --offline       # PASS 0 error
python scripts/smoke.py                 # 连平台：8/8 容器、5/5 Worker、Team Active、Dashboard 200
```

实际结构（已落地，与旧建议结构一致，另加 `patches/`、`releases/`）：

```text
agent-platform/
├─ AGENTS.md                      # 仓规（四层架构、硬约束、验证命令）
├─ HANDOFF.md                     # 本文件：唯一权威状态
├─ README.md                      # 快速开始
├─ versions/platform.lock.yaml    # 4 镜像锁 digest + verify 口径
├─ profiles/chip-deep/            # profile.yaml + workers/*.yaml + team.yaml + human.yaml
├─ skills/{src,dist}/             # 6 个 chipdeep-* 技能 + skills.lock.yaml + builtin.yaml
├─ prompts/{manager,leader,worker}.md
├─ policies/{permissions.yaml,branch-protection.md,approval-matrix.md}
├─ tasks/templates/               # spec/acceptance/plan/progress/test-report/review/result
├─ evals/{smoke,scenarios}/       # S-001 平台闭环、S-002 task-0003 复演
├─ evals/results/                 # 实跑证据（S-001-*.json）
├─ scripts/{render,build_skills,smoke,smoke_task,closure_watch,selftest,git_push,import_legacy_squad}.py
├─ runbooks/{install,apply-profile,rename-squad,upgrade,incident,rollback,github-access}.md
├─ observability/README.md
├─ patches/README.md              # 上游补丁流程（当前无补丁）
├─ docs/adr/{0001-four-plane-architecture,0002-upstream-defect-handling}.md
├─ docs/upstream-issues/          # 4 份待提交的上游 issue 草稿
└─ .github/workflows/validate.yml # 只读 CI：render + skills lock + selftest + offline smoke + 禁止入库扫描
```


### 3.3 `Agent-Harness-Learning`（旧学习仓）

路径：`D:\MyWorkspace\Agent-Harness-Learning`

- 有大量未提交内容：`plans/`、`docs/25-*`、`docs/26-*`、`docs/27-*`、`.tmp/`。
- 只适合作为学习笔记和方案草稿，**不要作为生产工作台**。
- 迁移时只复制 `plans/` 中需要的方案，不要复制 `.tmp/`、`.memsearch/`、数据库、日志。

---

## 4. 平台运行态（上次运行）

### 4.1 版本

| 组件 | 版本/镜像 | 备注 |
|---|---|---|
| AgentTeams core/controller | v1.2.9 | 嵌入镜像已拉取 |
| Dashboard | v1.4.4 | 经典模式，`AGENTTEAMS_UNIFIED_ENTRY=0` |
| Manager | `agentteams-harness-deepseek:v1.2.9` | 2026-12-05 由 QwenPaw 切到 DSH；`ready=true`；qwenpaw 旧 digest 记在锁里作回滚位 |
| DSH Worker | `agentteams-harness-deepseek:v1.2.9` | 5 个 Worker |
| DSH 包 | `@deepseek-ai/dsh@0.1.1-rc.2` | 集成镜像内固定 |
| 模型 | `deepseek-flash` | API 实际 ID；`deepseek-v4.1-flash` 不存在 |

### 4.2 小队

Team：`chipdeep-squad`

| Worker | 角色 | 技能 |
|---|---|---|
| `dev-lead` | Team Leader | team-coordination、project-management、task-management、chipdeep-repo-recon、chipdeep-guardrails |
| `repo-analyst` | 仓库/影响面分析 | chipdeep-repo-recon、chipdeep-test-map、chipdeep-guardrails |
| `python-dev` | 实现 | chipdeep-test-map、chipdeep-guardrails、chipdeep-python-refactor |
| `verifier` | 独立验证 | chipdeep-test-map、chipdeep-guardrails、chipdeep-independent-verification |
| `code-reviewer` | 只读评审 | chipdeep-guardrails、chipdeep-pr-review |

上次检查：5 个 Worker 全部 `Running`、`deepseek-flash`、`skillWarnings` 为空。

### 4.3 关键路径

```text
Dashboard:            http://127.0.0.1:13000/
Manager env:          C:\Users\13826\agentteams-manager.env
Controller:           agentteams-controller:8090
Manager workspace:    /root/manager-workspace
共享目录:              /root/agentteams-fs/shared
技能源（controller）:  /root/worker-skills
```

`C:\Users\13826\agentteams-manager.env` 含 admin 密码和模型 Key：

- 可以读，**不要提交、不要粘贴到聊天/文档**；
- 变量名包括 `AGENTTEAMS_ADMIN_USER`、`AGENTTEAMS_ADMIN_PASSWORD`、`AGENTTEAMS_LLM_API_KEY` 等。

### 4.4 当前状态（2026-12-05 复测：0 error / 0 warning）

Docker Desktop 已在运行，`python scripts/smoke.py` 全绿：

```text
[PASS] render --check: PASS: 0 error(s), 0 warning(s)
[PASS] skills lock + dist: PASS: 6 skills, dist + skills.lock.yaml in sync
[PASS] gate selftest: RESULT OK: 7 gate behaviour checks passed
[PASS] core containers: 3/3 running
[PASS] worker containers: 1 running, 4 sleeping (scale-to-zero)
[PASS] digest control.controller / control.dashboard / manager.manager / worker.worker
[PASS] workers present: 5/5
[PASS] workers healthy: 5 workers healthy, no skillWarnings (4 sleeping)
[PASS] team: chipdeep-squad phase=Active
[PASS] manager default: ready=True welcomeSent=True
[PASS] dashboard: http://127.0.0.1:13000/ -> 200
[PASS] builtin skills: 19 deployed (declared 13)
[PASS] controller version: v1.2.9 embedded
RESULT OK: 0 error(s), 0 warning(s)
```

> **Worker 空闲是正常态**：平台在无任务时把 5 个 worker 容器缩到 0（`phase=Sleeping`、
> `containerState=stopped`），只留 controller / manager / dashboard 常驻。smoke 只在
> `phase != Sleeping` 且容器缺失时才判 FAIL —— 早期版本把正常空闲误判成故障，已修。

容器名（已验证）：

```text
agentteams-controller / agentteams-manager / agentteams-dashboard
agentteams-worker-dev-lead / agentteams-worker-repo-analyst / agentteams-worker-python-dev
agentteams-worker-verifier / agentteams-worker-code-reviewer
```

若 Docker 未启动，恢复顺序：

```powershell
docker ps -a --filter name=agentteams
docker start agentteams-controller agentteams-manager agentteams-dashboard
docker start agentteams-worker-dev-lead agentteams-worker-repo-analyst agentteams-worker-python-dev agentteams-worker-verifier agentteams-worker-code-reviewer
python scripts/smoke.py
```

### 4.5 追踪后端（2026-12-05 打通）

平台自带 Tracing 页只负责展示与配置，存储是本机自建的 **Langfuse v3**（`observability/tracing/`）：

| 项 | 值 |
|:--|:--|
| 栈 | `agentteams-tracing` compose，7 容器：postgres / clickhouse / redis / minio / minio-init / langfuse-web / langfuse-worker |
| UI | `http://127.0.0.1:3030`（组织 `AgentPlatform`、项目 `chip-deep`） |
| Worker 上报 | `OTEL_EXPORTER_OTLP_ENDPOINT=http://agentteams-langfuse-web:3000/api/public/otel`，Basic 认证头由 Controller 注入 |
| 平台配置 | `revision=76135460-9f94-4dab-b7d0-049bd04d8649`，`mode=collector`（直连）、`captureContent=true`，已 apply 到 5 个 Worker |
| 查询 | `agt tracing list --team chipdeep-squad`；Dashboard `#console/governance/tracing`（需管理员登录） |

实测证据：给 `repo-analyst` 发一条「只回复 pong」，产生 trace `134d6195a27555d4c01d68ee71e6851f`
（`repo-analyst / turn`，latency 2.747s，`coverage=turn,model,tool`，含 room/team/event 关联字段），
`agt tracing list` 与 Controller `/api/v1/traces` 都能读到。

桩点/坑（已写进 `observability/README.md` §7）：`LANGFUSE_INIT_ORG_ID` 缺了会静默跳过初始化；
`api_keys.fast_hashed_secret_key` 与 `.env` secret 不一致时报 `Invalid credentials`；
`apply` 必须带 `revision` 否则 409；Worker 要 `sleep`→`wake` 重建才拿到 OTEL 变量。

---

---

## 5. 已完成的任务

### 5.1 TASK-0001：F821 / provider 修复

- 分支：`ai/task-0001-fix-f821`
- 合并：PR #1 → `main` `a802844`
- 内容：
  - `core.py` 增加 `STRUCT_DIRECTION`；
  - `intraday.py` 改用 `get_provider()`，删除 `_cg` 死代码；
  - 启用 Ruff F821；
  - 新增 `tests/test_struct_direction.py`、`tests/test_intraday_static.py`；
  - README 测试数更新。
- 结果：93 项测试通过/4 skip，reviewer APPROVE。

### 5.2 TASK-0002：CLI `--help` 契约测试

- 分支：`ai/task-0002-cli-contract`
- 合并：PR #2、#3 → `origin/main` `89861f0`
- 内容：
  - 新增 `tests/test_cli_contract.py`；
  - Windows UTF-8 解码修复；
  - Agent 小队配置、skills、任务模板、runbook、backlog。
- 平台主任务：`task-e6f7109b2be7f4bea09505f61bfbb2e1`，`completed / SUCCESS`。
- 平台 DAG：T1 python-dev → T2 verifier → T3 code-reviewer，全部完成。

### 5.3 TASK-0003：路径权威与兼容入口

- 分支：`ai/task-0003-path-authority`
- 平台主任务：`task-03a5c7f603ce54e81af9fb919e15355a`，`completed / SUCCESS`。
- 平台评审：T3 APPROVE，基于 `e913467`。
- 内容：
  - `chipdeep/paths.py` 增加 `TECH_DB`、`MEDICAL_DB`；
  - 新增 `tests/test_path_authority.py`；
  - 任务证据在 `.agent/tasks/TASK-0003-path-authority/`。
- 本地额外修复：
  - `7e63f3b fix(test): decode --help output as utf-8 on Windows`；
  - 本机 7/7、guards 21/21、static 13 OK、ruff 全绿。
- 未完成：
  - 未 push；
  - 未 rebase 到 `origin/main`；
  - `test_path_authority.py` 未接入 CI。

---

## 6. 已知问题与风险

### 6.1 平台层

1. **Manager 原生任务派发不稳定**
   - `agt task create` 在容器外**不可用**：报 `original conversation context unavailable; use the native task tool`，
     任务只能由 Manager 在自己的会话里用原生 task 工具创建；
   - `agt message` 同样不可用：报 `Matrix URL and current agent token are required`（controller 不是 agent）；
   - 现在可行路径是 Matrix client-server API 以 admin 身份发消息给 Manager 房间（`scripts/smoke_task.py`），
     Manager 收到后创建并派发任务；
   - 观察：任务记录 `status=planned` 持续一段时间，实际 Leader 已在处理（日志有 `inference.begin`），
     `planned` 不等于没跑。

2. ~~**Manager `ready=false`**~~ —— ✅ 已解决
   - 切到 `deepseek-harness` 后 `ready=true`、`welcomeSent=true`（2026-12-05）；
   - 锁里 `requireManagerReady` 已改为 `true`，再退回去 smoke 会红。

3. ~~**Manager 镜像未锁 digest**~~ —— ✅ 已解决
   - 现为 `agentteams-harness-deepseek:v1.2.9@sha256:1c33512204a6...`；
   - qwenpaw 时期的 `:latest@sha256:6fdba9cc...` 记在锁的 `spec.manager.previous` 作为回滚位。

4. **技能源不持久**
   - controller `/root/worker-skills` 是手工复制的；
   - controller 重建后丢失；
   - 新工作台要把 skill 源纳入 `skills/src/`，启动时同步。

5. **GitHub 推送：已解决权限，改走 PR**
   - ~~首推被拒~~ ✅ 2026-12-05 已解决：PAT 补了 **Workflows: Read and write**，
     `refusing to allow ... without workflow scope` 不再出现；
   - 但 `main` 有分支保护（`Changes must be made through a pull request`），**直接推 main 仍被拒**；
   - 现行路径：`python scripts/git_push.py --branch ai/<name> --create --pr` —— 推 `ai/**` 并自动开 PR，
     人类合并；`main` 保持受保护。`scripts/git_push.py` 因此新增 `--branch/--create/--pr/--title/--body`；
   - CI 首轮还踩了两个坑，都已修：
     - `skills.lock.yaml hash/files stale`：`core.autocrlf=true` 让工作区是 CRLF、仓库是 LF，而哈希按原始字节算
       → 改为哈希与打包前统一折叠 CRLF→LF，zip 用固定时间戳写入（`scripts/build_skills.py`），并加 `.gitattributes`（`* text=auto eol=lf`）；
     - secret scan 假阳性：任务 ID 形如 `task-64ec0d...`，其中的 `sk-` 命中了 `sk-[A-Za-z0-9]{20,}`
       → 正则加词边界，并在 `scripts/selftest.py` 增加“能抓真密钥、不误报任务 ID”的断言（假密钥用拼接构造，避免自测文件本身被扫中）；
   - 当前状态：PR **#1**（`ai/bootstrap-platform` → `main`）**CI 10/10 绿**，等人类合并。
   - 机制与权限表见 `runbooks/github-access.md`。

6. **Matrix 中文编码**
   - Manager/Worker 侧中文消息显示 Latin-1 mojibake；
   - ASCII 指令正常；
   - 平台侧问题，不是任务内容问题。

7. **派发给 Sleeping worker 不会自动唤醒它**（2026-12-05 实跑发现，未修）
   - 空闲 6 小时后 5 个 worker 容器 `Exited (0)`、`phase=Sleeping`；
   - Manager 建任务、Leader 建 DAG、节点 `assigned -> repo-analyst` 之后，**20 分钟没有任何东西启动容器**；
   - 手动 `agt worker wake --name repo-analyst` 立刻恢复（`phase=Running`、`Phase: Ready`）；
   - 临时对策：`scripts/smoke_task.py --prewake` 在派发前先唤醒全队；根治要改上游（controller 在分配节点时唤醒目标 worker）。

8. **唤醒后首次推理踩 skill 目录竞态**（未修）
   - 同一秒出现两条 `inference.begin`，随后
     `inference.failed :: DeepSeek Harness task failed: Error: refusing to replace unmarked skill directory:
     /root/agentteams-fs/agents/<name>/runtime/dsh-skills`；
   - 根因在镜像内 `.../adapters/deepseek-harness/prepare-skills.js`：两个并发 run，A 先 `rm -rf` 目录，
     B 的 `stat('.teamharness-dsh-skill-root')` 落空即抛错（marker 在删除与重建之间不可见）；
   - 不是权限、不是内容问题，两个 worker 的 marker 完全相同；
   - 规避：避免同一秒对同一 worker 发起两次推理（例如先 wake 再派发，而不是 wake 后立刻重发消息）。

9. **Leader 会话恢复后无法推进 DAG**（未修，当前最大阻塞）
   - `dev-lead` 在 08:32 连续三次 `turn.failed :: Message is not admitted for normal inference or tools`
     （`layer: agent_turn`，`error_code: UNKNOWN`，`event_id: recovery:...`）；
   - 同段日志里有 `tool.end Error: unknown tool "bash"`（`bash` 在其它时段可用，说明是恢复时的会话/工具集不一致）；
   - 重启 Leader（`agt worker sleep` → `wake`）后不再报错，但主任务节点仍停在
     `inspect=assigned / verify=planned`，直到超时也没有推进；
   - 结论：**worker 执行链路可用，Leader 的收口链路不可用**。

10. **执行节点停在 `assigned`，闭环无法收口**（未修）
    - `exec-957c...` 由 `repo-analyst` 执行：日志显示 30+ 次 `bash` 真实调用、`inference.end` 正常结束，
      但任务状态始终 `assigned`，DAG 的下游 `verify` 永远 `planned`；
    - 同队此前也有接口写 `submitted` 的节点（`exec-a8ad2fc9...`）停在 `submitted` 不再前进；
    - 观测：节点状态与 worker 实际执行**不同步**（`agt task get` 显示 `assigned` 时日志里已在跑），
      收口依赖 MCP `mcp__teamharness__task` 的回写，而回写没有生效或回写到别的 exec id。
    - `chip-deep` 侧证据：跑完后 `git status --short` 为空、HEAD 未变（`2892081`），只读约束**确实被遵守**。

11. **Matrix 登录有速率限制**
    - 反复以 admin 登录会被 homeserver 打 **429 Too Many Requests**，持续数分钟；
    - 诊断时优先用 worker/manager 容器里已有的 `AGENTTEAMS_*_MATRIX_TOKEN` 读房间，不要反复登录。

12. **运行约束注入 identity 后的重跑：换了失败点，仍未闭环**（2026-12-05 18:22–18:50 实测）
    - 重跑方式：`python scripts/smoke_task.py --apply --prewake --timeout 1500 --poll 20`；
    - 主任务 `task-d59012198ad5fce9ffa8f6f26ce2a5f7` 创建成功，但 **Leader 没有建出任何节点**：
      25 分钟里 `status=planned`、`nodes=[]`，脚本判 `verdict=timeout`
      （证据 `evals/results/S-001-20261205T104754Z.json`）；
    - 与此同时，唤醒 Worker 让**上一轮**卡死的 `task-64ec0d88...` 复活：`repo-analyst` 在 18:21 真的跑完并
      `submitted`（产物 `raw-output.txt` 42 KB / `report.md`），说明「唤醒 → worker 能干活」这条链是通的；
    - `dev-lead` 在 18:23:27 跑完 7 次 `bash` 后 `turn.failed`
      `dsh: UNKNOWN: Message is not admitted for normal inference or tools`（`event_id: recovery:...`，
      与第 9 条同一类），此后不再处理任何消息；
    - 手动 `sleep` → `wake` 恢复 Leader 后，它确实接回了消息并继续调工具（18:48:50–18:49:19），
      但以 `inference.interrupted :: {"message": "work requires delivery or verification, or is terminal"}`
      结束 —— 平台认为这个工作项不接受该动作；
    - 关键结论：**`sleep`/`wake` 只能救“会话坏了”，救不了“主任务停在 planned”**；
      平台不会把已创建的 planned 主任务重新投递给重启后的 Leader，于是任务变成死单；
    - 对 S-001 的含义：这不再是“派发顺序没写对”，而是 DSH 会话状态机 + 平台任务状态机之间的空洞；
      `spec.runConstraints` 里“先 wake 再派发”的约束**不足以**让闭环成立，需要平台侧的 redelivery 或对账器；
    - 已知代价：这轮留下了 6 个 `planned`、1 个 `blocked` 任务；已在 19:00 用
      `agt task cancel <id> --team chipdeep-squad --reason ...` 清掉 4 个主任务（含本轮超时单），
      任务表只剩 1 个 `blocked` 节点（`exec-a8ad2fc9`，父任务已取消）与 1 个非本流程的周报任务。

13. **清理死单后的第三次重跑：Manager 建出的主任务没有 room，handoff 永久停在 queued**（2026-12-05 19:00）
    - 前置：4 个死单已 cancel，5 个 Worker 全部 `sleep`→`wake` 重建会话；`dev-lead` 于 11:00:04Z 启动、
      11:00:06Z `runtime.ready`（`evidence: matrix_sync_and_task_scan`）；
    - 19:00:48 主任务 `task-e7b23233f96e99d55b4b3ff5c795bc5d` 建成，但 `roomId=null`、
      `notifications.handoff={status: queued, recipient: dev-lead}`；
    - 对照：更早的 `task-64ec0d88...` 有 `roomId=!Vv2nJlDwJzwQXcTIWF:matrix-local.agentteams.io:18080`
      且 Leader 真在跑；`task-d59012...` 与本次一样 `roomId=null`；
    - `dev-lead` 在 `runtime.ready` 之后**零事件**（没有一次模型调用），说明消息从未投递；
    - Manager 侧 : `message.received` 11:00:18Z → `mcp__teamharness__task` `tool.end status=completed`
      11:00:38Z → 回执 11:00:42Z，即 Manager 认为自己建任务成功了；
    - 当时的结论：**handoff 依赖 room，而 room 没建出来时没有任何重试或告警**，任务静默变死单。
      这是比第 12 条更早的断点：Leader 根本没被唤醒，不涉及推理与会话恢复；
    - 证据 `evals/results/S-001-20261205T110700Z.json`（`verdict: handoff_not_delivered`）；
    - ⚠ **本条结论已被第 14 条修正**：`roomId=null` 不是原因，而是结果 —— 所有主任务创建时
      `roomId` 都是 `null`，room 是 Leader 真正接手后才写回的。消息其实已经投递到 Leader 房间，
      没被处理；最终结论以第 14 条为准。

14. **逐层剥开：handoff 消息确实到了 Leader 房间，是 Leader 的 runtime 不消费它**（2026-12-05 19:30）
    - 查证手段：`dev-lead` 容器里有 `AGENTTEAMS_WORKER_MATRIX_TOKEN` 与 `AGENTTEAMS_WORKER_ROOM_ID`，
      用 `/_matrix/client/v3/rooms/<room>/messages?dir=b` 直接读房间历史（脚本 `.tmp/room_dump.py`，
      只在内存用 token，不入库）；
    - Leader 房间 `!9gA0L4XM8qxXqDCOpS:...` 里，Manager 在 08:34、10:22、10:31、11:00:38、11:25:28
      各发过一条 `@dev-lead … 请接收这项需求，创建主任务并安排执行。` —— **消息到了**；
    - 但 `dev-lead` 在 11:00:06 之后、11:26:27 之前**零事件**：没有 `message.received`，没有推理；
    - 11:24:13 手动 `sleep`→`wake` 重启后（boot `98ae82e5`），11:25:28 的新任务仍未触发；
      11:26:27 它确实跑了一轮推理，但房间是 `!nj58Ls4rR7YIZ7fPEf`、内容是「整理关注信息、提交本期提醒」，
      即**平台自己的 assistant/roomflow 定时摘要**，与本任务无关；那轮 11:27:00 干净结束，
      两个主任务仍是 `planned`、0 节点；
    - 复现：19:25:32 新建 `task-5d69692cc68ff3edd9445e25fdd7057a`，180 秒内状态一直是 `planned`；
    - `mcp__teamharness__task` 的创建参数与更早成功的 `task-64ec0d88...` **完全一致**
      （都是 `action=create` + `leader=dev-lead`，返回的 receipt 文案也一模一样），所以不是参数差异；
    - controller 容器**没有应用日志**：`docker logs agentteams-controller` 只有 supervisord 启动行，
      `/var/log/agentteams-controller` 与 `/var/log/supervisor` 都是空的 —— 负责投递的这一层完全不可观测；
    - 现状结论：`handoff=queued` 是一个**只能由 Leader runtime 消费、但不会主动拉取**的通知。
      Leader 只在「自己已经醒着处理某个房间/刚恢复」时才顺带处理；空闲但 Ready 的 Leader 永远等不到。
      这解释了为什么 `wake` 有时“看起来能救”（重启叠加了 recovery）有时完全无效。
    - L0 抓手：`scripts/closure_watch.py` 新增 `undelivered` 分类（`roomId` 为空 + handoff `queued`
      + 超过 `--min-age`），并把 Manager 在该任务首次出现前后 5 分钟的日志一并打印；
      首次运行只建立基线（`agt task get` 不返回时间戳），第二次运行才判定。
      实测输出：`undelivered | main=planned, roomId=null, handoff=queued for 21m (recipient dev-lead)`
      + `11:00:18Z message.received / 11:00:38Z tool.begin mcp__teamharness__task / 11:00:42Z message.sent`。
    - 仍未定位：为什么 Leader 的 Matrix 同步循环不把这条消息交给推理。要么是 sync 过滤（非 @mention/非
      task 事件被丢弃），要么是 runtime 的 room 白名单只含它“当前在工作”的房间。
      要回答这个，需要 DSH adapter 的 Matrix 同步日志 —— 目前 worker 日志只记事件、不记被丢弃的消息。

15. **读代码确认：消息被“收进来”了，是从未派发；而每个跳过分支都不打日志**（2026-12-05 20:20–20:40）
    - 读了 `matrix_bridge.py`（79 KB）、`worker_matrix_state.py`、`worker_matrix_raw.py`、`matrix_channel.py`、
      `task_coordination.py`，全部只读，副本在 `.tmp/bridge/` 与 `.tmp/lib/`（不入库）；
    - 真正的 Matrix 轮询在 **Python bridge**（容器内 `pid 9 = matrix_bridge.py`），不是 DSH adapter；
      `runner.js` 只是每次任务起一个 headless run；
    - 输入进队列：`RawWorkerSync.poll()` → `matrix.sync(...)` → `POST runtime/matrix {action:"ingest"}`，
      controller 的 `state.pending` 里多一行；
    - 派发：`pending_sources(snapshot)` 过滤 → `start_room(room, run_message)` →
      `recover_message()` 第一句就是 `matrix.message_claim(key)`（会写 `native_commit`）；
    - 实测（新增只读工具 `python scripts/dispatch_probe.py --worker dev-lead`）：
      `pending inputs: 16  claimed: 8`；8 条未领取的全是 `@manager` 发进 Leader 个人房间的 `intent=message`、
      `gaps=False`、`room_type=personal`；用 bridge 自己的 `managed_matrix_event()` 求值得到
      **`dispatch_verdict=['message', null]`（可派发）**，但 `native_commit` 一直是 `null`；
    - `native_commit: null` 是决定性证据：claim 是 `recover_message()` 的第一句，所以它**从未被执行**；
      卡点在 `pending_sources()` 的过滤，或 `room not in running` 之前；
    - 而 `pending_sources()` 的 6 个 `continue` **全部是裸 continue、没有任何 `trace_event`**，
      `recover_message()` 对 `mode == "deliver"` 也是静默 `return` —— “健康但空闲”与“静默丢弃工作”
      在日志上完全同形，这本身就是缺陷；
    - 旁证：bridge 线程数恒为 2（主线程 + health），没有房间线程 ⇒ 不是卡住，是没走到；
      `/healthz` 由独立线程提供、ok 不代表主循环在派发；`sleep`/`wake` 后积压依旧 `native_commit: null`；
      新消息仍在 ingest（pending 14→15→16），说明 sync 活着、**只是不派发**；
    - 对比：`repo-analyst` 的 4 条输入全部 `claimed`（任务路径正常），不是全平台故障，
      问题集中在“个人房间里的普通消息”这条路径（或该 worker 的 `joined`/`gaps` 快照）；
    - 落盘：`docs/upstream-issues/agentteams-03-ingested-inputs-never-dispatched.md`；
      `scripts/dispatch_probe.py`（容器内只读运行，绝不调用 claim/ingest，不扰动正在跑的任务）；
    - 下一步二选一（待拍板）：①按 ADR-0002 的 L2 门槛，在那 6 个 `continue` 各加一行
      `trace_event("matrix.input.skipped", room_id=…, event_id=…, reason=…)`，重建镜像锁 digest，
      一次性看清是哪个分支；②按现状提上游 issue，把“可观测性缺失”本身作为需求提给 AgentTeams。
      **不建议**在没有 trace 的情况下盲改派发逻辑。

16. **任务建了但 Worker 提交 BLOCKED：先查环境三连**（2026-12-06 00:00–00:30）
    - TASK-0004 实测：主任务 `task-2d17cca95ea570770cf6fbf93fc10d18`，Leader 仍收不到 handoff
      （与第 14/15 条同因）；以 Leader 身份 `agt task plan` 补交 DAG 后，任务房间
      `!6ZXJVe5EOZDTpot2v6:matrix-local.agentteams.io:18080` 立刻建出，`repo-analyst` 真实执行 23 次
      工具调用（`inference.begin` 22:41:07 → `inference.end` 22:43:37）并提交 **BLOCKED**；
    - 报告内容（节选）：运行时内不存在 chip-deep 仓库（`D:/MyWorkspace/chip-deep` 与
      `/mnt/d`、`/d`、`/workspace`、`/root` 全 MISSING；全盘无 `test_path_authority.py`、无任何 `.git`）；
      `python 3.11.2`、`git 2.39.5` 可用；**pytest 缺失**（`python -m pytest --version` → `No module named pytest`）；
      `socket.create_connection(('github.com',443))` 超时；未写任何文件；
    - 结论：这三条是**执行环境**问题（挂载 / egress / 工具链），与派发链路无关。
      **任务房间里的派发是通的**，坏的只是“个人房间里的普通消息”那条路径（第 15 条）；
    - 收口坑：`agt task accept` 不能用于 BLOCKED 候选（`409 non-success candidate cannot be accepted as
      completed`）；正确做法是以 Leader 身份 `agt task reject <exec> --submission <id> --note "环境阻塞确认…"`，
      再由 admin `agt task cancel <main> --reason "…"`。TASK-0004 现已 `cancelled`，`inspect` 保持 `blocked`，
      `implement`/`verify` 置 `cancelled`；证据在 `evals/results/TASK-0004-inspect-blocked.json`；
    - 文档：`runbooks/incident.md` 新增 §6「任务 BLOCKED 先查环境三连」与 §7「Leader 卡住时以 Leader 身份
      提交 DAG 的应急路径」（含无 BOM、须在 Leader 容器内执行、schema 要求），§2 症状表加一行；
    - 待人类决策：业务仓如何进入容器 —— bind-mount 只读副本（快、无 egress 要求、但任务只能产出 patch
      交回宿主应用）vs 容器内 clone + 出网（更接近 CI/PR，但需先解决 egress 与凭据）。

17. **方案 A 落地：仓库副本 + pytest 送进 Worker，TASK-0005 真实验收通过**（2026-12-06 09:05–09:15）
    - 新增 `scripts/repo_sync.py`：宿主仓打包（排除 `data/`、缓存、`*.db`，chip-deep 1.6GB → 2.5MB）
      → `docker cp` 进每个 worker → 解包后 `git config core.autocrlf false` + `git reset --hard HEAD`
      清掉 CRLF 幻影改动 → 可选 `--pytest` 从 `.tmp/wheels` 装到 `/opt/pylibs`；5 个 worker 约 12 秒。
    - 五个 Worker 实测：`/workspace/chip-deep` HEAD `2892081`、`git status --porcelain` 为 **0**、
      `PYTHONPATH=/opt/pylibs python -m pytest tests/test_path_authority.py -q` →
      `7 passed, 4 skipped, 13 subtests passed`。
    - 平台侧闭环：Manager 建主任务 `task-7db07073f6dbdf9850cec342c8d52103`（TASK-0005），
      Leader 的 handoff 仍卡 `queued`（第 14/15 条未修），于是以 Leader 身份 `agt task plan` 补交单节点
      DAG（`verify-env` → verifier，plan `7f8c9e39…`）；节点真实执行约 2 分钟并提交：
      HEAD `2892081`、pytest 7 passed / 4 skipped、两条命令退出码 **0**。
    - 结论：**「任务房间 → Worker → 真实测试」在 A 方案下完全可用**；仍缺的是 Leader 自动收单（⑤）
      与 Worker 回写（④）这两段平台行为，以及重建后的再次同步。
    - 证据：`evals/results/TASK-0005-20261206T011137Z.json`；文档：`runbooks/incident.md` §6
      增「方案 A（已落地）」小节，`README.md` 脚本清单加 `repo_sync.py`。

18. **A+ 闭环打通并实测：Worker 改代码 → 宿主抽 patch → chip-deep PR → 业务仓 CI 全绿**（2026-12-06 09:30–09:34）
    - 新增 `scripts/repo_bridge.py`（约 300 行）：从 worker 的 `/workspace/<repo>` 抽
      `git add -A -N` + `git diff <origin/main|HEAD> --binary` → 守卫（`MAX_FILES=3`、`MAX_LINES=400`、
      禁止 `data/`、`.env`、`*.db`、`secrets/`，内容匹配 `sk-`/`ghp_`/`AKIA`/私钥即拒）→ 宿主
      `git worktree add --detach <base>` + `git apply --binary` → commit `ai/<task>-<slug>` →
      `--pr` 时用 `http.https://github.com/.extraheader` 推送并经 GitHub API 开 PR。
      默认 dry-run；证据写 `evals/results/bridge-<task>-<ts>.json`。
    - 实测：`python-dev` 在 `ai/task-0006-bridge-demo`（**从 `origin/main` 切出**）新增
      `tests/test_bridge_smoke.py`（+14 行，`1 passed`）并 commit；桥接得到 591 bytes patch、
      宿主 commit `b7ed256` 推 `ai/task-0006-task-0006` → **chip-deep PR #5**
      （https://github.com/zhangguanglai/chip-deep/pull/5 ），CI 三条（语法+全量测试、静态检查、
      任务构建校验）全部 **success**。
    - 结论：**A+ 方案成立** —— Worker 只产出 diff，凭据与 push 留在宿主，业务仓自己的 CI/CD 接手；
      这正是「业务仓只通过 Git + CI + PR 与平台交互」的落地形态。
    - 已知风险（本次遇到）：TASK-0006 首次派发给 `python-dev` 时，`inference.begin` 后 12 分钟零工具
      事件、CPU 1%、容器 Running（单次推理挂起，非 ⑤）；已 `agt task cancel`，改用脚本重跑。处置写入
      `runbooks/incident.md` §8 末尾。
    - 文档：`runbooks/incident.md` 新增 §8「Worker 产出的改动怎么交回业务仓」；
      `README.md` 脚本清单加 `repo_bridge.py`。

19. **`closure_watch.py` 新增 `suspended` 分类：识别「推理挂起」**（2026-12-06 09:45–10:05）
    - 现象：TASK-0006 首次派给 `python-dev` 后，`inference.begin`（01:19:44Z）之后**零工具事件**，
      进程活着、CPU 1%、容器 Running，任何现有分类都发现不了（`turn_failed` 没有错误、
      `no_progress` 只看节点年龄、`undelivered` 只看 room/handoff）。
    - 判定：取该 worker 最近窗口内**最后一次** `inference.begin`，若其后既无 `tool.begin` 也无
      `inference.end`，且已静默 ≥ `--suspend-window`（默认 10 分钟）→ `suspended`，并报出
      `quiet since … (Nm after inference.begin, no tool call)`。
    - 同时收紧 `no_progress`：现在要求「最近一次活动事件距今也 ≥ `--min-age`」，避免把正常的长推理误报。
    - 真实日志验证：`python-dev` 6 小时日志里 `begin 2026-12-06T01:19:44 follow_events=0`，
      新检测器对它是 `suspended_now=True`（静默 24.3 分钟）；另三名 worker 均判为正常。
    - 纯函数级回归脚本 `.tmp/test_suspended.py`（不入库）覆盖 10 个用例（静默/有工具/窗口内/
      二次 begin/已结束/无 begin/终态节点）全部 PASS；`closure_watch.py` 实跑仍正常输出
      （当前只有 `task-09b292aeb4df6` 的 `undelivered`）。
    - 文档：`runbooks/incident.md` 症状表新增一行（`inference.begin` 后无工具事件 → `suspended`，
      处置是 cancel + 重派，不要只重启）；`README.md` 的 `closure_watch.py` 行补 `--suspend-window`。

**20. 需求入口与 backlog（GitHub Issues → 平台任务，2026-12-06）**
    - 现状：平台原生只有 Matrix 房间消息入口，没有 backlog；敏捷研发需要「需求从哪来、成了哪个任务、什么状态」的可审计记录。
    - 落地：`scripts/intake.py` —— 人为打 `agent:ready` 的 issue 写进 `tasks/backlog/<app>/`（`backlog.json`/`backlog.md` + 每 issue 一份 `spec.md`），再以 admin 身份发进 Manager 房间；`--status` 用 `agt get tasks` 回填状态、`--comment` 把任务号回写 issue。`agent:hold` 优先阻断，`agent:done` 归档。
    - 实测（`chip-deep#6` 演示 issue）：受理 → Manager 建出主任务 `task-a33790e5f2d90917c6b73fa9def78933`（planned，handoff 仍 queued）→ 回填 `dispatched` → 取消后回填 `dropped`；任务号已回写 issue，演示 issue 已关闭。
    - 边界：`github_pat` 只在宿主进程内存使用，不进容器、不落盘；`--limit` 默认 3；issue 编辑只刷新 spec，不重复派发。
    - 文档：`runbooks/intake.md`；CI 增加 `python scripts/intake.py --check`。

**21. TASK-0004 端到端（需求 → 任务 → 补丁 → PR），2026-12-06**
    - 链路：GitHub issue `chip-deep#7`（`agent:ready`）→ `intake.py` → `tasks/backlog/chip-deep/zhangguanglai-chip-deep-7.md`
      → Manager 建 `task-4cbf8667653de4239c55a22b20ba8e3d` → Leader 派 `repo-analyst`（implement）/`verifier`（verify）
      → 主任务 546s `completed`。
    - **新发现（重要）**：Worker 执行会话里 `/workspace/chip-deep` 是**只读**的（`touch` → Permission denied；
      会话结束后同一路径可写），repo-analyst 因此无法直接提交，改为产出任务产物：
      `task-0004-intraday-degrade.patch`、`changed/**`、`result.md`、`test-report.md`（`agt task files list/get` 可取回）。
      这是 DSH harness 的执行期工作区保护，不是卷权限问题。
    - 收口：`agt task files get --artifact <id>` 取回 patch → 宿主 chip-deep 从 `origin/main` 建干净 worktree →
      `git apply` → `python -m pytest tests -q` = **104 passed / 4 skipped** → 提交 `3de1449` →
      **chip-deep PR #19**（+380/-13，2 文件）→ 三条 CI 全 success、mergeable。
    - 工具缺口两处已修：`intake.py --link 7=task-…`（补登记已有任务，避免 `--pull --apply` 重复派发；
      起因是 `--new-issue` 建的 issue 没进 backlog）；`repo_sync.py` 在 worker 写 `/workspace/.repo-sync/<name>.head`，
      `repo_bridge.py` 用它当 diff 基线（原来 `git diff origin/main` 把工作区检出的 `ai/task-0003-*` 分支旧提交
      也算进补丁，导致 9 文件 / 585 行超出阈值）。
    - backlog：issue#7 `done` 并已关联任务、issue 已回写评论；issue#6 演示条目 `dropped`。
    - 注意：平台任务 `completed` ≠ 代码已合并；PR #19 仍待人工合并。

22. **⑤ 的修复（L2 补丁，已灰度到 dev-lead，尚未闭环）**
    - 产物：`patches/` 三片补丁 + 自建镜像 `agentteams-harness-deepseek:v1.2.9-p5`
      （digest `sha256:f24cc13083c0cde1789936fb4f619195c1ac6e0c7f05ffa9abd0b14e99c4bb23`），
      已用 `agt update worker --name dev-lead --image …:v1.2.9-p5` 灰度到单个 Worker。
    - 0001：`recover_message` 的 `verify` 分支从「静默 return」改为记 `matrix.verify_abandoned`
      后放弃该 execution；0002：claim 报 `worker runtime state changed` 的陈旧 execution
      在本 boot 内跳过；0003：checkpoint 不承认的消息（`not admitted` / `work requires delivery
      or verification`）就地 `message_cancel` 并记 `matrix.poisoned_message_abandoned`。
    - 灰度后实测：`matrix.verify_abandoned` 与 `matrix.poisoned_message_abandoned` 均按预期触发，
      房间不再被同一条事件永久占住（修复前每 5 秒重派、日志零痕迹）。
    - **未闭环**：controller 仍把已终态的 execution 留在 `pending`（回复
      `{"message":"message execution is terminal"}` 与 `worker runtime state changed`），
      补丁只能逐条放弃、不能推动队列整体前进；「个人房间发一条消息 → Leader 回 pong」仍未做到。
      真正闭环需要 controller 在 reclaim 时释放陈旧 pending（上游改动，超出 L2 边界），
      或提供管理员级的 matrix 状态重置入口。
    - 回滚：`agt update worker --name dev-lead --image …/agentteams-harness-deepseek:v1.2.9`。
    - 到期日：2027-03-06（见 `versions/platform.lock.yaml` 的 `spec.patches`）。

23. **⑤ 已闭环（2026-12-06）：p6 补丁（0004 最新优先），全部 5 个 Worker 已灰度**
    - 状态模型（读文件确认）：输入落在 `runtime/matrix/state.json` 的 `pending`，每条事件在
      `runtime/matrix/events/<key>.json` 里带 `execution.state`（`active` / `needs_verification` /
      `cancelled` / `completed`）。控制器只有读接口，**没有 reclaim/delete**。
    - 关键发现：`cancelled` 的 execution 会**留在 pending**，`message_claim` 对终态直接报
      `message execution is terminal` → 主循环每轮都先撞上同一批陈旧条目；清队列只是临时窗口，
      `wake` 后旧条目会随 room 状态同步回填（实测清 0 后很快回到 10 条）。
    - 处置分两层：`scripts/release_stale_pending.py`（`sleep` → 备份 → `pending=[]` → `wake`，约 40 秒，
      现在只作为降噪选项）＋ **p6 补丁 0004**：claim 报 `terminal` 也记入 `STALE_EXECUTIONS` 跳过，
      并按 `origin_server_ts` 从新到旧派发同一房间的输入。
    - 实测（p6，pending=11 未清理）：manager → dev-lead 个人房间一条消息，40 秒内
      `runtime.ready → inference.begin → tool → inference.end`，房间回复 `pong`；随后 5 个 Worker
      全部 `agt update worker --image …:v1.2.9-p6` + `wake`，均 `Running`、无 `skillWarnings`。
    - 灰度前的对照：同一路径 `handoff=queued`、`roomId=null`、Leader 零事件；清队列窗口内曾跑出完整
      S-001（Manager 建任务 → Leader 自己建 DAG → 两节点 completed → 主任务 `completed`，证据
      `evals/results/S-001-20261206T073213Z.json`）。
    - 代价：最新优先可能让更旧的条目在消息密集时长期让位（饿死）；对“发一条等回复”的运维场景可接受，
      顺序敏感的事务要在消息里带序号、避免并发灌入。
    - 操作手册：`runbooks/incident.md` §9 / §9.1；镜像与补丁清单：`patches/README.md`。

24. **S-001 在 p6 上仍差最后一步：节点提交了 BLOCKED，因为任务沙箱里看不到仓库（2026-12-06 16:00 起，17:05 修正结论）**
    - 环境：5 个 Worker 全部 p6，pending 未清理（dev-lead 11 条）。
    - 前半段已恢复：Manager 建 `task-2f96c8fb1e25fe721de10a0bb770eed7` → Leader 自己建 DAG
      （`collect` → repo-analyst、`verify` → verifier）→ 任务房间 → collect `in_progress`；
      派发侧已验证（探测消息 40 秒内回复 `pong`）。
    - **修正**：本节初稿写成“节点执行完不提交”。读完 collect 的会话记录后确认：**它提交了**，
      而且是诚实的 `status=BLOCKED`（`mcp__teamharness__task {action: submit, taskId: exec-e77072bd…}`，
      产出 `head-evidence.md` 9712B）。节点仍 `in_progress` 是因为 BLOCKED 候选在等 Leader 复核。
    - 真正的阻塞：**任务沙箱看不到仓库**。DSH 的 bash 工具以
      `shared/tasks/<exec>/workspace` 为根，而 `repo_sync.py` 把仓库放在容器根下的
      `/workspace/chip-deep`；实测 `ls -ld /workspace/chip-deep` 与 `/workspace` 都是
      `No such file or directory`（exit 2），`git -C /workspace/chip-deep rev-parse` exit 128。
      节点工作区里当前只有它自己写的 `head-evidence.md`。
    - 因此 A+ 方案要补最后一块：把仓库放进**每次执行的工作区**（`shared/tasks/<exec>/workspace/chip-deep`），
      而不是容器根 `/workspace`；同理 pytest 也要放进工作区（`./.pylibs` + `PYTHONPATH`）。
      在这之前，任何“需要读业务仓”的节点都会诚实地报 BLOCKED。
    - 证据：`evals/results/S-001-20261206T080325Z.json`（`verdict: timeout`，节点 in_progress）。

25. **产物页显示为空（2026-12-06 16:10，已修）：Dashboard 缺 `AGENTTEAMS_FS_BUCKET`**
    - 症状：`#workbench/tasks/artifacts` 右侧红字 `文件存储未配置`，`/api/agentteams/collaboration-files/` 503；
      实际任务 `task-09b292aeb4df6174f23e09aac4648b0a` 的 `artifacts/<sha256>`（3482B）在 MinIO 里确实存在。
    - 根因：dashboard 的 bucket 只在 Next 进程启动时读（`/app/src/lib/minio-client.ts` 的
      `AGENTTEAMS_FS_BUCKET || AGENTTEAMS_MINIO_BUCKET`），安装脚本创建的容器只给了 endpoint/key/secret，
      **没给 bucket**；controller 的 embedded MinIO（`127.0.0.1:9000`，bucket `agentteams-storage`）一直正常。
    - 处置：补 env 后**重建**容器（重启不生效）：保留 image/network/`127.0.0.1:13000:3000`/卷/restart 策略，
      `--env-file` 注入 `AGENTTEAMS_FS_BUCKET=agentteams-storage`；验证 `prefix=artifacts/` 返回 200 与文件对象。
    - 防回归：`scripts/smoke.py` 新增 `dashboard storage` 检查（缺 bucket 或与 controller 不一致直接 FAIL）；
      操作手册 `runbooks/incident.md` §10。重装 Dashboard 时若沿用旧脚本会复现，根治要上游改 installer。

26. **S-001 端到端跑通（2026-12-06 19:26）：沙箱播种解掉了第 24 条的最后一公里**
    - 新增 `repo_sync.py --exec <exec-id>`：把仓库解包到**该次执行的工作区**
      `shared/tasks/<exec>/workspace/<name>`，pytest 装到同目录 `./.pylibs`（`PYTHONPATH=./.pylibs`），
      并写 `<workspace>/.repo-sync/<name>.head` 作为 `repo_bridge` 的基线。
    - 新增 `scripts/watch_task_sandbox.py`：轮询 `shared/tasks/*`，新执行目录一出现就播种（`--pytest`）；
      `smoke_task.py` 的请求文案改为指向 `./chip-deep`（沙箱内 `/workspace` 不存在）。
    - 实测：`smoke_task.py --apply`（watchdog 在后台）→ `task-6da237145ad33e130168df67bcaa286e` →
      19:24:11 planned、19:24:27 节点 `in_progress`、19:26:15 collect `completed`、19:26:47 主任务
      **`completed`**；证据 `evals/results/S-001-20261206T112647Z.json`（`has_40hex_sha=true`），
      节点 2 分钟内跑完（对比第 24 条：BLOCKED）。
    - 结论：**派发 → 执行 → 提交 → 主任务收口**这条链在 p6 + 沙箱播种下成立；R0–R5 可用。
    - 已知边界：播种只覆盖仓库与 pytest；`data/` 被排除，涉及行情数据的任务仍需另行挂载。

27. **S-001 变成一条命令（2026-12-06 19:53）：播种内建进 `smoke_task.py`（#22 关闭）**
    - `smoke_task.py --apply` 现在自己起 `watch_task_sandbox.py`（`--no-seed` 可关，`--seed-repo` 可换仓，
      `--no-seed-pytest` 只播仓库），任务结束时停掉看护并把它播种过的 exec id 写进证据的 `seeding` 字段。
    - 修掉一个竞态：执行目录先出现、`workspace/` 后创建，原来 `test -d` 失败即放弃；现在 `mkdir -p`
      自己建、失败不标记已播种并在下一轮重试；同时修 `repo_sync` 的 head 打印（`tee` 把 stdout 吞了，显示 `@ ?`）。
    - 实测：`task-cad34dc040eb60bf2067a2d9005d5b7c` → 19:50:21 节点 in_progress → 19:52:10 completed →
      19:52:57 主任务 **completed**；证据 `evals/results/S-001-20261206T115257Z.json`
      （`seeding.exec_ids` 5 个、`has_40hex_sha=true`）。
    - 日常用法：`python scripts/smoke_task.py --apply`，其它参数都不用加。

28. **配置仓自己也能进沙箱；本仓 issue 不再误派（2026-12-06 20:10）**
    - `repo_sync.py` 新增 `--deps "pytest,pyyaml"`（默认仍是 `pytest`），`DEFAULT_EXCLUDES` 增加
      `backups`、`releases`——否则 129MB 的备份会把 tarball 撑大（实测降到 8s 内、几十 MB）。
    - 实测把本仓种进一个执行沙箱：`--repo D:\MyWorkspace\agent-platform --name agent-platform
      --exec exec-37060f19b00… --pytest --deps "pytest,pyyaml"` → 沙箱内 `render.py --check`
      `PASS: 0 error(s)`、`smoke.py --offline` `RESULT OK`、`git log -1` 正常。
    - `repo_bridge.py --worker-repo <沙箱>/agent-platform` 抽取正常（198B/1 文件，守卫 PASS）。
      **注意**：pyyaml 必须下载 manylinux 轮子（`--platform manylinux2014_x86_64 --python-version 3.11`），
      宿主下载的 `win_amd64` 轮子装不进容器。
    - `intake.py` 新增 `agent:local` 标签：登记 backlog、生成 spec，但**永不派发**（`local: 不派发（宿主执行）`）。
      起因是 `--pull --apply` 一次把 #23/#24（改本仓脚本）派了出去，Manager 真建了任务
      （`task-80c11900…`、`task-76841afe…`），只能取消——本仓改动应当在宿主执行。
      两个 issue 已改打 `agent:local`，backlog 状态回 `queued`。

29. **对话轨闭环：个人房间消息在用过工具之后也能回复（2026-12-06 21:00，p18）**
    - 症状：向 Leader/Worker 个人房间发消息，回合里只要调用过工具（`tool.begin`/`tool.end`），
      就会 `inference.end` 之后紧跟 `inference.interrupted "work requires delivery or verification, or is terminal"`，
      用户收不到答案；纯文本回合则正常。
    - 根因链（补丁 0009 的 `trace` 字段定位）：回合用工具后 controller 把 execution 标成 `needs_verification`；
      于是 ① `message_save_reply` 被拒，② 下一次 `sessions.load()` 直接 409，③ 回复已投递后末尾的
      `sessions.load()` 又把成功回合改判失败。
    - 修法（三片，均在同一文件）：`0008` 围栏时把回复正文直接投进房间再取消该 execution；
      `0010` 会话缓存被围栏时丢缓存用新会话继续；`0011` 缓存回写失败不再改判已投递的回合。
    - 实测（dev-lead，`pending` 非空，工具回合）：`13:01:05 tool.end → 13:01:07 inference.end →
      13:01:08 matrix.session_cache_fenced → 房间收到 "pong10 Sun Dec 6 13:01:05 UTC 2026"`。
    - 5 个 Worker 全部 `agt update worker --image …:v1.2.9-p18` + `wake`，均 `Running`、无 `skillWarnings`；
      `versions/platform.lock.yaml` 的 `spec.worker.images.worker` 已锁 p18 digest
      `sha256:cf84c52c582c4e07066446f4a15a5f0625d943be05abde3fbe7c926583069b2d`。
    - 已知残余：陈旧 execution 仍会周期性打出 `matrix.failed "worker runtime state changed"`（0004 路径，
      不影响本轮），以及被兜底的回合不在控制面留执行回执（对话场景不需要回执）。
    - 补丁清单与到期日：`patches/README.md`（0001–0004 + 0008–0011 共八片，2027-03-06 到期）。

30. **重启后回复投递失败：补丁 0012 让桥在启动时自愈（2026-12-06 22:40，p20）**
    - 症状：重建/重启 Worker 后，Leader 能认领新消息、也能建 DAG，但回复与节点完成通知都投不出去，
      日志是 `matrix.failed "worker runtime state changed"`；主任务因此停在 `in_progress`，只能人工 cancel。
    - 根因：容器重建换了进程身份，controller 侧仍留着上一代进程创建的 `pending` 操作；
      认领被 0004 兜住（跳过），但「投递/完成」没有兜底，事件反复失败并占住房派发位。
    - 处置（0006 的教训：不要在 Windows 上直接改 YAML/补丁文件）：
      1. `docker run --rm --entrypoint cat <上游镜像> /opt/agentteams/scripts/matrix_bridge.py` 取基线（注意是 CRLF，
         PowerShell `>` 会写 UTF-16）；
      2. 打 `patches/0012-matrix-bridge-clear-foreign-executions.patch`（66 行），新增 `clear_foreign_executions()`
         并在 `matrix.start()` 之后调用，按 `identity.process_id != 当前进程` 取消外来 pending；
      3. `python scripts/build_patched_image.py --patch 0012...` 构建 `v1.2.9-p20`
         （`IMAGE_ID sha256:3cc50f2706e536e506329b4c27707ec8aaea8c9415f84efec400f96eb54c4282`）；
      4. 5 个 Worker 全部 `agt update worker --image …:v1.2.9-p20` + `wake`，均 `Running`、`grep -c clear_foreign_executions` = 2。
    - 实测：dev-lead 启动时 7 条 `matrix.foreign_execution_cancel_failed "Worker Matrix input not found"`
      （幽灵 pending，事件文件已不在 controller），随后 `inference.begin → inference.end` 正常；
      `task-80423d6184961fa09d6c0cc325ec2308` 在 p20 上线后**自行收口为 completed**（此前一直 in_progress）。
    - 新跑 S-001：22:35:42 起 → 22:40:25 `main=completed`，`RESULT OK: task completed … real git evidence present`；
      证据 `evals/results/S-001-20261206T144025Z.json`。
    - 仍未闭环的只剩「重启后第一轮对话回复」：投递仍报 `worker runtime state changed`，
      需要重建该 Worker（干净账号态）或等幽灵 pending 自然淘汰；任务轨不受影响。

31. **重建 dev-lead 换干净账号态：对话轨最后一条也收掉（2026-12-06 23:06）**
    - 起因：p20 让任务轨自愈，但「重启后第一轮对话回复」仍报 `worker runtime state changed`
      —— controller 侧 7 条没有事件文件的幽灵 pending，`message_cancel` 一律 `Worker Matrix input not found`，API 删不掉。
    - 实际操作顺序（有坑，按此顺序）：
      1. 备份：`docker exec agentteams-worker-dev-lead sh -c "tar czf /tmp/b.tgz -C /root/agentteams-fs/agents/dev-lead runtime"`
         + `docker cp` 到 `.tmp/`（2.3MB）；
      2. **不能直接 `agt delete worker dev-lead`**：返回 `409 worker is a member of team chipdeep-squad`；
         也不能直接 PUT team 删除成员：返回 `400 workerMembers must contain exactly one team_leader`；
      3. 所以先「换临时 leader」：GET `/api/v1/teams/chipdeep-squad` → 去掉 dev-lead、把 `repo-analyst`
         的 role 改成 `team_leader` → PUT 回去（HTTP 200，readyWorkers 4/4）；
      4. `agt delete worker dev-lead` → `worker/dev-lead deleted`；
      5. `agt apply -f build/chip-deep/agentteams.yaml` 会报 `worker/dev-lead configured`，但实际**没建成**
         （`agt worker status --name dev-lead` → 404）；需要把渲染文件切成单文档
         `build/chip-deep/_dev-lead.yaml` 单独 `agt apply -f`，再 `agt worker wake --name dev-lead`；
      6. 结果：5 个 Worker 全 `Running`、team `Active`、`leader=dev-lead`、`ready=4/4`，
         5 个 identity 都含「平台运行约束」（dev-lead 700 字符）。
    - 验证（重建后）：
      - 普通回合：向新个人房间 `!tiFFCtPkkz0nUTflre:…` 发「reply pong only」→ **10 秒内收到 `pong`**；
      - 带工具回合：发「执行 `date -u` 并原样回复」→ 房间收到 `bash · succeeded`、`执行过程`、
        正文 **`Sun Dec  6 15:02:45 UTC 2026`** —— 用过工具也能回复；
      - S-001：23:04:25 起 → **23:06:15 `main=completed`**，`RESULT OK: task completed … real git evidence present`，
        证据 `evals/results/S-001-20261206T150615Z.json`。
    - 残余噪音：回合结束后仍会打一条 `inference.interrupted "work requires delivery or verification"`，
      但回复已由 0008 兜底投递，不影响用户；日志里看到即可忽略。
    - 结论：**对话轨 + 任务轨都已闭环**；`release_stale_pending.py` 与「重建 Worker」都降级为异常处置手段。

32. **Worker 名全局唯一：一次 apply 覆盖了 chip-deep 的 verifier（2026-12-07）**
    - 现象：TA 的 `verifier` / `code-reviewer` 与 chip-deep 同名，`agt apply -f build/tradingagents/agentteams.yaml`
      报 `HTTP 400: Worker verifier is already a member of Team chipdeep-squad`；但之前同批的
      `worker/verifier configured` 已经**把 chip-deep 的同名 Worker 改成 TA 身份与技能**——同名资源是修改不是冲突。
    - 恢复：删掉误建的 `trading-lead/backend-dev/research-dev/frontend-dev` → 重 apply
      `build/chip-deep/agentteams.yaml` → chip-deep `verifier`/`code-reviewer` 身份与 `chipdeep-*` 技能复原；
      TA 全部改名 `ta-*` 后重新 apply。
    - 防再犯：`scripts/render.py` 新增 `check_unique_worker_names()`（跨 profile 重名报 error），
      `scripts/selftest.py` 新增用例「worker name reused across profiles」；`render --check` 11 项全 PASS。
    - 技能下发（同次踩到）：`agt skill publish -f` 只进资产目录，Worker 仍报
      `Worker skill not found ... (Worker copy missing)`；有效路径是把技能目录放到 controller
      `/root/worker-skills/` → 重 apply 清 warning → `agt worker sleep` + `ensure-ready` 重启，
      物化到 `/root/agentteams-fs/agents/<worker>/skills/`。6 个 `ta-*` 已逐个验证。

33. **命名规范 v1 与两个小队改名（2026-12-07）**
    - 标准：`docs/naming.md`（决策 `docs/adr/0004-naming-standard.md`）。squad id 无连字符，
      worker = `<squad>-<role>`、Team = `<squad>-squad`、Human = `<squad>-owner`、
      Skill = `<squad>-<capability>`，租户三件套等于 Team 名。`render.py` 强制校验
      （squad regex、role 白名单、跨 profile 唯一、Team/Human/minioPrefix 形状），
      `selftest.py` 新增 2 个反证用例，现 **13 项 PASS**。
    - 迁移：`profiles/chip-deep` → `profiles/chipdeep`，5 个 Worker 改为 `chipdeep-*`；
      TA 的 6 个 Worker 改为 `tradingagents-*`，Team `trading-squad` → `tradingagents-squad`，
      Human → `tradingagents-owner`。Worker 不能原地改名，按 runbook 删除重建。
    - 旧对象处置：11 个旧 Worker 的 `runtime/` 状态先归档到 `.tmp/pre-rename/state/`
      （11 个 tar，1.6MB，不入库）；旧 Team 与旧 Human（`rd-owner`、`ta-owner`）已删除。
    - 结果：chipdeep 5/5 + tradingagents 6/6 Running，两个 Team Active，LeaderReady=true，
      `skillWarnings` 全空，identity 含「平台运行约束」。房间/任务历史按旧名留在旧会话里。
34. **S-002：tradingagents 小队最小闭环（2026-12-07）**
    - `scripts/smoke_task.py` 现按 `--scene` 区分场景（S-001 chipdeep / S-002 tradingagents），
      仓库路径从 profile 的 `spec.repo` 或 `spec.repos[0]` 解析，播种目录名与 profile 的
      `path` 一致（`./tradingagents`，不是宿主目录名）。
    - 实跑：`python scripts/smoke_task.py --scene S-002 --apply --prewake` → 主任务
      `task-43bb115a…`，**160 秒 completed**，Leader 拆成 1 个节点派给 `tradingagents-verifier`，
      Worker 报告 HEAD `10029132…`、分支 `main`、最近 3 条提交，`git status --short` 为空。
    - 核对：报告里的 SHA 与宿主仓 `git rev-parse HEAD` **逐位一致**（不是背出来的）。
    - 场景文档：`evals/smoke/S-002-squad-minimal-loop.md`；证据
      `evals/results/S-002-20261207T074147Z.json`。
    - 结论：第二个作战单元的「Manager → Leader → Worker → 结果」链路成立，多小队不是摆设。

35. **tradingagents 任务卡死：worker token 1 小时过期且无续期（2026-12-07）**
    - 现象：任务房间 `!KYW9ckwGhoktwpJRNQ…` 的 `triage-review` 节点卡在 in_progress，
      `tradingagents-lead` 与 `tradingagents-code-reviewer` 每 2 秒刷
      `matrix.failed: Task recovery request failed (HTTP 401); read the current Task before retrying`；
      Dashboard 上该节点显示「执行失败」，admin 的消息全未读。
    - 根因一：worker bearer token 在 `/var/run/secrets/agentteams/token`（volume
      `agentteams-worker-<name>-auth`），JWT `exp-iat=3600` 秒；全部 worker 的 `iat≈09:45Z`，
      **没有任何续期机制**。过期后 `lib/task_recovery.py:66` 对 401 抛 `RecoveryUnavailable`，
      恢复请求永远失败，`matrix_bridge` 卡在固定 pending 上，新消息无法派发。
      `agt worker sleep/wake` 复用同一容器与卷，**不会**刷新 token；
      `agt update worker --name X --image <img>` 重建容器才会拿到新 token。
    - 根因二：最初的失败是模型网关瞬时 `WEB_PROVIDER_ERROR`（`api key ****50fc is invalid`），
      同一个 key 手动请求 `HTTP 200 / 0.36s`，属于上游瞬时故障，不是配置错误。
    - 处置：6 个 tradingagents worker 全部 `agt update worker` 到
      `agentteams-harness-deepseek:v1.2.9-p20`（顺带补齐 ⑤/⑯ 的运行时补丁）并刷新 token；
      卡死任务 `task-c3799e8fd762ee20bf78402805ce206d` 以「token 过期 + 陈旧恢复阻塞」取消
      （cancellation `902aad5c…`），并按原需求重新向 leader 发起。
    - 已解决（2026-12-07）：leader 的「长跑」不是死锁，而是被截断回合的恢复重放——49 步 checkpoint
      单次重放耗时 6 分 29 秒（14:45:23 → 14:52:02），跑完后 `inference.end exit_code=0`、pending 清零；
      随后 DM 探测 6 秒回 `pong`，`sleep`+`wake` 后 `runtime.ready` 4.5 秒、日志无 `recovery:` 重放。
      规则与处置写进第 36 条与 `runbooks/incident.md` §12。
    - 已实现兜底（2026-12-07）：`scripts/rotate_worker_tokens.py` 读每个 worker 的 JWT `exp`，
      余量低于阈值时用 `agt update worker --name <w> --image <当前镜像>` 重建容器换新 token；
      默认 dry-run、跳过有 `in_progress` 任务的团队、单次最多重建 2 个、只打印 `exp` 不打印 token。
      配套 `scripts/rotate_worker_tokens.cmd` + Windows 计划任务 `AgentPlatform-RotateWorkerTokens`
      （每 15 分钟一次），日志 `.tmp/token-rotation-last.json`；runbook 见 `runbooks/rotate-worker-tokens.md`。
    - 尚未做根因修复：controller 的 `AGENTTEAMS_AUTH_TOKEN_EXPIRATION_SECONDS`（默认 3600）才是源头，
      调大或让 controller 滚动刷新需要重建 controller 容器/等上游，超出本仓「不改上游」边界。

36. **推理中途被 sleep/update 截断会在下次唤醒时重放整个回合（2026-12-07 实测）**
    - `tradingagents-lead` 在执行中被 `agt worker sleep` 打断，日志 `inference.failed` +
      `InterruptedError: Worker is shutting down`；消息留在 pending，每次 boot 用同一 checkpoint 重跑，
      本次 49 步、耗时 6 分 29 秒。期间新消息只能排队，表现为「休眠 / 假死」。
    - 处置：wake 后**不要打断**，等 `inference.end exit_code=0`（pending 会清零），再验证
      「DM 探测 ≤10 秒回 pong」+「sleep/wake 后 `runtime.ready` ≤5 秒」+「无 `recovery:` 开头的 inference」。
    - 规则：回合进行中禁止 `sleep` / `update worker` / `docker restart`；必须停时先 `agt task cancel`
      让 execution 进终态；`scripts/rotate_worker_tokens.py` 已跳过有 `in_progress` 任务的团队。
    - 详见 `runbooks/incident.md` §12。

37. **两个应用、两个 Langfuse 项目：Collector 按 Worker 名分流（2026-12-08 实测）**
    - 背景：Controller 的 observability config 是全局单例（`projectId=chipdeep`），两个小队的 trace
      原本全落 `chip-deep` 项目，只能靠 tag 区分。
    - 做法：`observability/tracing/docker-compose.yml` 增加 `otel-collector`（contrib 0.131.0，
      别名 `agentteams-otel-collector:4318`），`otel-config.yaml` 用 `routing` connector 按
      `service.name` 分流：`^agentteams-worker-tradingagents-.*` → `trading-agents` 项目，其余 →
      `chip-deep`；两个项目的 Basic Auth 从 `.env` 的 `LANGFUSE_AUTH_*` 注入（不提交）。
    - 生效：Controller `collectorEndpoint` 改为 `http://agentteams-otel-collector:4318` → `apply`
      全部 11 个 Worker → `agt worker sleep` + `wake`（不必重建容器，env 会刷新）。
    - 实测：`chat_probe` 两个 Lead 各发一条，`chip-deep` 项目出现 `chipdeep-lead / turn`
      （`07:17:24Z`），`trading-agents` 项目出现 `tradingagents-lead / turn`（`07:17:34Z`）与
      `tradingagents-code-reviewer`，两个项目互不串。
    - 限制：Dashboard「追踪」页只查 `projectId=chipdeep`，trading-agents 的 trace 要在 Langfuse UI
      切项目看。文档见 `observability/tracing/README.md`「两个应用、两个 Langfuse 项目」。
    - 闭环：Issue #47（`tasks/requests/PLAT-0004-langfuse-dual-project.md`）→ PR #46（`Closes #47`）；
      流程本身见 `docs/delivery-flow.md`。

以上第 7–33 条的处置原则见 `docs/adr/0002-upstream-defect-handling.md`：默认停在 L1（配置绕行），
L2（补丁）只给 `prepare-skills` 竞态与「跳过分支加一行 trace」留了口子。上游 issue 草稿现有 5 份
（新增 `agentteams-03-ingested-inputs-never-dispatched.md`），均**尚未提交**，在 `docs/upstream-issues/`
（清单见该目录 README）；提交后要把 issue 链接补回本表第 7–10 条。


38. **`agent:ready` 没有触发器**（2026-12-08）。核查结论：`intake.py` 是人工 CLI，`.github/workflows` 只跑门禁，controller 不轮询 GitHub，计划任务里也没有 intake 条目——标签本身不唤醒任何进程。本轮新增 `scripts/intake_poll.ps1`（两仓轮询 + `--skip-dispatched` 防重复派发）、`scripts/dispatch_watch.py`（发现 planned/无 room/无子节点的卡单并唤醒归属 Worker，退出码 3 供告警）、`runbooks/intake-automation.md`（为什么手动、怎么挂 schtasks、已知上游缺口）。

48. **合并不自动关 issue：closing 关键字被反引号包住（2026-12-11 修复门禁）**。PR #89/#91 合并后 #88/#90 仍 open：两个 body 的首行分别是 `` `Closes #88`：… `` 与 `` `Closes #90`：… ``，关键字只出现在行内代码里，GitHub 的 closing keyword 解析会跳过代码块与行内代码，所以合并没有触发关闭；`pr-guard` 的正则直接在原文上匹配，把这类写法放行了。已给 #88/#90 各发说明评论并手工置 `state=closed, state_reason=completed`。防复发四件事：① `check_pr_issue.py` 先剥离围栏与行内代码再匹配，没有正文引用但有代码引用时报「closing keyword is only inside code (inline `code` or a fence); GitHub ignores it…」并给出改法；② 新增 `--selftest`（6 个纯逻辑用例，不联网），`pr-guard.yml` 在真正检查前先跑它；③ `scripts/flow_audit.py` 同步改造，并对「merged but linked #N is still open」报违规，作为合并后的兜底（这次就是靠人工发现的，以后靠脚本）；④ `docs/delivery-flow-guard.md` 写明「关键字不能写进反引号/代码块」，并把审计层补上 merged-but-open 这条。闭环：issue #92 → `ai/pr-guard-code-span` → PR #93（`Closes #92`）。


49. **依赖机器人的 PR 被 guard 误杀；eslint 10 的 @eslint/js 缺失（2026-12-11）**。trading_agents 三个 dependabot PR（#48/#49/#50）都红，两类原因：① pr-guard 对 bot 只豁免了分支前缀，仍要求 Closes #N，而 dependabot 正文永远没有 issue → 三个 PR 的 guard 全红；② eslint 9 曾自带 @eslint/js，升到 10 后该包不再随 eslint 安装，而 rontend/eslint.config.js 直接 import js from '@eslint/js'，于是 
pm ci 后 lint 报 ERR_MODULE_NOT_FOUND（#50）；③ typescript 7.0.2 与 @typescript-eslint@8.75.0 的 peer 	ypescript <6.1.0 冲突，
pm ci 直接 ERESOLVE（#49）。处置：guard 对 bot 跳过分支+issue 两条规则（本轮 PR，含文档）；#50 在 dependabot 分支补 @eslint/js@^10.0.1 并按 npmjs 手改 lock（本地 eslint 10 lint 0 error、	sc --noEmit 通过），推回该分支重跑；#49 因上游 peer 未支持 TS7，关闭 PR 并在 dependabot.yml 加 	ypescript 的 major ignore，等 @typescript-eslint 支持后再开。教训：升级 PR 的「CI 红」要先分清是**门禁误杀**还是**依赖真坏**，前者修平台、后者修业务仓或关 PR，不要用 --legacy-peer-deps 掩盖。

### 6.2 业务层

1. `chip-deep` 是已冻结的观察工具，**不要**让 Agent 新增因子、改 `base_stars`、改策略结论。
2. `task-0003` 分支未 rebase，push 前必须处理 `backlog.md` 冲突。
3. 本机 Windows 跑 `test_path_authority.py` 时，subprocess 必须指定 UTF-8，已修但未平台复评。

---

## 7. 下一步（按优先级）

### P0：恢复平台 —— ✅ 已完成（2026-12-05）

1. ~~启动 Docker Desktop~~ 已运行（Server 29.9.3）。
2. ~~启动 controller / manager / dashboard / 5 Worker~~ 8/8 Running。
3. 验证已固化：`python scripts/smoke.py` 全 PASS（含容器、digest、Worker、Team、Dashboard）。
4. 达成：5 Worker Running、Team Active、`skillWarnings` 为空。

### P1：建立 AgentPlatform 工作台 —— 🟢 8/8 完成，已推送并过 CI

| # | 项 | 状态 |
|:--|:--|:--|
| 1 | `git init` + 远端 | ✅ 远端 `origin https://github.com/zhangguanglai/agent-platform`；`main` 受保护 → 一律 `ai/**` + PR；**PR #1、#2 已合并**，`main` CI 全绿 |
| 2 | 建目录 | ✅ profiles/skills/prompts/policies/versions/scripts/evals/runbooks/observability/tasks/patches/docs |
| 3 | 迁 `chip-deep/docs/agent-squad/` 配置 | ✅ `profiles/chipdeep/{profile,team,human}.yaml` + `workers/*.yaml`（来源 commit `2892081`；2026-12-07 按命名规范改名，见 §6.1 第 33 条） |
| 4 | 迁 `.agent/skills/src/` | ✅ 6 个技能 + `skills/dist/*.zip` + `skills/skills.lock.yaml` + `skills/builtin.yaml`（13 个上游内置技能登记） |
| 5 | `versions/platform.lock.yaml` | ✅ 4 镜像锁 digest（已逐个 `docker image inspect` 核对），`smoke.py` 校验本地 digest 一致 |
| 6 | `scripts/render.py`、`scripts/smoke.ps1` | ✅ 用 `.py` 实现 `render.py` + `smoke.py` + `build_skills.py` + `selftest.py`（跨平台、与 AGENTS.md 命令一致） |
| 7 | `docs/adr/0001-four-plane-architecture.md` | ✅ |
| 8 | 跑通门禁 | ✅ `render.py --check` / `build_skills.py --check` / `selftest.py` / `smoke.py --offline` / `smoke.py` 全 PASS |

> 偏离说明：P1.6 原写 `smoke.ps1`，实际用 `smoke.py`。理由：AGENTS.md 的验证命令是
> `python scripts/smoke.py`，且 CI（`.github/workflows/validate.yml`）在 Linux 上跑，
> `.ps1` 无法复用。
>
> 补充（`0fe7713` 之后）：新增 `scripts/selftest.py` 做**门禁反证**——它把工作区复制到临时目录，
> 逐个改坏（重名 Worker、Leader 不在成员里、引用不存在的技能、镜像未锁 digest、identity 为空、
> 技能 frontmatter 名不符），断言对应门禁必须 FAIL。起因是发现“门禁全绿”本身不可信：
> 没有任何测试证明它会红。它已接入 CI 与 `smoke.py --offline`。

### P2：修复平台闭环的薄弱点

1. ~~锁 Manager/DSH 镜像 digest~~ ✅ Manager 已切 `deepseek-harness:v1.2.9` 并锁 digest；`requireManagerReady: true` 纳入 smoke。
2. “Manager/Leader 创建并派发任务”的 smoke —— 🔴 **重跑仍失败，失败点后移**
   - 第一次实跑（16:52）：派发到 `assigned` 就停住（等待唤醒），闭环断在“没人唤醒 Worker”；
   - 第二次实跑（18:22，已注入 `spec.runConstraints` 并 `sleep`/`wake` 全队）：主任务建成但
     Leader **连节点都没建**，25 分钟后仍 `planned`（`evals/results/S-001-20261205T104754Z.json`）；
     手动 `sleep`→`wake` 后 Leader 能接消息，但被
     `work requires delivery or verification, or is terminal` 挡住 —— 详见 §6.1 第 12 条；
   - `scripts/smoke_task.py`：默认 dry-run，`--apply` 真派发，`--prewake` 先唤醒全队；
     以 Matrix admin 身份给 Manager 房间发只读任务，轮询任务终态并校验证据，结果写 `evals/results/S-001-*.json`；
   - **实跑结论（2026-12-05，见 `evals/results/S-001-20261205-blocked.json`）**：
     - 通过的部分：Manager（DSH）收到消息 → 建主任务 → Leader 建 2 节点 DAG → 派给 repo-analyst →
       worker 真实执行只读 git 命令（30+ 次 `bash` 调用）→ `chip-deep` 全程无写入（`git status --short` 为空）；
     - 未通过的部分：执行节点收口（停在 `assigned`）、Leader 会话恢复报错、下游 `verify` 永远不被触发；
   - 因此 S-001 的判定是 **“派发与执行可用，收口与复核不可用”**，人工步骤（唤醒 worker、推进节点）目前不可省；
   - 上游缺陷的处置原则已定：`docs/adr/0002-upstream-defect-handling.md`（L0 观测 → L1 配置绕行 →
     L2 补丁 → L3 上游，默认停在 L1）；L0 的对账工具是 `scripts/closure_watch.py`；
   - 场景文档仍是 `evals/smoke/S-001-squad-minimal-loop.md`；平台缺陷细目见 §6.1 第 7–10 条。
3. GitHub 访问 —— 🟢 已跑通：**GitHub App + token，取自环境变量 `github_pat`**；
   `scripts/git_push.py` 单次注入、不落盘（新增 `--branch/--create/--pr` 自动开 PR）；
   `runbooks/github-access.md` 写清所需权限（Contents、Workflows、Pull requests 三项读写）。
   `main` 受保护，直接推会被拒 → 统一走 `ai/**` + PR。首次 CI 已 10/10 通过。
4. 把 `test_path_authority.py` 接入 chip-deep CI（未动，属业务仓；需要 PR 通道）。
5. 运行约束进 identity —— ✅ 2026-12-05 已生效（线上）
   - 问题：`prompts/*.md` 只是模板，`render.py` 不读；运行中 Worker 的 `identity` 来自已 apply 的 YAML，
     所以改提示词文件对平台**零影响**。
   - 做法：新增 `spec.runConstraints.{leader,worker}`（`profiles/chip-deep/profile.yaml`，单一来源），
     `render.py` 校验（未知键/空值报错）后按角色拼到每个 Worker 的 `identity` 之前；
     注入文本用 `LiteralStr` 保留 `|` 块样式（PyYAML 遇到续行带缩进会退化成双引号单行）。
   - 内容：leader 五条（派发前 `agt get workers` → `wake` → `wait-ready` 再交节点；同一 Worker 串行；
     先 `agt task get` 核实再判卡死；`sleep`→`wake` 重建会话且**不重发原消息**；禁 `docker start`）；
     worker 三条（result 必须带 `executions[].id`；结论附命令与输出；只读任务不写文件）。
   - 上线动作：`agt apply -f build/chip-deep/agentteams.yaml` → 7 个资源 `configured` →
     5 个 Worker 逐个 `sleep`→`wake` → `agt get workers -o json` 五个 identity 均含“平台运行约束”，
     重启后 3 分钟日志无 `inference.failed` / `refusing to replace`；`smoke.py` 0 error / 0 warning。
   - 回滚：`git revert` 该提交 → `render.py` → `agt apply` → `sleep`/`wake`（身份是纯文本，无状态迁移）。

### P3：接入 tradingagents —— ✅ 已上线（2026-12-07，6/6 Running，`trading-squad` Active）

设计已落盘，实施拆成 7 个 issue，按依赖顺序推进：

- 设计：[ADR-0003 一个应用、多个代码仓](docs/adr/0003-multi-repo-app-model.md)、
  [TradingAgents 接入规划](docs/planning/tradingagents-onboarding.md)
- issue：[#30](https://github.com/zhangguanglai/agent-platform/issues/30)（设计）→
  [#31 render](https://github.com/zhangguanglai/agent-platform/issues/31) →
  [#32 repo_sync](https://github.com/zhangguanglai/agent-platform/issues/32) →
  [#34 intake](https://github.com/zhangguanglai/agent-platform/issues/34) →
  [#33 repo_bridge](https://github.com/zhangguanglai/agent-platform/issues/33) →
  [#35 profile](https://github.com/zhangguanglai/agent-platform/issues/35) →
  [#36 S-002](https://github.com/zhangguanglai/agent-platform/issues/36)

**#35 已落并已 apply**：`profiles/tradingagents/`（`profile.yaml` +
6 个 `workers/*.yaml` + `team.yaml` + `human.yaml`）+ 6 个技能
`skills/src/tradingagents-*`；`render --check` 渲染出
`build/tradingagents/agentteams.yaml`（6 Worker → Team → Human）。
小队是 **6 人**：`ta-lead`、`ta-backend-dev`、`ta-research-dev`、`ta-frontend-dev`、
`ta-verifier`、`ta-code-reviewer`；租户 `trading-squad` / `trading-squad` / `trading-squad/`。

上线记录（2026-12-07）：

1. Worker 名在平台上**全局唯一**。首次 apply 用了 `verifier` / `code-reviewer`，
   把 chip-deep 的同名 Worker 覆盖成 TA 身份（`agt apply` 对同名资源是修改而非报错）。
   已全部改名 `ta-*`，`render.py` 增加跨 profile 重名检查，`selftest` 增加对应用例；
   chip-deep 的 `verifier` / `code-reviewer` 已用 `build/chip-deep/agentteams.yaml` 恢复。
2. `agt skill publish -f` 只写资产目录，Worker 仍报 `Worker skill not found`。
   实际生效的是把 `skills/src/tradingagents-*` 放到 controller `/root/worker-skills/`，
   重 `agt apply` 清 warning，再 `agt worker sleep`+`ensure-ready` 重启，
   技能才会物化到 `/root/agentteams-fs/agents/<worker>/skills/`。
3. 验收：6/6 Running、6 个 identity 均含 TA 运行约束、`skillWarnings` 为空、
   `/skills/` 各物化 2 个技能；chip-deep 5 个 Worker 未受影响。

上线后必须解决的仍是 **依赖现状「先 B 后 A」**：Worker 容器里没有 TA 的 Python 依赖
（langchain/langgraph/pandas 等 26 个）与前端 `node_modules`，容器内跑不了
`pytest` / `npm run lint` / `npx tsc --noEmit`。当前验收走宿主 bridge
（`repo_bridge.py` + 宿主 venv）；依赖镜像（A）作为后续任务。

要点（详见上述文档）：

1. 一个应用仍是一个 Team / Consumer / Space / 一组 Worker；仓用 `spec.repos[]` 描述，`spec.repo` 保留为单仓别名。
2. 一个任务只改一个仓；跨仓改动拆任务用 `dependsOn`，不做跨仓原子提交。
3. TA 的 guardrails 与 chip-deep **语义相反**（TA 的产出就是研究结论），必须单独一个技能。
4. 接入前置：TA 工作树收拾干净；`.venv` 与 `data/` 必须排除同步。

### P4：task-0003 收口 —— 🟡 rebase + push 已完成，仅剩 PR

```powershell
cd D:\MyWorkspace\chip-deep
# 已完成（外部会话）：
#   git rebase origin/main → HEAD 2892081 → git push -u origin ai/task-0003-path-authority
# 剩余：
git switch main; git pull --ff-only        # 本地 main 落后 8 个提交
python tests/test_path_authority.py -v     # 复跑验收（rebase 后需重录证据，已由 2892081 完成）
# 然后开 Draft PR（需要 GitHub token 或网页操作）
```

PR 存在与否**未知**：本机没有 `gh` CLI，也没有 GitHub token，无法查询。


---

## 8. 关键命令

### 平台

```powershell
docker ps -a --filter name=agentteams
docker exec agentteams-controller sh -c "agt get workers -o json"
docker exec agentteams-controller sh -c "agt get teams -o json"
docker exec agentteams-controller sh -c "agt get managers -o json"
```

### chip-deep

```powershell
cd D:\MyWorkspace\chip-deep
git status -sb
git log --oneline -5
python tests/test_path_authority.py -v
python -m ruff check . --no-cache
```

### GitHub 推送（已定方案：App + token，不落盘）

```powershell
python scripts/git_push.py --branch ai/<name> --create --pr   # 推 ai 分支并自动开 PR（推荐）
python scripts/git_push.py --branch ai/<name>                 # 只推分支，PR 手动开
python scripts/git_push.py origin main --dry-run               # 看会推什么（直推 main 会被保护拒绝）
```

- token 需要 **Contents / Workflows / Pull requests** 三项 **Read and write**（仓库里有 `validate.yml`）；
- `main` 受保护，直接推会被拒（`GH006: Protected branch update failed`），走 `ai/**` + PR；
- PR 开好后 CI 会自动跑 `validate.yml`，绿灯后由人类合并（Agent 不自动合并）；
- 权限表、轮换、GitHub App 换法见 `runbooks/github-access.md`。

### 平台任务冒烟（S-001）

```powershell
python scripts/smoke_task.py            # dry-run：只打印将发给 Manager 的任务文本
python scripts/smoke_task.py --apply    # 真派发，轮询到终态，证据写 evals/results/
```

> `agt task create` / `agt message` 在容器外不可用（需要 agent 会话上下文）；
> 脚本以 Matrix admin 身份登录 `127.0.0.1:18080` 后给 Manager 房间发消息。

### GitHub MCP（待配置）

1. 新建 fine-grained PAT，仅 `zhangguanglai/chip-deep`：
   - Contents: Read and write
   - Pull requests: Read and write
   - Issues: Read and write
   - Metadata: Read
   - 不要 Administration / Secrets / Workflows。
2. 写 `github-mcp.yaml`（放仓库外）：
   - `C:\Users\13826\.config\agentteams\github-mcp.yaml`
3. 在 controller 执行：

```powershell
docker cp C:\Users\13826\.config\agentteams\github-mcp.yaml agentteams-controller:/tmp/github-mcp.yaml
docker exec agentteams-controller sh -c "agt gateway mcps save -f /tmp/github-mcp.yaml"
docker exec agentteams-controller sh -c "agt gateway mcps get github"
docker exec agentteams-controller sh -c "agt gateway mcps verify github"
docker exec agentteams-controller sh -c "agt gateway mcps call github --tool get_me --arguments '{}'"
```

4. 给 Worker 绑定 `mcpServers` 后再跑一次任务。

> 不要使用旧的 `setup-mcp-server.sh`：它依赖未初始化的 Higress Console，并且会批量授权所有 Worker。

### 版本升级

```text
1. 改 versions/platform.lock.yaml（一次只升一个平面）
2. python scripts/render.py --check
3. 快照旧 lock 到 releases/platform.lock.<rev>.yaml
4. 拉新镜像取 digest，docker 起新容器
5. python scripts/smoke.py + 跑 evals/smoke/S-001
6. 退不回去就不发：runbooks/rollback.md
7. 更新 HANDOFF.md 第 4 节与第 7 节
```

细节见 `runbooks/upgrade.md`。

---

## 9. 安全约束

1. 不提交 `.env`、`*_token`、`*.db`、`data/`、`agentteams-manager.env`。
2. Worker 不持有真实 GitHub/交易/模型密钥；全部走 Higress consumer。
3. Agent 只写 `ai/**` 分支；`main` 必须 PR + CI + 人类批准。
4. 不自动合并、不自动发布、不改生产数据。
5. `chip-deep` 不新增因子、不改策略结论。
6. 平台升级前备份 CR、Matrix/MinIO 卷、当前 lock。
7. 不手工改 DSH session 数据库或 `SessionHeader.cwd`。

---

## 10. 新 session 启动提示

把下面这段直接发给新 session：

```text
先读 D:\MyWorkspace\agent-platform\AGENTS.md 和 HANDOFF.md。

然后执行：
1. pwd 与 git status
2. python scripts/smoke.py          # 一次拿到容器 / Worker / Team / Dashboard 状态
3. 汇总“已完成 / 未完成 / 当前阻塞”
4. 从 HANDOFF.md 的 P2 继续（P0/P1 已完成，不要重做）
5. 若 Worker 刷 `Task recovery request failed (HTTP 401)`，先查 worker token 是否过期
   （§6.1 第 35 条：token 有效期 1 小时且无自动续期，过期后恢复恒 401）

P2 的当前入口是“S-001 闭环不通过”（见 §7 P2.2 与 §6.1 第 7–10 条）：
- 先看 `evals/results/S-001-20261205-blocked.json` 了解实跑证据；
- worker 会跑、Leader 不会收口，这是当前最大的平台缺陷，不要把它当成“任务没派出去”。

每完成一个阶段就更新 HANDOFF.md 第 4 节“当前状态”，
并在 HANDOFF.md 第 7 节把已完成项改成 ✅。
```

---

## 11. 待用户拍板的决策

1. ~~`AgentPlatform` 远端地址~~ ✅ 已定：`https://github.com/zhangguanglai/agent-platform`（公开），`origin` 已配置。
2. ~~可见性~~ ✅ 已定：公开。
3. ~~首次 commit~~ ✅ 已做（`0fe7713`、`9622715`，见 §3.2）。剩 push，卡在 PAT 权限，见 §6.1 第 5 条。
4. ~~Manager 运行时~~ ✅ 已定并执行：切 `deepseek-harness:v1.2.9`，`ready=true`。
5. tradingagents 集成模式：纯代码仓 / 代码+服务 / 纯服务？
6. 平台隔离级别：L1 共享 / L2 命名空间 / L3 实例隔离？
7. 是否把 `docs/agent-squad` 从 `chip-deep` 完全移出（现已由 `profiles/chip-deep/` 接管）？
8. 是否把 `.agent/tasks` 保留在业务仓（建议保留，便于 PR 审计）？
9. ~~GitHub 访问方式~~ ✅ 已定并跑通：GitHub App + token，取环境变量 `github_pat`；权限补齐后 PR #1 已开出且 CI 全绿。
10. **PR #1 谁来合**：`main` 受保护、CI 已过，合并是人类的动作（Agent 不自动合并）。
11. **`ai/bootstrap-platform` 是否作为长期分支策略**：后续每个平台改动都走 `ai/<change>` + PR，还是要一个 `platform-backlog` 分支？
12. ~~worker token 续期方式~~ ✅ 已按 B 落地：`scripts/rotate_worker_tokens.py` + 计划任务
    `AgentPlatform-RotateWorkerTokens`（15 分钟一次，见 `runbooks/rotate-worker-tokens.md`）。
    根因修复（调大 `AGENTTEAMS_AUTH_TOKEN_EXPIRATION_SECONDS` 或 controller 滚动刷新）仍待上游。
10. **新问题**：S-001 暴露的 Leader 收口缺陷（§6.1 第 9、10 条）要不要改上游（给 AgentTeams 提 issue 或打补丁）？不改就只能靠人工唤醒与人工推进节点。

---

## 12. 附录：关键文件清单

### 平台配置（已迁入本仓）

```text
D:\MyWorkspace\agent-platform\
  docs\architecture.md                        # 从上到下的架构总览（仓间交互/R0–R8 交付流程/断点/速查）
  docs\naming.md                              # 命名规范 v1（squad / worker / skill / 租户）
  docs\upstream-issues\                       # 上游缺陷草稿（agentteams-01..04、dsh-01..02）
  docs\adr\0001-four-plane-architecture.md
  docs\adr\0002-upstream-defect-handling.md
  docs\adr\0003-multi-repo-app-model.md
  docs\adr\0004-naming-standard.md
  observability\tracing\                      # 本机 Langfuse v3 栈（compose + README，.env 不入库）
  versions\platform.lock.yaml                 # 4 镜像 digest
  profiles\chipdeep\profile.yaml
  profiles\chipdeep\team.yaml
  profiles\chipdeep\human.yaml
  profiles\chipdeep\workers\{chipdeep-lead,chipdeep-repo-analyst,chipdeep-python-dev,chipdeep-verifier,chipdeep-code-reviewer}.yaml
  profiles\tradingagents\workers\{tradingagents-lead,tradingagents-backend-dev,tradingagents-research-dev,tradingagents-frontend-dev,tradingagents-verifier,tradingagents-code-reviewer}.yaml
  build\chipdeep\agentteams.yaml              # 渲染产物（gitignored）
  build\tradingagents\agentteams.yaml
  scripts\{render,build_skills,smoke,import_legacy_squad}.py
  skills\builtin.yaml                         # 上游内置技能登记
  skills\skills.lock.yaml
```

原位置（保留只读，不再作为事实源）：

```text
D:\MyWorkspace\chip-deep\docs\agent-squad\
  README.md          # G0–G7 闭环口径（已落到 policies/）
  runbook.md         # 部署/联调/故障（已落到 runbooks/）
  backlog.md         # 任务池
  agentteams-dsh-chipdeep.yaml   # 原始 7-doc 清单（已由 profiles/ 接管）
```

> 迁移脚本：`python scripts/import_legacy_squad.py`（一次性，保留中文字面与 `|` 块格式）。

### 技能

```text
D:\MyWorkspace\agent-platform\skills\
  src\chipdeep-repo-recon\SKILL.md
  src\chipdeep-guardrails\SKILL.md
  src\chipdeep-test-map\SKILL.md
  src\chipdeep-python-refactor\SKILL.md
  src\chipdeep-independent-verification\SKILL.md
  src\chipdeep-pr-review\SKILL.md
  dist\*.zip                       # 由 scripts/build_skills.py 生成
  skills.lock.yaml                 # 与 dist/src 一致性
  builtin.yaml                     # 上游 13 个内置技能
```

原位置：`D:\MyWorkspace\chip-deep\.agent\skills\`（**未删除**，`build_skills.py` 仍在那边）。

### 任务证据

```text
D:\MyWorkspace\chip-deep\.agent\tasks\
  TASK-0001-fix-f821\
  TASK-0002-cli-contract\   # 在 task-0002 分支/合并提交中
  TASK-0003-path-authority\
```

### 方案文档

```text
D:\MyWorkspace\Agent-Harness-Learning\plans\
  AgentTeams-DSH-GitHub-AI研发小队整体方案.md
  agentteams-dsh-squad.yaml
  AgentTeams-研发团队实施方案.md
  agentteams-dev-team.yaml
```
39. **intake 自动化上线 + 一次重复登记事故**（2026-12-08）。计划任务 `AgentPlatform intake poll` 注册成功（每 10 分钟，`logs/intake/*.log`）。首次实跑派发 chip-deep#10/#12 各 1 个任务；**trading_agents#35 被重复登记**——原因是我在 rebase 时用 `git stash -u` 把 `tasks/backlog/` 运行时状态一起收走了，dedupe 记录丢失，`--skip-dispatched` 无从判断。重复任务 `task-9af439590970a7f99f31f07b62a487e0` 已取消，`#35` 仍由 `task-45e51d8ab65a77eabb9d56d4f3259924` 承接。教训：**backlog store 是运行时状态，不能进 stash**；已把 `[Console]::OutputEncoding` 写进 poll 脚本修日志乱码。另新增 `docs/upstream-issues/dsh-03-message-not-admitted-after-failed-turn.md`（一次失败 turn 之后会话永久不可用）。`git stash` 里仍留着旧的 dry-run 产物，不要随手 pop。

### 2026-12-10 追加（p21 / 轮换 / 通知丢失）

40. **p21：DSH 提示词渲染器把字面量花括号当变量**。任务正文里出现 `{{.Image}}` 这类非变量占位符时，`opt/agentteams/dsh/node_modules/@deepseek-ai/dsh-system-prompt/lib/index.js` 抛 `malformed prompt variable reference`，整轮 turn 失败且会话被围栏。补丁 `patches/0013-dsh-system-prompt-literal-braces.patch` 改为按字面量保留，真变量拼错仍报 `unknown prompt variable`；构建脚本支持多文件 target，Dockerfile 改用 `{{TARGET}}`。实测：p21（`sha256:17bf1d91…`）下 `{{.Image}}` 任务跑满 20 分钟、64 次工具调用；p20 同任务 12 秒内 `turn.failed`。11 个 Worker 已全量滚到 p21，lock 已更新。
41. **Worker token 续期任务空转 100 分钟，11 个 Worker 全 401**。`\AgentPlatform-RotateWorkerTokens` 一直存在（每 15 分钟、Last Result 0），但旧命令没有 `--force`，团队一有 `in_progress` 就 `skipped-active-task`，于是 token 到期后所有 recovery/claim 都 401。新增 `--busy-floor`（默认 900 秒）：忙团队只在最后 15 分钟才重建；`.cmd` 改为 `--force --threshold 2400 --busy-floor 900 --max-per-run 2`，日志写 `logs/token-rotate/`。`runbooks/rotate-worker-tokens.md` 已同步这次事故。
42. **Worker 重启后，controller 的 handoff 通知不再送达**。`notifications.assigned.status=queued` 一直不投递，节点停在 `in_progress` 但 Worker 侧零事件：`chipdeep-code-reviewer` 在 `task-516f8bfc…` 的 review 节点就是这样卡住的。临时绕法是向该 Worker 的**私聊房间**发一条消息让它起一轮（任务的房间消息不行）；根因在上游的启动同步把 handoff 事件当成已读。这条已作为 `docs/upstream-issues/dsh-03` 的补充事实。
43. **TASK-0005 / chip-deep#12 首次全 DAG 闭环**：`task-516f8bfcac79797676cae18bbc3f4224` 的 recon → impl → review + verify 4/4 completed，主任务 `completed / SUCCESS`；平台把它落成 chip-deep PR #25（3 文件、CI 3/3 绿、未合并）。
44. **交付流程的强制执行（pr-guard）**（2026-12-10）。#75 是「先 PR 后 issue」的违规样本，已补 **issue #76** 并在 PR body 加 `Closes #76`。为了不再靠记性，四层强制落地：① 工具层——`task_to_pr.py` 任务标题无 `#N` 直接退出，开 PR 前再向 GitHub API 校验 issue 存在且不是 PR；② 门禁层——`.github/workflows/pr-guard.yml` 校验 head 分支必须是 `ai/*`（bot 除外）、body 必须出现 `Closes/Fixes/Refs #N`、被引用编号必须是真实 issue；③ 分支保护层——`main` 上把 `static` 与 `pr-guard` 设为 required checks，禁止直推与 force push（需管理员在 Settings 里勾选，属一次性手工）；④ 审计层——`scripts/flow_audit.py --limit N` 回扫三个仓的 PR，违规退出码 1，可接每周巡检。文档：`docs/delivery-flow-guard.md`；本机制自身按流程走：issue #77 → `ai/pr-guard` → PR #78。
45. **pr-guard 复用到两个业务仓**（2026-12-10）。PR #81（issue #80）把 `pr-guard` 改成 `workflow_call`：业务仓只放 10 行调用，脚本跨仓时从 `agent-platform@main` 下载，规则只有一处。已开调用 PR：chip-deep **#27**（issue #26）、trading_agents **#47**（issue #46），两边 `guard / guard` 均 success。反证：chip-deep **#29** 故意不写 `Closes`，其余三项 CI 全绿、仅 guard 红，验证「门禁真的会拦」（PR 已关、分支已删）。**注意 GitHub 上的检查名是 `guard / guard`**（调用方 job 名 / 被调用 job 名），不是 step 名。两个业务仓的 required checks 清单已写进 `docs/delivery-flow-guard.md`，仍需管理员在各自 Settings 里勾选。
46. **Langfuse 全平台断流：Collector 崩溃 + OTLP 鉴权 401（2026-12-11 发现并修复）**。现象：12-10 15:59（+08）后两个项目零新 trace，`agentteams-tracing-otel-collector-1` 一直 `Restarting`（`RestartCount=147`）；Controller 是 `mode=collector`，Collector 是唯一出口，于是两个应用同时断。根因一：`observability/tracing/otel-config.yaml` 的 `filter/unknown` 用了 `traces.exclude`，otelcol-contrib 0.131.0 不认这个键，启动即 `cannot unmarshal` 崩溃循环。根因二：同一改动把出站头换成 `X-Langfuse-Public-Key` / `X-Langfuse-Secret-Key`，而 Langfuse `/api/public/otel` 只认 `Authorization: Basic <base64(pk:sk)>`（实测 X 头 401、Basic 200）。修复：路由改成显式白名单（`agentteams-worker-tradingagents-*` / `agentteams-worker-chipdeep-*`）+ `traces/quarantine` 兜底，删掉 `filter/unknown` 与 `attributes/app`；鉴权回到 `.env` 的 `LANGFUSE_AUTH_*` 完整头（compose 映射 `CHIPDEEP_AUTHORIZATION` / `TRADINGAGENTS_AUTHORIZATION`）；`file_storage` 加 `create_directory`，Collector 以 root 跑（持久卷 root:root 建不了队列目录）；发布 `127.0.0.1:13133`；新增只读审计 `scripts/langfuse_audit.py`（`--strict` 非零退出，可挂巡检）。验证：12:08 +08 两个 Lead 各发一条真实消息，`chip-deep` 出现 `chipdeep-lead / turn`（04:08:52Z）、`trading-agents` 出现 `tradingagents-lead / turn`（04:09:41Z），互不串；探针 trace 已删。仍未解决：空名 trace、无 `externalId`/`version`、TA 3 个开发 Worker 无 trace、28 条历史错账——需要 Controller/DSH 注入属性。闭环：issue #88 → `ai/observability-pipeline-fix` → PR #89（`Closes #88`）。
47. **观测属性的「补缺层」与 Collector 健康检查的修正（2026-12-11 晚）**。① Collector 的 compose `healthcheck` 用 `wget`，而官方镜像是 distroless（无 `sh`/`wget`），容器内探针恒定 `exit -1`，`docker ps` 长期显示 `unhealthy`（FailingStreak 2535/2535）；已删掉该检查，健康改由宿主 `curl :13133/health` 与 `scripts/langfuse_audit.py` 判定，配置里写明原因防止再加回去。② Langfuse 的 `release` / `environment` 只认 `langfuse.*` 属性，而 DSH 只发 `agentteams.*`；Collector 新增 `transform/lf_defaults`（`set(...) where attributes["langfuse.x"] == nil`，保持上游优先），值来自 `.env` 的 `PLATFORM_RELEASE` / `TRACING_ENVIRONMENT`，compose 注入容器。实测探针 trace：`release=platform-2026.12.06.2`、`environment=local`。③ `externalId` 用四种候选属性实测均不生效（`langfuse.trace.external-id` / `langfuse.external.id` / `external.id` / `langfuse.trace.externalid` 全为 `null`）→ OTLP 没有该字段映射，只能走 SDK 或上游；`version` 同理无来源。这些写成 `docs/langfuse-otel-attribute-map.md`（字段 → OTel 属性 → 来源 → 状态 + 三条实测结论）。④ `scripts/langfuse_audit.py` 加 `no-rel` 列。闭环：issue #90 → `ai/obs-attribute-defaults` → PR #91（`Closes #90`）。
