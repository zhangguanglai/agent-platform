# 需求：[AgentTask] 清理 intraday.py 的静默异常并补失败路径测试

- 来源：zhangguanglai/chip-deep#7 — https://github.com/zhangguanglai/chip-deep/issues/7
- 提出者：zhangguanglai
- 标签：agent:ready, agent-task
- 进入时间：2026-12-06T04:19:25+00:00

## 背景与范围

### 任务 ID

TASK-0004

### 目标

把 `chipdeep/apps/intraday.py` 里 5 处 `except Exception` 的**静默降级**改成可区分、可观测的降级，并用测试锁住失败路径：数据源不可用时输出要明确标注「哪些字段是默认值」，而不是看起来正常的数字。

### 范围

- 修改：`chipdeep/apps/intraday.py`（只动异常分支与降级标记，不动计算逻辑与阈值）
- 修改：`tests/test_intraday_static.py`（如新增断言需要）
- 新增：`tests/test_intraday_failure_paths.py`
- 非目标：不改 `analyze()`、不改信号规则/阈值、不引入新依赖、不碰 `data/`

当前 5 处静默降级（行号为阅读时位置，可能偏移）：

| 位置 | 现状 | 问题 |
|:--|:--|:--|
| L61 | `except Exception: chips_ready = False` | Tushare 鉴权/网络/积分失败 与「今日筹码未就绪」不可区分，会误导为 T-1 推演 |
| L120 | `except Exception: pass`（换手率） | 静默用 `5.0` 默认值，输出看起来正常 |
| L129 | `except Exception: pass`（胜率/加权均价） | 静默沿用 T-1 值 |
| L140 | `except Exception: pass`（资金流） | 静默 `mf_net=0.0`，导致「价涨但主力净流出」类告警永远不会触发 |
| L223 | `except Exception: pass`（fused_signal） | 静默缺字段，下游读取时才暴露 |

### 验收标准

AC-1 `python -m pytest tests/test_intraday_static.py -q` → 9 passed（现有静态契约不得回归）

AC-2 新增失败路径测试：mock `pro.cyq_chips` 抛 `RuntimeError`，断言 `analyze_intraday(...)` 走 estimated 分支且结果里能读到降级来源（例如 `r["data_quality"]["chips"] == "unavailable"` 或等价字段），并断言异常本身未被吞掉到无法区分（测试需能区分「异常」与「空数据」两种情形）

AC-3 mock `daily_basic` / `cyq_perf` / `moneyflow` 各自抛异常，断言结果中标注了被降级的字段（例如 `r["degraded"] == ["turnover", "winner_rate", "moneyflow"]` 全量顺序无关），且 `turnover` 仍回退到默认值

AC-4 `grep -n "except Exception: pass" chipdeep/apps/intraday.py` 无输出（每个 except 至少在 debug 级留一条结构化痕迹或设置降级标记）

AC-5 `python -m ruff check . --select F821 --no-cache` → 0 error

AC-6 单 PR 改动 ≤ 400 行、≤ 3 个模块；提交信息里给出上述命令与真实输出

### 风险与回滚

- 风险：下游可能按位置/数量消费 `alerts` 列表；本次只新增字段（`data_quality` / `degraded`），不删除、不改既有字段语义
- 风险：`except Exception` 收窄时可能把真实错误也一起抛出；要求测试覆盖「异常 → 降级继续」与「不可恢复 → 明确失败」两类
- 回滚：revert 单个 PR 即可回到当前行为

### 门禁确认

- [X] 不涉及交易文件/数据库表
- [X] 不涉及信号规则/阈值变更
- [X] 不需要 Agent 合并或发布

## 验收标准

AC-1 `python -m pytest tests/test_intraday_static.py -q` → 9 passed（现有静态契约不得回归）

AC-2 新增失败路径测试：mock `pro.cyq_chips` 抛 `RuntimeError`，断言 `analyze_intraday(...)` 走 estimated 分支且结果里能读到降级来源（例如 `r["data_quality"]["chips"] == "unavailable"` 或等价字段），并断言异常本身未被吞掉到无法区分（测试需能区分「异常」与「空数据」两种情形）

AC-3 mock `daily_basic` / `cyq_perf` / `moneyflow` 各自抛异常，断言结果中标注了被降级的字段（例如 `r["degraded"] == ["turnover", "winner_rate", "moneyflow"]` 全量顺序无关），且 `turnover` 仍回退到默认值

AC-4 `grep -n "except Exception: pass" chipdeep/apps/intraday.py` 无输出（每个 except 至少在 debug 级留一条结构化痕迹或设置降级标记）

AC-5 `python -m ruff check . --select F821 --no-cache` → 0 error

AC-6 单 PR 改动 ≤ 400 行、≤ 3 个模块；提交信息里给出上述命令与真实输出

## 边界

- 只写 `ai/<task-id>-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
