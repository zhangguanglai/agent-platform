# 需求：[AgentTask] TASK-0010 报告层回归：修复 wac=0 崩溃并清理不可达分支

- 来源：zhangguanglai/chip-deep#10 — https://github.com/zhangguanglai/chip-deep/issues/10
- 任务 ID：TASK-0010
- 提出者：zhangguanglai
- 标签：agent:ready, agent-task
- 进入时间：2026-12-08T09:10:45+00:00

## 目标

修复 `format_full_report()` 在 `D1_pattern="distribute"`、`weight_avg=0` 且 `peak_now_price>0` 时的 `UnboundLocalError`，清理不可达/互相覆盖分支，并用不依赖数据库的快照测试锁住核心卡片输出。

## 范围

允许：
- `chipdeep/apps/report.py`
- 新增 `tests/test_report_format.py`
- 新增 `tests/fixtures/report_*.txt`（如需快照）

非目标：
- 不改任何字段含义、星级、结构、止损/止盈规则；只修展示层崩溃与死代码。
- 不重构整份报告（拆分另立任务）。

## 验收标准

AC-1 `python tests/test_report_format.py -v` → 退出码 0；至少 6 个用例：5★、4★、0★、`distribute + wac=0 + peak>0`（崩溃回归）、`fracture=True`、`cgs_price_divergence=True`；另有空 dict `{}` 不抛异常。
AC-2 崩溃用例在修复前必须能复现 `UnboundLocalError`（PR 中贴出修复前 traceback），修复后输出完整报告。
AC-3 5★/4★/0★ 三组样本修复前后输出逐字一致（死分支不产生输出）；PR 中贴 diff 或双跑对比证据，证明只有不可达代码被删除。
AC-4 空 dict / 缺字段输入不抛 `KeyError`；缺失字段按 0/空串处理。
AC-5 测试不读 `data/`、不联网、不依赖 token；`python -m ruff check . --no-cache` → All checks passed；全部测试 OK。

## 风险与回滚

- 报告文本可能变化：以快照测试锁定；任何文案变化必须在 PR 说明。
- 回滚：revert 本 PR；报告生成回到旧实现（仍有崩溃风险）。

<details><summary>原始 issue 正文</summary>

### 任务 ID
TASK-0010

### 目标
修复 `format_full_report()` 在 `D1_pattern="distribute"`、`weight_avg=0` 且 `peak_now_price>0` 时的 `UnboundLocalError`，清理不可达/互相覆盖分支，并用不依赖数据库的快照测试锁住核心卡片输出。

### 背景与证据
- `chipdeep/apps/report.py:237` 的 `if wac_now:` 内、`:238` 才绑定 `price_now`；但 `:250-256` 的 `if peak_p:` 与 `:251` 的 `price_now` 在该 `if` 之外（缩进 8）。当 `pattern == "distribute"`、`wac_now=0` 且 `peak_p>0` 时，`price_now` 未绑定 → 整份报告生成失败。
- `report.py:333-334` 连续两个 `elif stars_int >= 5`，第二个不可达；`:374-382` 同一分支对 `core` / `scenario` 连续赋值，后写覆盖前写；`:379-382` 的 `elif stars_int >= 5` 在 `:370` 之后不可达，且 `scenario` 再被覆盖两次。
- `report.py` 456 行，`format_full_report()` 378 行、约 60 个 if/elif，当前零测试；`test_golden` 在无数据/无 token 时 skip，CI 不覆盖报告层。
- 这是用户唯一直接看到的产物：报告崩溃等于产品不可用。

### 范围
允许：
- `chipdeep/apps/report.py`
- 新增 `tests/test_report_format.py`
- 新增 `tests/fixtures/report_*.txt`（如需快照）

非目标：
- 不改任何字段含义、星级、结构、止损/止盈规则；只修展示层崩溃与死代码。
- 不重构整份报告（拆分另立任务）。

### 验收标准
AC-1 `python tests/test_report_format.py -v` → 退出码 0；至少 6 个用例：5★、4★、0★、`distribute + wac=0 + peak>0`（崩溃回归）、`fracture=True`、`cgs_price_divergence=True`；另有空 dict `{}` 不抛异常。
AC-2 崩溃用例在修复前必须能复现 `UnboundLocalError`（PR 中贴出修复前 traceback），修复后输出完整报告。
AC-3 5★/4★/0★ 三组样本修复前后输出逐字一致（死分支不产生输出）；PR 中贴 diff 或双跑对比证据，证明只有不可达代码被删除。
AC-4 空 dict / 缺字段输入不抛 `KeyError`；缺失字段按 0/空串处理。
AC-5 测试不读 `data/`、不联网、不依赖 token；`python -m ruff check . --no-cache` → All checks passed；全部测试 OK。

### 风险与回滚
- 报告文本可能变化：以快照测试锁定；任何文案变化必须在 PR 说明。
- 回滚：revert 本 PR；报告生成回到旧实现（仍有崩溃风险）。

### 门禁确认
- [x] 不涉及数据文件 / 数据库变更
- [x] 不涉及信号规则 / 冻结结论
- [x] 不需要 Agent 合并或发布

> 硬约束：不改 `base_stars()` / 信号结论 / 历史结论；不新增因子或字段；不读写 `data/`；不提交 `.env`、`*.db`、令牌；只改 `ai/**` 分支；不合并 PR、不打 tag、不触发 `cd.yml`；测试不依赖网络与真实 Tushare 凭据；Python >=3.12；`ruff check .` 与全部测试通过。

</details>

## 边界

- 只写 `ai/task-0010-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
