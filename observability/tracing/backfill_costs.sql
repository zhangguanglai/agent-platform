-- 历史成本回填（一次性）：Langfuse 只在摄入时算成本，补登记模型不回溯。
-- 2026-12-09 用它把 1784 条 deepseek-flash GENERATION（约 $3.02）补进 cost_details。
--
-- 前提：先跑 ensure_models.py 登记模型，否则新写入的数据仍然没有成本。
-- 价格 = 官方峰价（USD / token）：input 3e-7、input_cached_tokens 6e-9、output 1.2e-6。
-- 幂等：只处理「没有成本」或「没有 total 键」的 GENERATION；重复执行无副作用。
-- 执行：
--   Get-Content observability/tracing/backfill_costs.sql -Raw |
--     docker exec -i agentteams-tracing-clickhouse-1 clickhouse-client --multiquery

ALTER TABLE default.observations
UPDATE
  cost_details = map(
    'input', toDecimal128(toFloat64(usage_details['input']) * 3e-7, 12),
    'input_cached_tokens', toDecimal128(toFloat64(usage_details['input_cached_tokens']) * 6e-9, 12),
    'output', toDecimal128(toFloat64(usage_details['output']) * 1.2e-6, 12),
    'total', toDecimal128(
      toFloat64(usage_details['input']) * 3e-7 +
      toFloat64(usage_details['input_cached_tokens']) * 6e-9 +
      toFloat64(usage_details['output']) * 1.2e-6, 12)
  ),
  total_cost = toDecimal128(
    toFloat64(usage_details['input']) * 3e-7 +
    toFloat64(usage_details['input_cached_tokens']) * 6e-9 +
    toFloat64(usage_details['output']) * 1.2e-6, 12)
WHERE type = 'GENERATION' AND notEmpty(usage_details)
  AND (empty(cost_details) OR NOT has(cost_details, 'total'))
SETTINGS mutations_sync = 2;

-- v4 读模型：total_cost 是 cost_details['total'] 的 ALIAS，必须一起补，否则 trace 详情页仍显示 0。
ALTER TABLE default.events_full
UPDATE
  cost_details = map(
    'input', toDecimal128(toFloat64(usage_details['input']) * 3e-7, 12),
    'input_cached_tokens', toDecimal128(toFloat64(usage_details['input_cached_tokens']) * 6e-9, 12),
    'output', toDecimal128(toFloat64(usage_details['output']) * 1.2e-6, 12),
    'total', toDecimal128(
      toFloat64(usage_details['input']) * 3e-7 +
      toFloat64(usage_details['input_cached_tokens']) * 6e-9 +
      toFloat64(usage_details['output']) * 1.2e-6, 12)
  )
WHERE type = 'GENERATION' AND notEmpty(usage_details)
  AND (empty(cost_details) OR NOT has(cost_details, 'total'))
SETTINGS mutations_sync = 2;

-- 校验（unpriced 应为「没有 usage 的行」数，total 应大于 0）：
-- SELECT countIf(empty(cost_details)) AS unpriced, count() AS gens,
--        round(toFloat64(sum(total_cost)), 4) AS usd
-- FROM default.observations WHERE type = 'GENERATION';
