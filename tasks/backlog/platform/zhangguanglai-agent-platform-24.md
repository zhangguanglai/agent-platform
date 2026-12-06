# 需求：repo: 让配置仓自身也能被 repo_sync 播种

- 来源：zhangguanglai/agent-platform#24 — https://github.com/zhangguanglai/agent-platform/issues/24
- 任务 ID：（未指定，需在 issue 里用 TASK-xxxx 补齐）
- 提出者：zhangguanglai
- 标签：agent-task, agent:ready, agent:local
- 进入时间：2026-12-06T12:06:14+00:00

## 目标

（未填写）

## 范围

（未填写）

## 验收标准

- AC-1：`repo_sync.py --repo D:\MyWorkspace\agent-platform --exec <exec>` 在沙箱内可见本仓，`git log -1` 正常。
- AC-2：`repo_bridge.py --host-repo D:\MyWorkspace\agent-platform --pr` 能开出指向本仓的 PR。
- AC-3：平台的 `render.py --check` / `smoke.py --offline` 在沙箱内也能跑（Python + PyYAML）。
- AC-4：文档写明「平台仓迭代同样走 Issues → backlog → 任务 → PR」。

## 风险与回滚

（未填写）

<details><summary>原始 issue 正文</summary>

## 目标

目前 `repo_sync.py` 只面向业务仓（chip-deep）。平台自身的迭代（本文档、脚本、profiles）只能由人
在宿主编写。希望小队也能改平台仓：沙箱里能看到 agent-platform，产出 diff 后由 `repo_bridge.py`
交回 GitHub PR。

## 范围

- `scripts/repo_sync.py`：`--repo` 支持任意路径；新增 `--name platform` 别名与 `DEFAULT_EXCLUDES`
  对 `build/`、`.tmp/`、`backups/` 的排除。
- `scripts/repo_bridge.py`：`--host-repo` 支持 `D:\MyWorkspace\agent-platform`，PR 目标仓改为
  `zhangguanglai/agent-platform`（当前写死 chip-deep）。
- `profiles/platform/profile.yaml`（新）：最小 profile（team `platform-squad`、2 个 Worker）或复用
  `chipdeep-squad` 只加一个 `repo` 字段；二选一需要在实现时定。

## 验收标准

- AC-1：`repo_sync.py --repo D:\MyWorkspace\agent-platform --exec <exec>` 在沙箱内可见本仓，`git log -1` 正常。
- AC-2：`repo_bridge.py --host-repo D:\MyWorkspace\agent-platform --pr` 能开出指向本仓的 PR。
- AC-3：平台的 `render.py --check` / `smoke.py --offline` 在沙箱内也能跑（Python + PyYAML）。
- AC-4：文档写明「平台仓迭代同样走 Issues → backlog → 任务 → PR」。

## 风险与回滚

平台仓含生产配置；必须沿用 `repo_bridge` 的 400 行/3 文件上限与 `main` 保护。回滚：删除新 profile，
并把 `repo_bridge` 的默认仓改回 chip-deep。

</details>

## 边界

- 只写 `ai/<task-id>-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
