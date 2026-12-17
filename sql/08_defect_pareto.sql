-- 08 Pareto of first-attempt defect causes, with the shift split.
-- Running percentage via SUM() OVER (ORDER BY count DESC); class A = the "vital few" that make up
-- the first 80 % of defects.
WITH fails AS (
    SELECT q.defect_code, l.shift
    FROM quality_inspections q
    JOIN assembly_logs l ON l.unit_id = q.unit_id AND l.station_id = q.station_id
    WHERE q.attempt_no = 1 AND q.result = 'FAIL'
),
counts AS (
    SELECT d.defect_code,
           d.description,
           d.category,
           d.detected_at_station,
           count(*)                                    AS defects,
           count(*) FILTER (WHERE f.shift = 'A')       AS shift_a,
           count(*) FILTER (WHERE f.shift = 'B')       AS shift_b,
           count(*) FILTER (WHERE f.shift = 'C')       AS shift_c
    FROM fails f
    JOIN defect_codes d ON d.defect_code = f.defect_code
    GROUP BY d.defect_code, d.description, d.category, d.detected_at_station
),
pareto AS (
    SELECT counts.*,
           ROW_NUMBER() OVER (ORDER BY defects DESC, defect_code)                    AS pareto_rank,
           1.0 * defects / SUM(defects) OVER ()                                     AS pct,
           1.0 * SUM(defects) OVER (ORDER BY defects DESC, defect_code ROWS UNBOUNDED PRECEDING)
               / SUM(defects) OVER ()                                               AS cumulative_pct
    FROM counts
)
SELECT pareto.*,
       CASE WHEN cumulative_pct - pct < 0.80 THEN 'A (vital few)'
            WHEN cumulative_pct - pct < 0.95 THEN 'B'
            ELSE 'C' END AS pareto_class
FROM pareto
ORDER BY pareto_rank;
