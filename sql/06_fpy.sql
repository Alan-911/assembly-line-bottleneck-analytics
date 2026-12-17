-- 06 First-Pass Yield (FPY) from several angles.
-- ROW_NUMBER picks each unit's first inspection at each station (ordered by time, so it does not
-- rely on attempt_no being correct). A unit is "first pass" only if it passed every inspection on the
-- first try. Rolled throughput yield (RTY) = product of station first-pass yields = exp(sum(ln(y))).
WITH numbered AS (
    SELECT q.*,
           ROW_NUMBER() OVER (PARTITION BY q.unit_id, q.station_id ORDER BY q.inspection_ts, q.attempt_no) AS rn
    FROM quality_inspections q
),
first_attempt AS (
    SELECT n.unit_id, n.station_id, n.result, l.shift, l.operator_id
    FROM numbered n
    JOIN assembly_logs l ON l.unit_id = n.unit_id AND l.station_id = n.station_id
    WHERE n.rn = 1
),
unit_fp AS (
    SELECT f.unit_id,
           u.release_shift,
           u.product_variant,
           bool_and(f.result = 'PASS') AS first_pass
    FROM first_attempt f
    JOIN units u ON u.unit_id = f.unit_id
    GROUP BY f.unit_id, u.release_shift, u.product_variant
),
station_yield AS (
    SELECT station_id, count(*) AS n, avg(CASE WHEN result = 'PASS' THEN 1.0 ELSE 0.0 END) AS fpy
    FROM first_attempt
    GROUP BY station_id
)
SELECT 'Overall (unit)' AS dimension, 'All units' AS member, count(*) AS n,
       avg(CASE WHEN first_pass THEN 1.0 ELSE 0.0 END) AS fpy
FROM unit_fp
UNION ALL
SELECT 'Rolled throughput yield', 'Product of S3 x S7 x S8', min(n), exp(sum(ln(fpy)))
FROM station_yield
UNION ALL
SELECT 'Inspection station', station_id, n, fpy
FROM station_yield
UNION ALL
SELECT 'Shift (work inspected)', shift, count(*), avg(CASE WHEN result = 'PASS' THEN 1.0 ELSE 0.0 END)
FROM first_attempt
GROUP BY shift
UNION ALL
SELECT 'Release shift (unit)', release_shift, count(*), avg(CASE WHEN first_pass THEN 1.0 ELSE 0.0 END)
FROM unit_fp
GROUP BY release_shift
UNION ALL
SELECT 'Product variant (unit)', product_variant, count(*), avg(CASE WHEN first_pass THEN 1.0 ELSE 0.0 END)
FROM unit_fp
GROUP BY product_variant
ORDER BY dimension, member;
