---
name: tradingagents-verification
description: TradingAgents 的验证矩阵与证据格式；独立复跑门禁，明确区分通过/失败/未验证。
---

# 验证规范

## 何时使用

验证任务、评审任务前加载；也用于 Leader 判断 evidence 是否合格。

## 门禁矩阵

| 层 | 命令 | 通过标准 |
|:--|:--|:--|
| 后端 | `ruff check .` | 0 error；warning 要说明是否既有 |
| 后端 | `pytest tests/ -q` | 全绿；有 skip 时逐条判断理由 |
| 前端 | `npm run lint` | 0 error |
| 前端 | `npx tsc --noEmit` | 0 error |
| 安全 | `git diff --name-only origin/main...HEAD` | 不含 `data/`、`*.db`、`.env`、`node_modules/` |

## 证据格式

每条验收写四元组：

```text
命令：pytest tests/test_api_analyze.py -q
退出码：0
关键输出：12 passed in 3.41s
结论：PASS
```

缺命令原文或退出码的验收，按“未验证”处理，不能按“通过”。

## 依赖受限时（先 B 后 A）

TA 的 Python 依赖（langchain/langgraph/pandas 等）与前端依赖尚未装进 Worker 镜像。
容器内跑不了门禁时：

1. 在 result 里写“未验证 + 具体原因（缺哪个模块/依赖）”；
2. 走宿主 bridge：`python scripts/repo_bridge.py --apply --exec <execution-id> --scope repo`
   把 diff 落回宿主仓库；
3. 在宿主用项目 venv 跑：`python -m pytest tests/ -q`、`cd frontend; npm run lint; npx tsc --noEmit`；
4. 把宿主命令与输出贴回 evidence。

不把“跑不了”写成“通过”。
