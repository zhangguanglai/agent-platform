# ADR-0003：一个应用、多个代码仓

- 状态：提议（2026-12-07）
- 决策人：平台负责人
- 相关 issue：[#30](https://github.com/zhangguanglai/agent-platform/issues/30)（本 ADR 的载体）、
  [#31](https://github.com/zhangguanglai/agent-platform/issues/31) 起的一组改造

## 背景

第一版平台按「一个应用 = 一个代码仓」设计：

- `profiles/chip-deep/profile.yaml` 只有 `spec.repo`（`url` + `localPath` + `branchPattern`）；
- `scripts/repo_sync.py` 的默认仓是 `D:\MyWorkspace\chip-deep` 与 `/workspace/chip-deep`；
- `scripts/repo_bridge.py` 把 `DEFAULT_HOST_REPO` / `DEFAULT_WORKER_REPO` 写死；
- `scripts/intake.py` 读死 `profiles/chip-deep/profile.yaml`、死写 `zhangguanglai/chip-deep`；
- `scripts/smoke_task.py` 的标题与请求文本写死 chip-deep。

第二个应用 TradingAgents 有后端（`trading_agents`）+ 前端（`frontend/`，将来很可能独立成仓），
一旦拆仓，上面的假设全部失效。需要在不违反「一个应用一个 Team」的前提下支持多仓。

## 决策

### 1. 应用仍是一个整体，仓只是它的组件

一个应用（`appId`）继续对应：

- 一个 Team（`team.<name>`）
- 一个 Gateway Consumer（`tenancy.consumer`）
- 一个 MinIO 前缀
- 一个 Matrix Space
- 一组 Worker（共享同一套 skills / prompts / guardrails）

**不按仓拆 Team。** 仓是任务级属性，不是组织级边界。

### 2. `spec.repos[]` 描述仓清单

```yaml
spec:
  # 单仓应用可继续只写 spec.repo；render 会把它归一成 repos[0]
  repos:
    - id: backend                 # 任务 spec 里的 repo 标识，短、稳定
      role: primary               # primary | secondary | infra
      url: https://github.com/zhangguanglai/trading_agents.git
      localPath: D:\MyWorkspace\TradingAgents-AShare
      defaultBranch: main
      branchPattern: "ai/<task-id>-<slug>"
      syncExcludes:               # 覆盖默认排除表
        - data/
        - "*.parquet"
        - .venv/
        - frontend/node_modules/
      guardrails:                 # 覆盖 app 级默认值，按需写
        maxModulesPerTask: 3
        maxDiffLinesPerTask: 400
      testCommand: "PYTHONPATH=/opt/pylibs python -m pytest -q"
    - id: web
      role: secondary
      url: https://github.com/zhangguanglai/trading_agents_web.git
      localPath: D:\MyWorkspace\TradingAgents-Web
      defaultBranch: main
      branchPattern: "ai/<task-id>-<slug>"
      syncExcludes: ["node_modules/", "dist/"]
```

字段规则：

| 字段 | 必填 | 说明 |
|:--|:--|:--|
| `id` | 是 | 应用内唯一，正则 `^[a-z][a-z0-9-]{1,30}$`；任务的 `spec.repo` 引用它 |
| `role` | 是 | `primary`（默认目标）/ `secondary` / `infra`（部署、脚本、监控） |
| `url` | 是 | GitHub 远端，`repo_bridge` 开 PR 的目标 |
| `localPath` | 是 | 宿主路径，`repo_sync` 的来源；CI 无此路径时 render 降级为 warn |
| `defaultBranch` | 是 | 默认 `main`；`ai/**` 分支从它切出 |
| `branchPattern` | 是 | 必须含 `ai/`，沿用 `policies/branch-protection.md` |
| `syncExcludes` | 否 | 默认 `.git/`、`.venv/`、`node_modules/`、`data/`、`logs/`、`*.parquet`、`*.db` |
| `guardrails` | 否 | 覆盖 app 级 `maxModulesPerTask` / `maxDiffLinesPerTask` / `forbiddenPaths` |
| `testCommand` | 否 | 该仓的验收命令，写进任务 spec 的 acceptance |

### 3. 一个任务只改一个仓

- 任务 spec 增加必填行 `repo: <id>`（缺省取 `role: primary`）。
- `repo_sync` 把**每个仓**同步到 `/workspace/<basename>` 与执行沙箱 `./<basename>`；
  `.repo-sync/<name>.head` 按仓名分开记录。
- `repo_bridge` 只从任务指定的仓抽 patch、只向该仓开 PR。
- 跨仓改动 = 多个任务 + `dependsOn` 串成 DAG，**不做跨仓原子提交**（业务仓自治，一个 PR 一个仓）。

### 4. 业务仓不进平台版本锁

`versions/platform.lock.yaml` 只锁四个镜像与平台补丁；业务仓的版本由业务仓自己的 tag 表达。
理由：平台升级与业务升级的节奏、责任人、回滚方式都不同，混在一个锁里会让 `N-1` 回滚语义失效。

### 5. issue 路由：`repo:<id>` 标签

- `intake.py` 的 app 由 `--app` 或标签 `app:<appId>` 决定（去掉 chip-deep 硬编码）。
- 仓由标签 `repo:<id>` 决定，缺省 `primary`；生成的 spec 写 `repo: <id>`。
- 标签不存在时不猜：直接报错并提示可用 id（`intake.py --list-repos`）。

## 影响面

| 脚本 | 改动 | issue |
|:--|:--|:--|
| `scripts/render.py` | 校验 `repos[]`；把仓清单注入 Worker `identity`（与 `runConstraints` 同机制） | #31 |
| `scripts/repo_sync.py` | `--app` 多仓同步；per-repo 排除表与 head 标记 | #32 |
| `scripts/repo_bridge.py` | `--app/--repo id`；去硬编码；仓级守卫；`--dry-run` 文件清单 | #33 |
| `scripts/intake.py` | app/repo 标签路由；spec 增 `repo:` | #34 |
| `scripts/smoke_task.py` / `smoke.py` | `--app` / `--case`；S-001、S-002 用例表 | #36 |
| `profiles/<app>/` | 新应用写 `repos[]`；单仓应用零改动 | #35 |
| `skills/src/*` | 新应用需要自己的 guardrails（语义可能相反，不能复用） | #35 |

## 迁移

1. **Phase 1（兼容）**：`render.py` 接受 `spec.repo` 并归一成 `repos[0]`；chip-deep 不动。
2. **Phase 2（脚本）**：`repo_sync` / `repo_bridge` / `intake` / `smoke_task` 支持多仓（#31–#34）。
3. **Phase 3（迁移）**：chip-deep 的 `spec.repo` 改写成 `repos[]`（仅一条），验证回归。
4. **Phase 4（接入）**：tradingagents 按 `repos[]` 接入（#35、#36），跑 S-002。

## 备选方案（否决）

| 方案 | 否决理由 |
|:--|:--|
| 每仓一个 Team | 违反「一个应用一个 Team」硬约束；Operator、Consumer、Space 全部翻倍 |
| 每仓一组 Worker | 资源翻倍；Leader 无法跨仓审查；且任务本来就只改一个仓，拆 Worker 没有收益 |
| 单仓 + submodule 聚合 | 业务仓自治与权限边界不同；submodule 会让 PR 跨仓引用变得隐晦 |
| 任务里直接写宿主路径 | 路径无法在容器内表达；会让 profile 失去「声明式」的意义 |

## 后果

- 收益：第二个及后续应用可接入而不复制脚本；任务与仓的对应关系可审计；guardrails 可按仓细化。
- 成本：`render` / `intake` / `smoke` 各加一层参数；任务 spec 多一行必填；文档要同步（本 ADR、
  `docs/architecture.md`、`docs/planning/tradingagents-onboarding.md`）。
- 风险：多仓同步的耗时（大仓 + `.venv`）会在 `repo_sync` 暴露，需靠排除表控制。
