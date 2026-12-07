# 接入 TradingAgents（第二个业务应用）

- 状态：规划（2026-12-07）
- 关联：[ADR-0003 多仓模型](../adr/0003-multi-repo-app-model.md)、issue
  [#30](https://github.com/zhangguanglai/agent-platform/issues/30) –
  [#36](https://github.com/zhangguanglai/agent-platform/issues/36)
- 本文只写「怎么接、按什么顺序、怎么验收」；平台当前进度见 [`HANDOFF.md`](../../HANDOFF.md)。

## 1. 现状盘点（2026-12-07 实读）

| 项 | 事实 |
|:--|:--|
| 宿主路径 | `D:\MyWorkspace\TradingAgents-AShare` |
| 远端 | `https://github.com/zhangguanglai/trading_agents.git`（另有 upstream `KylinMountain/TradingAgents-AShare`） |
| 规模 | 448 个文件、15.6 MB（`.venv` **309.7 MB**、`data/` 4.3 MB、`frontend/node_modules/` 存在，三者都必须排除） |
| 当前分支 | 已清理：`main` @ `1002913`，`git status` 干净（原 WIP 已 stash 备份，见下） |
| 后端 | Python ≥3.10、`pyproject.toml`（tradingagents 0.5.0）、FastAPI + LangGraph + langchain + akshare/tushare |
| 前端 | `frontend/`，React + TypeScript（`tradingagents-dashboard`），脚本 dev/build/lint/preview |
| 测试 | `tests/` 下 pytest；宿主实跑 `python -m pytest --collect-only -q` → **170 tests collected**（pytest 9.0.2 / Python 3.12.1） |
| CI | `.github/workflows/ci-checks.yml`、`docker-publish.yml` |
| 仓内约定 | 没有 `AGENTS.md` / `CLAUDE.md`，需要平台侧补 guardrails 技能 |

### 1.1 已定决策（2026-12-07）

| 决策 | 结论 | 影响 |
|:--|:--|:--|
| 前端是否拆仓 | **不拆**：保持单仓，`frontend/` 作为目录随 `backend` 仓一起同步 | `repos[]` 只写一条 `backend`（`role: primary`）；P4「多仓演练」本轮不做，留作将来 |
| 工作树 | **接入前清理**：已 stash 全部 WIP（`pre-onboarding WIP 20261207-140013`），从干净 `main` 开始 | 补丁与文件清单备份在 `agent-platform/.tmp/ta-wip-20261207-140013.{patch,status}`；恢复用 `git stash pop` |
| token | **已授权**：PAT 具备 `trading_agents` 的 `contents:write` + `pull_requests:write` | #33 可直接开 PR；首次使用仍要验证（PR 是否落到正确仓） |

> 网络注意：本机 `git fetch` 到 github.com:443 时通时断（`ls-remote` 成功、`fetch` 多次 Connection reset）。
> 当前 `main` 停在 `1002913`，远端已知头是 `6ddfbcf`。接入 P3 前必须重试 fetch 并快进，
> 否则同步的是一个落后版本。


## 2. 与平台模型的映射

| 平台概念 | TradingAgents 取值 |
|:--|:--|
| `appId` | `tradingagents` |
| Team | `trading-squad` |
| Matrix Space | 同名 `trading-squad`（一个应用一个 Space） |
| Consumer / MinIO 前缀 | `trading-squad` / `trading-squad/`（与 chip-deep 的 `chipdeep-squad` 同一套规则） |
| Worker（**6 个**，2026-12-07 定） | `ta-lead`（Leader）、`ta-backend-dev`、`ta-research-dev`、`ta-frontend-dev`、`ta-verifier`、`ta-code-reviewer` |
| repos[] | **单仓**：一条 `tradingagents`（`role: primary`，容器内 `./tradingagents`），`frontend/` 作为目录随它同步；若将来前端独立成仓，再加 `web`（`role: secondary`） |
| 技能 | 6 个：`tradingagents-{guardrails,backend,research,frontend,verification,review}`（guardrails 与 `chipdeep-guardrails` **语义相反**，不能复用） |
| eval | `S-002`：只读汇报 HEAD + 最近 3 条提交 + pytest 收集数 |
| 依赖 | **先 B 后 A**：容器内缺 Python/前端依赖，先用宿主 bridge 验证；随后把依赖打进 Worker 镜像 |

| Worker | 职责边界 | 主要原因 |
|:--|:--|:--|
| `ta-lead` | 接单、分层拆 DAG、派发、汇总验收 | 前后端/研究三层的拆解与验收口径必须由 Leader 统一 |
| `ta-backend-dev` | `api/**`、`scheduler/**`、`migrations/**` | 接口契约、迁移、调度幂等需要专门角色 |
| `ta-research-dev` | `tradingagents/**`（graph / dataflows / prompts / llm_clients / chip_deep） | 研究结论可复现是 TA 的独有风险，不能和接口改动混在一起评审 |
| `ta-frontend-dev` | `frontend/src/**` | React/TS 门禁（lint + tsc）与后端完全不同 |
| `ta-verifier` | 只读，跑全量门禁 | 独立复跑，区分通过/失败/未验证 |
| `ta-code-reviewer` | 只读 diff | 同时看契约、可复现与类型安全，不合并 |

为什么不是照抄 chip-deep 的 5 人：chip-deep 只有 Python 单栈且产出是「工程改动」；
TA 是双栈 + 研究流水线，`ta-research-dev` 与 `ta-frontend-dev` 必须独立，否则「谁改结论、谁验结论」
会被同一个 Worker 同时承担。

## 3. guardrails 的差异（不能照抄 chip-deep）

| 维度 | chip-deep | tradingagents |
|:--|:--|:--|
| 信号/结论 | **禁止修改**（冻结） | **研究结论就是产出**，允许改，但必须可复现 |
| 数据 | `data/` 禁入仓 | `data/`、`*.parquet`、`*.db` 禁入仓（回测数据不入 PR） |
| 资金/实盘 | 不涉及 | **禁止**触碰实盘下单、资金划转、密钥相关代码 |
| 前端 | 无 | `frontend/` 允许改；`node_modules/`、`dist/` 排除 |
| 发布 | 不自动发布 | 不自动发布；镜像由业务仓 CI 构建 |

技能 `tradingagents-guardrails` 的硬约束（写死在 SKILL.md 里）：

1. 不写实盘交易、资金划转、券商密钥相关代码；遇到这类需求直接 BLOCKED 上报。
2. 不把 `data/`、`*.parquet`、`*.db`、`.env` 提交进仓。
3. 研究结论必须带可复现命令（数据源、日期区间、参数），否则视为未完成。
4. 只写 `ai/**` 分支，不合并、不发布。
5. 前端改动必须能 `npm run build`（无网时在宿主验证，容器内不强制）。

## 4. 分阶段计划

### P0 规划（已完成，本 PR）

- ADR-0003、本文、issues #30–#36。
- 不改任何脚本。

### P1 平台多仓底座（#31 → #32 → #34 → #33）

顺序有依赖：

1. `render.py` 先支持 `repos[]`（其余脚本都从它取配置）。
2. `repo_sync.py` 支持 `--app` 多仓。
3. `intake.py` 支持 `repo:<id>` 路由。
4. `repo_bridge.py` 支持 `--repo id`。

每步都要过：`render --check`、`selftest`、`smoke --offline`。

### P2 接入与只读验证（#35 → #36）

1. 写 `profiles/tradingagents/`（5 Worker + team + human + repos）。
2. 写 `skills/src/tradingagents-guardrails/`，`build_skills.py` 重建 dist。
3. `render --check` → `agt apply` → 5 Worker Running、`skillWarnings` 空。
4. 跑 S-002 只读用例，验证「一条命令 → 主任务 completed → 有证据」。

### P3 写路径（首个 ai/** PR）

- 用一个真实小任务（例如给 `tests/` 补一个失败路径用例）走完整闭环：
  issue → backlog → Manager 建任务 → Worker 在 `./tradingagents` 改 → `repo_bridge` 抽 patch →
  PR 到 `trading_agents` → CI → 人工合并。
- 验收：PR 里只有该仓的改动，且没有 `data/`、`.venv/` 污染。

### P4 多仓演练（本轮不做）

- 决策已定：前端不拆仓，本轮只做单仓。`repos[]` 的跨仓能力由 #31–#33 实现并保留，
  待出现第二个真实仓（部署仓或独立前端仓）时再演练「一个任务一个仓 + `dependsOn` 跨仓串联」。

## 5. 验收清单

| 阶段 | 命令 / 观察 | 通过标准 |
|:--|:--|:--|
| P1 | `python scripts/render.py --check` | 0 error；chip-deep 回归不变 |
| P1 | `python scripts/selftest.py` | 全绿，且新增反证用例覆盖 `repos[]` |
| P2 | `python scripts/smoke.py --offline` | 0 error |
| P2 | `agt get workers --team trading-squad` | 5 个 Running、无 skillWarnings |
| P2 | `python scripts/smoke_task.py --app tradingagents --case s002 --apply` | `main=completed`、证据 JSON 含 HEAD 与收集数 |
| P3 | `repo_bridge --app tradingagents --repo backend --apply --pr` | PR 只含目标仓改动，CI 绿 |

## 6. 前置条件与风险

| 风险 | 影响 | 处理 |
|:--|:--|:--|
| 工作树脏（docs 改动 + `.trae/`） | `repo_sync` 会把未提交改动带进容器 | 接入前要求 `git status` 干净或明确指定分支 |
| `.venv` 309.7 MB | 同步变成分钟级、撑爆沙箱配额 | `syncExcludes` 默认排除（#32） |
| 无外网 | 容器内 `pip install` 失败（平台已用 `/opt/pylibs` 本机包解决） | 测试走 `PYTHONPATH=/opt/pylibs` |
| 前端无 `node_modules` | `npm run build` 在容器内不可用 | 前端验证放宿主；容器内只做静态检查 |
| guardrails 语义相反 | 直接复用 chip-deep 技能会禁掉 TA 的核心工作 | 单独技能（#35） |
| 数据文件误入 PR | 仓体积爆炸、敏感数据外泄 | `repo_bridge` 守卫 + 技能硬约束 |

## 7. 不做什么

- 不为 TA 单独 fork 平台脚本（多仓能力是通用的，见 ADR-0003）。
- 不在 `versions/platform.lock.yaml` 里记录业务仓版本。
- 不允许一个任务跨仓提交；跨仓用 DAG。
- 不自动合并、不自动发布（与 chip-deep 一致）。
