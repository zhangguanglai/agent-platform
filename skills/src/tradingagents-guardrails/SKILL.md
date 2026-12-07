---
name: tradingagents-guardrails
description: TradingAgents 的硬约束、数据安全与研究口径边界；实现、评审、验证前先过一遍。
---

# TradingAgents 硬约束

## 何时使用

实现、评审、验证前都要加载。发现冲突时停止并升级，不要自行放宽。

## 绝对禁止

- 未经任务明确授权，修改研究结论口径、回测阈值、因子权重、评级规则。
- 修改 `data/`、提交 `*.db`、`.env`、token、密钥；提交 `frontend/node_modules/` 或 `dist/`。
- 实盘交易、资金划转、下单接口调用；生产数据变更。
- 用删测试、关 lint、加 `any`/`@ts-ignore`、扩大 skip 的方式让门禁变绿。
- 自动合并 PR、自动发布。
- 在容器里发起真实行情抓取（akshare/tushare/yfinance 网络调用）。

## 必须遵守

- 只改任务列出的文件；新增文件在 result 说明理由。
- 一个节点只改一层：backend（`api/**`、`scheduler/**`、`migrations/**`）、
  research（`tradingagents/**`）、frontend（`frontend/src/**`）。
- 行为变更必须有测试；研究相关改动必须写清数据源、日期、参数。
- 新增异常处理必须显式、可观测；禁止新增 `except Exception: pass`。
- 只进 `ai/**` 分支；人类保留 G6 合并与 G7 发布。

## 快速检查

```powershell
git diff --name-only origin/main...HEAD
git status --short
ruff check .
pytest tests/ -q
```

## 输出

在 `result.md` / `review.md` / `test-report.md` 中逐条写“通过 / 违反 / 不适用”，并附证据。
