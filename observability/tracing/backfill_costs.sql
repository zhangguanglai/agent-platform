-- 历史成本回填（美元口径，单位 USD，与 Langfuse UI 的 $ 一致）
--
-- 背景：Langfuse 只在摄入时按「模型定义」计价，且不支持按时间段定价；模型没登记的那段历史
-- 成本恒为 0。这里用 DeepSeek 官方美元价（https://api-docs.deepseek.com/quick_start/pricing/）
-- 逐行回填（$ / 1M tokens，峰价）：
--   deepseek-flash    input 0.30  input_cached_tokens 0.006  output 1.20
--   deepseek-v4-pro   input 1.32  input_cached_tokens 0.044  output 3.96
-- 谷价 = 峰价 × 0.5；峰时 = 北京时间周一至周五 09:00-12:00、14:00-18:00（不含法定节假日）。
-- 逐行按 provided_model_name 选价目、按 start_time 判峰谷，所以人民币历史也要整体重跑一遍。
--
-- 幂等：可重复执行，结果覆盖为同一数值；只处理有 usage_details 的 GENERATION。
-- 注意：events_full 的 total_cost 是 cost_details['total'] 的 ALIAS，两处都要写。
-- 用法：
--   docker exec -i agentteams-tracing-clickhouse-1 clickhouse-client --multiquery < observability/tracing/backfill_costs.sql
-- 校验（应为 0 / 约 2 美元）：
--   SELECT countIf(empty(cost_details) AND notEmpty(usage_details)), round(sum(total_cost),2)
--   FROM default.observations WHERE type = 'GENERATION';

ALTER TABLE default.observations
UPDATE
    cost_details = map(
        'input',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000132, 0.00000030),
        'input_cached_tokens',
            toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.000000044, 0.000000006),
        'output',
            toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000396, 0.00000120),
        'total',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000132, 0.00000030)
          + toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.000000044, 0.000000006)
          + toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000396, 0.00000120)
    ),
    total_cost =
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000132, 0.00000030)
          + toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.000000044, 0.000000006)
          + toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000396, 0.00000120)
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
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000132, 0.00000030),
        'input_cached_tokens',
            toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.000000044, 0.000000006),
        'output',
            toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000396, 0.00000120),
        'total',
            toFloat64(usage_details['input']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000132, 0.00000030)
          + toFloat64(usage_details['input_cached_tokens']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.000000044, 0.000000006)
          + toFloat64(usage_details['output']) * if(
                toDayOfWeek(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 1 AND 5
                AND (toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 9 AND 11
                     OR toHour(toTimeZone(start_time, 'Asia/Shanghai')) BETWEEN 14 AND 17),
                1, 0.5)
            * if(provided_model_name LIKE '%pro%', 0.00000396, 0.00000120)
    )
WHERE type = 'GENERATION'
  AND notEmpty(usage_details)
SETTINGS mutations_sync = 2;
