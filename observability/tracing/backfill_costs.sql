-- 历史成本回填（人民币口径，单位 CNY）
--
-- 背景：Langfuse 只在摄入时按「模型定义」计价，且不支持按时间段定价；模型没登记的那段历史
-- 成本恒为 0。这里用 DeepSeek 官方价格（https://api-docs.deepseek.com/zh-cn/quick_start/pricing/）
-- 逐行回填：
--   deepseek-flash  输入(缓存未命中) 峰 2 / 谷 1 元/1M；输入(缓存命中) 峰 0.04 / 谷 0.02；
--                   输出 峰 8 / 谷 4 元/1M
--   峰时 = 北京时间周一至周五 09:00-12:00、14:00-18:00（不含法定节假日）
--
-- 幂等：可重复执行，结果覆盖为同一数值；只处理有 usage_details 的 GENERATION。
-- 注意：events_full 的 total_cost 是 cost_details['total'] 的 ALIAS，改 cost_details 即可。
-- 用法：
--   docker exec -i agentteams-tracing-clickhouse-1 clickhouse-client --multiquery < observability/tracing/backfill_costs.sql

ALTER TABLE default.observations
UPDATE
    cost_details = map(
        'input',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000002, 0.000001),
        'input_cached_tokens',
            toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.00000004, 0.00000002),
        'output',
            toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000008, 0.000004),
        'total',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000002, 0.000001)
          + toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.00000004, 0.00000002)
          + toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000008, 0.000004)
    ),
    total_cost = toFloat64(usage_details['input']) * if(
            toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
            AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                 OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
            0.000002, 0.000001)
      + toFloat64(usage_details['input_cached_tokens']) * if(
            toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
            AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                 OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
            0.00000004, 0.00000002)
      + toFloat64(usage_details['output']) * if(
            toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
            AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                 OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
            0.000008, 0.000004)
WHERE type = 'GENERATION'
  AND notEmpty(usage_details)
SETTINGS mutations_sync = 2;

ALTER TABLE default.events_full
UPDATE
    cost_details = map(
        'input',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000002, 0.000001),
        'input_cached_tokens',
            toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.00000004, 0.00000002),
        'output',
            toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000008, 0.000004),
        'total',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000002, 0.000001)
          + toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.00000004, 0.00000002)
          + toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                0.000008, 0.000004)
    )
WHERE type = 'GENERATION'
  AND notEmpty(usage_details)
SETTINGS mutations_sync = 2;

-- 校验：应为 0（有 usage 却没成本）；总成本单位是人民币元
-- SELECT countIf(empty(cost_details) AND notEmpty(usage_details)) AS unpriced,
--        round(sum(total_cost), 2) AS cny
-- FROM default.observations WHERE type = 'GENERATION';
