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

平台闭环已在本机跑通，工作台仓脚手架已建成并通过门禁；剩下的是**接远端、开 PR、配 MCP、接第二个应用**。

- 8 个容器全部 Running，5 Worker healthy，Team `chipdeep-squad` Active（2026-12-05 复测）。
- `AgentPlatform` 已 `git init`，P1 脚手架（profiles/skills/lock/render/smoke/ADR/policies/prompts/runbooks/evals）已落地并**完成首个 commit**（`0fe7713`，58 files / 3671 lines）；**尚无远端、未 push**。
- 门禁已可自证：`scripts/selftest.py` 故意改坏配置，验证 `render.py` / `build_skills.py` 真的会 FAIL（7/7 通过）。
- `chip-deep` 的 `ai/task-0003-path-authority` **已 rebase 并已推到 `origin`**（外部完成，非本 session）；PR 是否存在未知（本机无 `gh`、无 GitHub token）。
- GitHub MCP **仍未配置**，Agent 还不能自动开 PR。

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

### 3.2 `AgentPlatform`（工作台仓，已建，待首提交）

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
├─ scripts/{render,build_skills,smoke,selftest,import_legacy_squad}.py
├─ runbooks/{install,apply-profile,upgrade,incident,rollback}.md
├─ observability/README.md
├─ patches/README.md              # 上游补丁流程（当前无补丁）
├─ docs/adr/0001-four-plane-architecture.md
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
| Manager | QwenPaw `:latest` | **未锁 digest**，有风险 |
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

### 4.4 当前状态（2026-12-05 复测：全部运行中）

Docker Desktop 已在运行，`python scripts/smoke.py` 全绿：

```text
[PASS] containers running: 8/8
[PASS] digest control.controller / control.dashboard / manager.manager / worker.worker
[PASS] workers present: 5/5
[PASS] workers healthy: 5 workers Running, no skillWarnings
[PASS] team: chipdeep-squad phase=Active
[WARN] manager default: ready=False welcomeSent=False (requireManagerReady=false in lock)
[PASS] dashboard: http://127.0.0.1:13000/ -> 200
[PASS] builtin skills: 19 deployed (declared 13)
[PASS] controller version: v1.2.9 embedded
```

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
   - `agt task create` 成功，但 Leader handoff 不总是投递；
   - 本次 TASK-0002/0003 都用 Leader token 手动 `agt task plan` 才跑起来；
   - Leader token 在 controller `/tmp/leader-token`，临时文件，重启会丢；
   - 需要在新工作台里把“创建 → 派发 → Leader 接单”固化成 smoke 测试。

2. **Manager `ready=false`、Dashboard `degraded=true`**
   - 上次运行态；不影响 Worker 执行，但影响 Dashboard 的技能/健康页面；
   - 需要查 Manager 健康检查、welcome、通知配置。

3. **Manager 镜像未锁 digest**
   - 使用 `agentteams-manager-qwenpaw:latest`；
   - 生产必须改为 digest，并记录到 `platform.lock.yaml`。

4. **技能源不持久**
   - controller `/root/worker-skills` 是手工复制的；
   - controller 重建后丢失；
   - 新工作台要把 skill 源纳入 `skills/src/`，启动时同步。

5. **GitHub MCP 未配置**
   - `github_pat` 当前 API 401；
   - Agent 不能自动开 PR/评论/读 Issue；
   - 需要新的 fine-grained PAT 或 GitHub App。

6. **Matrix 中文编码**
   - Manager/Worker 侧中文消息显示 Latin-1 mojibake；
   - ASCII 指令正常；
   - 平台侧问题，不是任务内容问题。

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

### P1：建立 AgentPlatform 工作台 —— 🟢 7/8 完成，仅差远端

| # | 项 | 状态 |
|:--|:--|:--|
| 1 | `git init` + 远端 | 🟡 已 `git init -b main` + 首个 commit `0fe7713`；**无远端、未 push**（远端地址/可见性待人类决定） |
| 2 | 建目录 | ✅ profiles/skills/prompts/policies/versions/scripts/evals/runbooks/observability/tasks/patches/docs |
| 3 | 迁 `chip-deep/docs/agent-squad/` 配置 | ✅ `profiles/chip-deep/{profile,team,human}.yaml` + `workers/*.yaml`（来源 commit `2892081`） |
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

1. ~~锁 Manager/DSH 镜像 digest~~ ✅ 已写入 `platform.lock.yaml` 并纳入 smoke 校验。
2. 固化“Manager/Leader 创建并派发任务”的 smoke：场景已写（`evals/smoke/S-001-squad-minimal-loop.md`），**尚未自动化**。
3. 配置 GitHub MCP（未动，缺 token/网关路由）。
4. 把 `test_path_authority.py` 接入 chip-deep CI（未动，属业务仓）。

### P3：接入 tradingagents

1. 先确定模式：纯代码仓 / 代码 + 服务 / 纯服务。
2. 建 `profiles/tradingagents/`。
3. 建独立 Team、Gateway Consumer、MinIO 前缀。
4. 如果是服务，暴露 MCP，不让 Worker 直连。
5. 角色增加 `quant-verifier`、`risk-reviewer`。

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

每完成一个阶段就更新 HANDOFF.md 第 4 节“当前状态”，
并在 HANDOFF.md 第 7 节把已完成项改成 ✅。
```

---

## 11. 待用户拍板的决策

1. `AgentPlatform` 远端地址：`git@github.com:zhangguanglai/agent-platform.git` 是否可用？（本 session 未创建远端，也未 commit）
2. 可见性：私有还是公开？
3. 是否现在做首次 commit（当前 17 个顶层条目全部未跟踪）？
4. Manager 运行时：继续 QwenPaw（`ready=false`、`:latest` 无 tag），还是切 DSH Manager？
5. tradingagents 集成模式：纯代码仓 / 代码+服务 / 纯服务？
6. 平台隔离级别：L1 共享 / L2 命名空间 / L3 实例隔离？
7. 是否把 `docs/agent-squad` 从 `chip-deep` 完全移出（现已由 `profiles/chip-deep/` 接管）？
8. 是否把 `.agent/tasks` 保留在业务仓（建议保留，便于 PR 审计）？
9. GitHub 访问方式：装 `gh` CLI，还是配 GitHub App + token 存 Higress？

---

## 12. 附录：关键文件清单

### 平台配置（已迁入本仓）

```text
D:\MyWorkspace\agent-platform\
  versions\platform.lock.yaml                 # 4 镜像 digest
  profiles\chip-deep\profile.yaml
  profiles\chip-deep\team.yaml
  profiles\chip-deep\human.yaml
  profiles\chip-deep\workers\{dev-lead,repo-analyst,python-dev,verifier,code-reviewer}.yaml
  build\chip-deep\agentteams.yaml             # 渲染产物（gitignored）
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
