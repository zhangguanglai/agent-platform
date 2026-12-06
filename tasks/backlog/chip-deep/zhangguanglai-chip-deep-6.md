# 需求：[intake-demo] 新增越权路径拒绝用例

- 来源：zhangguanglai/chip-deep#6 — https://github.com/zhangguanglai/chip-deep/issues/6
- 提出者：zhangguanglai
- 标签：agent:ready
- 进入时间：2026-12-06T02:54:00+00:00

## 背景与范围

## 背景

路径权限边界模块需要一条明确的「拒绝越权路径」用例，确保 data/ 与 %APPDATA% 注入被拒绝。

## 任务说明

请在仓库中新增 	ests/test_intake_demo.py（只读验证，不改业务逻辑），断言 _normalize('../../etc/passwd') 或等价越界路径会被拒绝。

## 验收

\python -m pytest tests/test_intake_demo.py -q
\
期望：1 passed。若仓库内无对应函数，请改为断言 	ests/test_path_authority.py 可被收集。

---
（本 issue 由 AgentPlatform intake 适配器演示创建，验证后会自动关闭。）

## 验收标准

\python -m pytest tests/test_intake_demo.py -q
\
期望：1 passed。若仓库内无对应函数，请改为断言 	ests/test_path_authority.py 可被收集。

---
（本 issue 由 AgentPlatform intake 适配器演示创建，验证后会自动关闭。）

## 边界

- 只写 `ai/<task-id>-<slug>` 分支，不直接改 `main`
- 不触碰 `data/`、`.env`、`*.db`、`*.sqlite`
- 一次改动 ≤ 400 行、≤ 3 个模块（`repo_bridge.py` 会硬拒）
- 结论必须附命令与原始输出、`executions[].id`
