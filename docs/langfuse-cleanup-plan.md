# Langfuse 数据清理方案

## 执行日期
2026-12-10

## 当前数据质量基线（清理前）

| 项目 | 总 Traces | 未命名 | 跨项目 | Probe | 日期范围 | 总成本 |
|:---|:---|:---|:---|:---|:---|:---|
| chipdeep | 217 | 94 (43%) | 28 | 2 | 2025-12-06 ~ 2026-12-10 | $2.25 |
| tradingagents | 15 | 3 (20%) | 0 | 0 | 2026-12-08 ~ 2026-12-10 | $0.33 |

**跨项目 trace 成本**: $0.36（28 条 tradingagents trace 误记到 chipdeep）

---

## 清理决策

**推荐方案**: 软删除（`is_deleted=1`）所有历史数据，保留基础设施。

**理由**:
1. 当前为开发环境，历史趋势价值低于数据准确性
2. 软删除可恢复（vs 硬删除）
3. 建立明确的数据质量基线，新数据从 2026-12-10 起必须符合规范
4. 避免跨项目污染导致的错误成本归因

---

## 清理范围

### Phase 1: 立即执行（软删除）

| 目标 | 条件 | 预估数量 | 操作 |
|:---|:---|:---|:---|
| chipdeep 项目全部历史 trace | `project_id='chipdeep'` | 217 | `is_deleted=1` |
| tradingagents 项目全部历史 trace | `project_id='cmxecwmpm0009nw07m2dk2w5a'` | 15 | `is_deleted=1` |

**注意**: 软删除仅标记 `traces.is_deleted=1`，observations 数据仍保留但不可见于 UI/API。

### Phase 2: 验证新数据质量（24小时后）

运行审计脚本验证：
- 0 条跨项目 trace
- 0 条未命名 trace（或 <5%）
- 11/11 Worker 有 trace
- 所有 trace 有 `agentplatform.task_id`

### Phase 3: 可选硬删除（30天后）

如果新数据质量稳定，可执行硬删除释放存储：
```sql
-- 从 ClickHouse 硬删除（不可恢复）
ALTER TABLE traces DELETE WHERE is_deleted = 1;
ALTER TABLE observations DELETE WHERE trace_id IN (SELECT id FROM traces WHERE is_deleted = 1);
```

---

## 执行脚本

```sql
-- 1. 软删除 chipdeep 项目所有 trace
ALTER TABLE traces UPDATE is_deleted = 1 WHERE project_id = 'chipdeep';

-- 2. 软删除 tradingagents 项目所有 trace
ALTER TABLE traces UPDATE is_deleted = 1 WHERE project_id = 'cmxecwmpm0009nw07m2dk2w5a';
```

---

## 数据质量基线（清理后）

**基线时间**: 2026-12-10 12:00:00 CST

**质量要求**（新数据必须符合）:
1. **命名规范**: `<worker-name> / turn` 或 `<worker-name> / <task-id>`
2. **项目归属**: chipdeep Worker → chipdeep 项目，tradingagents Worker → tradingagents 项目
3. **必需属性**: `agentplatform.app`, `agentplatform.team`, `agentplatform.task_id`
4. **成本记录**: 所有 LLM observation 必须有 `total_cost > 0`
5. **Worker 覆盖**: 11/11 Worker 在 24h 周期内至少 1 条 trace

**监控方式**:
```bash
python scripts/langfuse_audit.py --hours 24
```

---

## 回滚方案

如需恢复软删除的数据：
```sql
ALTER TABLE traces UPDATE is_deleted = 0 WHERE project_id = 'chipdeep';
ALTER TABLE traces UPDATE is_deleted = 0 WHERE project_id = 'cmxecwmpm0009nw07m2dk2w5a';
```

---

## 后续优化（已创建 Issue）

- #67: trace 命名规范化与任务级聚合
- #69: 增加 scores/datasets 质量信号
- #72: 增加 logs/metrics 与 SLO 告警
