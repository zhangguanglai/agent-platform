---
name: tradingagents-research
description: TradingAgents 研究流水线（LangGraph 节点、数据源适配、提示词、chip-deep 集成）的改动方式与可复现要求。
---

# 研究流水线规范

## 何时使用

改动 `tradingagents/graph/**`、`tradingagents/dataflows/**`、`tradingagents/prompts/**`、
`tradingagents/llm_clients/**`、`tradingagents/chip_deep/**` 时加载。

## 结构认知

- `graph/`：`setup`（初始化）→ `data_collector`（取数）→ `signal_processing`（信号）
  → `reflection` / `propagation`（反思与传播）→ `conditional_logic`（分支）→ `trading_graph`（编排）。
- `dataflows/`：数据源适配（alpha_vantage 系列、yfinance、trade_calendar、stockstats 等），
  依赖 `akshare`/`tushare`/`baostock`/`yfinance`；`interface.py` 是入口。
- `prompts/` 与 `llm_clients/`：提示词与模型调用；模型版本变化会影响结论。
- `chip_deep/`：对 chip-deep 分析结果的集成层，不修改 chip-deep 仓库。

## 实现规则

1. 数据源改动必须给出回退顺序与降级路径；单一数据源失败不能整条流水线中断。
2. 所有数据相关测试使用离线 fixture（`tests/fixtures` 或 monkeypatch），不联网。
3. 结果必须可复现：在 result 里记录数据源、股票代码、日期区间、参数、模型与版本。
4. 缓存键必须包含：数据源、代码、日期、参数；缓存失效策略写明。
5. 提示词/结论相关改动：不改阈值、权重、评级口径，除非任务明确授权；
   改了要写清改动前后差异、影响范围、验证方式。

## 验收命令

```powershell
pytest tests/ -q
```

只跑相关子集时，在 result 写明文件与原因；涉及结论的改动必须给出对照说明。
