# sandbox: 把任务沙箱播种做成 S-001 的前置步骤

## 目标

让 `scripts/smoke_task.py` 在派发前自动启动 `scripts/watch_task_sandbox.py`，任务结束时停掉它，
使 S-001 一条命令即可跑通「派发 → 沙箱有仓库 → 节点完成」，不再依赖人工开两个终端。

## 范围

- `scripts/smoke_task.py`：新增 `--seed-repo`（默认开）与 `--seed-pytest`，派发前后台起 watchdog，
  终态或超时后终止并汇总播种记录。
- `scripts/watch_task_sandbox.py`：支持 `--json-log <path>`，把每次播种写进证据文件。
- `runbooks/cicd.md` §3.4 与 `docs/architecture.md` §4.1 补一句「沙箱由 watchdog 播种」。

## 验收标准

- AC-1：`python scripts/smoke_task.py --apply` 在全新执行目录上能自动播种（日志含 `new sandbox`）。
- AC-2：任务结束后 watchdog 被终止（无残留 python 进程）。
- AC-3：`evals/results/S-001-*.json` 里含 `seeded` 字段，记录播种过的 exec id。
- AC-4：`render.py --check`、`smoke.py --offline` 全绿。

## 风险与回滚

watchdog 在后台运行，若异常退出会漏播种；用 `--max-seconds` 兜底，失败时按 runbook 手工播种。
回滚：`git revert` 对应提交。
