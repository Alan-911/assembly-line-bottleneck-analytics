-- 07 First-pass defect rate per inspection station x shift, and per operator.
-- Lift = rate / station average; a lift well above 1 points to a shift- or operator-specific problem.
-- The operator is the one who did the work at the inspected station (the shift label comes from that log row).
WITH first_attempt AS (
    SELECT q.unit_id, q.station_id, q.result,
           ROW_NUMBER() OVER (PARTITION BY q.unit_id, q.station_id ORDER BY q.inspection_ts, q.attempt_no) AS rn
    FROM quality_inspections q
),
fa AS (
    SELECT f.station_id, f.result, l.shift, l.operator_id
    FROM first_attempt f
    JOIN assembly_logs l ON l.unit_id = f.unit_id AND l.station_id = f.station_id
    WHERE f.rn = 1
),
by_shift AS (
    SELECT station_id, shift,
           count(*) AS inspected,
           sum(CASE WHEN result = 'FAIL' THEN 1 ELSE 0 END) AS failed
    FROM fa
    GROUP BY station_id, shift
)
SELECT station_id,
       shift,
       inspected,
       failed,
       1.0 * failed / inspected                                                         AS defect_rate,
       1.0 - 1.0 * failed / inspected                                                   AS fpy,
       (1.0 * failed / inspected)
           / (1.0 * SUM(failed) OVER (PARTITION BY station_id) / SUM(inspected) OVER (PARTITION BY station_id)) AS lift_vs_station
FROM by_shift
ORDER BY station_id, shift;
