---
name: tradingagents-frontend
description: TradingAgents 前端（React + TypeScript + Vite）的改动方式、类型安全与验收命令。
---

# 前端工程规范

## 何时使用

任务涉及 `frontend/src/**`、`frontend/package.json` 时加载。

## 结构约定

- `frontend/src/pages/`：页面级组件（Analysis、ChipDeep、Dashboard、Portfolio、Reports、
  Settings、TrackingBoard 等），只做组合与路由。
- `frontend/src/components/`：可复用展示组件，不做数据请求。
- `frontend/src/hooks/`、`stores/`：数据获取与状态；单一来源，不重复拉取。
- `frontend/src/services/`：HTTP 调用与接口契约；与后端 `api/routers` 对齐。
- `frontend/src/types/`：接口类型；后端字段变更先改类型再改调用方。

## 实现规则

1. 对齐后端契约：新增/改字段时同步 `types` 与 `services`，并处理错误分支。
2. 展示与逻辑分离；组件不直接 fetch。
3. 不新增 `any`、`@ts-ignore`、`eslint-disable`；确需例外在 PR 说明原因。
4. 不做全文件格式化或无关重排；一个 PR 只解决一个任务。
5. 不提交 `node_modules/`、`dist/`、`.env`；依赖变更要说明必要性。

## 验收命令

```powershell
npm run lint
npx tsc --noEmit
```

容器内缺少 `node_modules` 时（先 B 后 A），把 diff 交回宿主复跑上述命令，
并在 result 里写明“未在容器内验证 + 宿主结果”。
