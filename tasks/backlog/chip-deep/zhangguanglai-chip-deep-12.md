# 需求：[AgentTask] TASK-0005 部署脚本幂等、互斥与可验证回滚

- 来源：zhangguanglai/chip-deep#12 — https://github.com/zhangguanglai/chip-deep/issues/12
- 任务 ID：TASK-0005
- 提出者：zhangguanglai
- 标签：agent:ready, agent-task
- 进入时间：2026-12-08T09:10:45+00:00

## 目标

让 `scripts/deploy.sh` 具备幂等、并发互斥、可验证回滚；Agent 只改脚本、测试与 runbook，不执行任何生产部署。

## 范围

允许：
- `scripts/deploy.sh`
- 新增 `tests/test_deploy_script.py`
- `docs/agent-squad/runbook.md`（仅部署/回滚演练章节）

非目标：
- 不触发 `.github/workflows/cd.yml`；不 SSH；不启动/停止任何容器；不改 `docker-compose.yml` 的镜像来源（若必须改，先在该 issue 评论说明并等待人类确认）。

## 验收标准

AC-1 `bash -n scripts/deploy.sh` → 0。
AC-2 `python tests/test_deploy_script.py -v` → OK；静态断言至少覆盖：`set -euo pipefail`、`flock` 锁、回滚使用显式旧镜像引用（tag 或 digest）、回滚后再次健康检查、回滚失败退出非 0、`--dry-run` 分支存在。
AC-3 `bash scripts/deploy.sh --dry-run` 在无 docker 环境打印完整计划并退出 0；测试用 PATH stub 证明未调用 `git` / `docker`（无 bash 的 Windows 环境 skip，并说明）。
AC-4 runbook 增加“回滚演练”步骤：在测试 VM 用上一版镜像启动 → `health_check --post-deploy` → 记录证据 → 恢复新版本；本任务不执行演练。
AC-5 `python -m ruff check . --no-cache` → All checks passed；全部测试 OK。

## 风险与回滚

- 生产脚本：任何语义变化都可能影响部署；PR 必须由人类逐行 review，合并后由人类在测试 VM 先演练。
- 回滚：revert 本 PR，并使用旧脚本；不在本任务中执行生产回滚。

<details><summary>原始 issue 正文</summary>

### 任务 ID
TASK-0005

### 目标
让 `scripts/deploy.sh` 具备幂等、并发互斥、可验证回滚；Agent 只改脚本、测试与 runbook，不执行任何生产部署。

### 背景与证据
- `scripts/deploy.sh:4` 只有 `set -uo pipefail`，没有 `-e`；`:13` 的 `git reset --hard origin/main` 会丢弃 VM 本地改动；全程无部署锁，两次 CD 可并发。
- 失败回滚在 `:24` 与 `:36-39`：`docker tag "$PREV_IMAGE" chipdeep:latest` + `docker compose up -d chipdeep`，但 compose 的 `build`/`image` 配置可能再次把 `latest` 覆盖成新镜像；回滚后没有健康检查，回滚失败也静默。
- 无 `--dry-run`，无法在 CI 或本地验证计划；无 shell 测试。
- CD 在 `push main` 时自动触发，脚本错误会直接放大为生产事故；Agent 只能改脚本，不能执行。

### 范围
允许：
- `scripts/deploy.sh`
- 新增 `tests/test_deploy_script.py`
- `docs/agent-squad/runbook.md`（仅部署/回滚演练章节）

非目标：
- 不触发 `.github/workflows/cd.yml`；不 SSH；不启动/停止任何容器；不改 `docker-compose.yml` 的镜像来源（若必须改，先在该 issue 评论说明并等待人类确认）。

### 验收标准
AC-1 `bash -n scripts/deploy.sh` → 0。
AC-2 `python tests/test_deploy_script.py -v` → OK；静态断言至少覆盖：`set -euo pipefail`、`flock` 锁、回滚使用显式旧镜像引用（tag 或 digest）、回滚后再次健康检查、回滚失败退出非 0、`--dry-run` 分支存在。
AC-3 `bash scripts/deploy.sh --dry-run` 在无 docker 环境打印完整计划并退出 0；测试用 PATH stub 证明未调用 `git` / `docker`（无 bash 的 Windows 环境 skip，并说明）。
AC-4 runbook 增加“回滚演练”步骤：在测试 VM 用上一版镜像启动 → `health_check --post-deploy` → 记录证据 → 恢复新版本；本任务不执行演练。
AC-5 `python -m ruff check . --no-cache` → All checks passed；全部测试 OK。

### 风险与回滚
- 生产脚本：任何语义变化都可能影响部署；PR 必须由人类逐行 review，合并后由人类在测试 VM 先演练。
- 回滚：revert 本 PR，并使用旧脚本；不在本任务中执行生产回滚。

### 门禁确认
- [x] 不涉及数据文件 / 数据库变更
- [x] 不涉及信号规则 / 冻结结论
- [x] 不需要 Agent 合并或发布

> 硬约束：不改 `base_stars()` / 信号结论 / 历史结论；不新增因子或字段；不读写 `data/`；不提交 `.env`、`*.db`、令牌；只改 `ai/**` 分支；不合并 PR、不打 tag、不触发 `cd.yml`；测试不依赖网络与真实 Tushare 凭据；Python >=3.12；`ruff check .` 与全部测试通过。

</details>

## 边界

- 只写 `ai/task-0005-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
