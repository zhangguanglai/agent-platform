# 分支保护与交付约束

> 适用于所有接入本平台的业务仓。平台侧不直接改业务数据；所有变更走 Git + CI + PR。
> 配套：`policies/permissions.yaml`（机器可读）、`policies/approval-matrix.md`（审批口径）。

## 1. 分支规则

| 分支 | 谁能写 | 进入条件 | 离开方式 |
|:--|:--|:--|:--|
| `main` | 仅人类 | — | 只能由 PR 合并进入 |
| `ai/<task-id>-<slug>` | Agent（Worker/Leader） | 任务已过 G2 方案门 | 合并（人类）或关闭 PR 后删除 |
| `hotfix/<slug>` | 仅人类 | 生产事故 | 人类合并 |

- Agent 分支命名必须匹配 `ai/<task-id>-<slug>`，任务 ID 形如 `task-0003`。
  校验：`profile.yaml` 的 `spec.repo.branchPattern`，`scripts/render.py` 会拒绝不含 `ai/` 的 pattern。
- 一个任务一个分支、一个 Draft PR。禁止在 Agent 分支上累积多个不相关任务。
- 禁止 force-push 到 `main`；`ai/**` 上允许 rebase，但 rebase 后必须重录证据哈希。

## 2. `main` 保护（GitHub 侧必须配置）

- 要求 PR，禁止直接 push（包括管理员，除非事故流程）。
- 要求状态检查通过：本仓 `.github/workflows/validate.yml` + 业务仓自身 CI。
- 要求 1 名人类批准；Agent 的 approve 不计入。
- 禁止 force-push、禁止删除分支。
- 合并方式：squash 或 merge commit 由业务仓定，平台不干预。

## 3. PR 契约

PR 描述必须包含五段，缺一段视为未就绪：

```text
1. 任务：TASK-0004 + 任务目录链接
2. 验收：AC-1..N 的命令与预期（不是"已测试"）
3. 变更：文件数、+/- 行数、涉及模块
4. 风险：冻结逻辑/数据/依赖影响面
5. 回滚：关闭 PR + 删除分支，或回退到 <commit>
```

- 必须是 **Draft** 创建；转 Ready 只能由人类操作。
- CI 红不进评审；CI 绿才请求评审。
- 单 PR 上限：400 行或 3 个模块，超出先拆分任务。

## 4. 禁止事项（不问即拒）

- 直接 push `main`、跳过 CI、关闭门禁、注释掉测试来"通过"。
- 修改 `data/`、`.env`、`*.db`、生产部署脚本、密钥。
- 改冻结信号逻辑或数据管道语义（见业务仓 `AGENTS.md` 冻结声明）。
- 引入未经批准的新依赖（需人类在 PR 里明确同意）。
- 自动合并、自动发布、自动改生产数据。

## 5. 验证命令

```powershell
# 本仓
python scripts/render.py --check
python scripts/build_skills.py --check
python scripts/smoke.py --offline

# 连平台
python scripts/smoke.py
```

CI 与本文件的一致性以 `.github/workflows/validate.yml` 为准；改门禁必须同时改这里。
