---
name: tradingagents-backend
description: TradingAgents 后端（FastAPI 路由/服务、SQLAlchemy 迁移、调度任务）的改动方式与验收命令。
---

# 后端工程规范

## 何时使用

任务涉及 `api/routers/**`、`api/services/**`、`scheduler/**`、`migrations/**`、
`pyproject.toml` 时加载。

## 结构约定

- `api/routers/*.py`：只做参数校验、鉴权、调用 service、返回响应；不写业务分支。
- `api/services/**`：业务逻辑与数据访问；跨 router 复用的逻辑放这里。
- `migrations/`：结构变更必须新增迁移（含回滚路径），不手改历史迁移。
- `scheduler/main.py`：任务必须幂等，重复执行不产生重复记录。
- 错误响应保持统一结构；不要吞异常后返回 200。

## 实现规则

1. 先对齐契约：请求字段、响应字段、状态码；前端节点依赖它。
2. 改数据库：迁移 + 索引/约束 + 回滚说明；禁止 `DROP` 生产表。
3. 改调度：加锁/幂等键；日志写清任务 id、时间窗、结果。
4. 新增接口必须有测试；测试用 `tests/` 下的 fixture，不连真实数据源。
5. 不引入新依赖，除非任务明确要求并更新 `pyproject.toml` + lock。

## 验收命令

```powershell
ruff check .
pytest tests/ -q
```

只跑与改动相关的测试子集时，在 result 里写明文件与原因。
