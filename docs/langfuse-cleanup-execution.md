# Langfuse 数据清理执行记录

## 执行时间
2026-12-10 14:00:00 CST

## 执行操作

| 步骤 | 操作 | 影响行数 | 状态 |
|:---|:---|:---|:---|
| 1 | 软删除 chipdeep 项目所有 trace | 233 | ✅ 完成 |
| 2 | 软删除 tradingagents 项目所有 trace | 23 | ✅ 完成 |
| 3 | 验证无 active trace 残留 | 0 active | ✅ 确认 |

## 清理后数据状态

| 项目 | 总 Traces | Active | Deleted |
|:---|:---|:---|:---|
| chipdeep | 233 | 0 | 233 |
| tradingagents | 23 | 0 | 23 |

## 数据质量基线（清理后）

**基线时间**: 2026-12-10 14:00:00 CST

**质量要求**（新数据必须符合）:
1. **命名规范**: `<worker-name> / turn` 或 `<worker-name> / <task-id>`
2. **项目归属**: chipdeep Worker → chipdeep 项目，tradingagents Worker → tradingagents 项目
3. **必需属性**: `agentplatform.app`, `agentplatform.team`, `agentplatform.task_id`
4. **成本记录**: 所有 LLM observation 必须有 `total_cost > 0`
5. **Worker 覆盖**: 11/11 Worker 在 24h 周期内至少 1 条 trace

## 监控命令

```bash
python scripts/langfuse_audit.py --hours 24
```

## 回滚方案

如需恢复软删除的数据：
```sql
ALTER TABLE traces UPDATE is_deleted = 0 WHERE project_id = 'chipdeep';
ALTER TABLE traces UPDATE is_deleted = 0 WHERE project_id = 'cmxecwmpm0009nw07m2dk2w5a';
```

## 后续步骤

- [ ] 24小时后运行审计脚本验证新数据质量
- [ ] 确认 Worker 配置已更新（trace 命名、属性注入）
- [ ] 确认 Collector 路由正确（无跨项目泄露）
- [ ] 30天后评估是否硬删除释放存储
