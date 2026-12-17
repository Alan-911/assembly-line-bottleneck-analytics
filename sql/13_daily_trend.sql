-- 13 Daily trend: units completed, flow time, unit FPY and line-stop hours, with 7-day rolling averages.
WITH completed AS (
    SELECT CAST(completed_ts AS DATE) AS day,
           count(*) AS units_completed,
           avg(EXTRACT(EPOCH FROM (completed_ts - release_ts)) / 3600.0) AS mean_flow_time_h
    FROM units
    GROUP BY CAST(completed_ts AS DATE)
),
first_pass AS (
    SELECT CAST(u.completed_ts AS DATE) AS day,
           avg(CASE WHEN NOT EXISTS (
                   SELECT 1 FROM quality_inspections q
                   WHERE q.unit_id = u.unit_id AND q.attempt_no = 1 AND q.result = 'FAIL')
               THEN 1.0 ELSE 0.0 END) AS unit_fpy
    FROM units u
    GROUP BY CAST(u.completed_ts AS DATE)
),
stops AS (
    SELECT CAST(start_ts AS DATE) AS day,
           sum(CASE WHEN downtime_reason = 'EQUIPMENT_FAULT'   THEN downtime_sec ELSE 0 END) / 3600.0 AS fault_h,
           sum(CASE WHEN downtime_reason = 'MATERIAL_SHORTAGE' THEN downtime_sec ELSE 0 END) / 3600.0 AS shortage_h
    FROM assembly_logs
    GROUP BY CAST(start_ts AS DATE)
)
SELECT c.day,
       c.units_completed,
       avg(c.units_completed) OVER w7            AS units_completed_7d,
       c.mean_flow_time_h,
       avg(c.mean_flow_time_h) OVER w7           AS flow_time_7d_h,
       f.unit_fpy,
       avg(f.unit_fpy) OVER w7                   AS unit_fpy_7d,
       coalesce(s.fault_h, 0)                    AS fault_h,
       coalesce(s.shortage_h, 0)                 AS shortage_h
FROM completed c
JOIN first_pass f  ON f.day = c.day
LEFT JOIN stops s  ON s.day = c.day
WINDOW w7 AS (ORDER BY c.day ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
ORDER BY c.day;
