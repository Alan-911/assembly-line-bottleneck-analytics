-- 09 Defect rate per supplier batch (lot genealogy).
-- For every batch: how many units consumed it, and how many of those failed a first inspection with a
-- defect code linked to that component (e.g. a low-torque failure for a motor batch).
-- The batch rate is compared with the component's overall rate; z uses the binomial standard error,
-- so small batches are not flagged on noise.  Flag: z >= 3 and at least 100 units.
WITH first_fail AS (
    SELECT q.unit_id, q.defect_code
    FROM quality_inspections q
    WHERE q.attempt_no = 1 AND q.result = 'FAIL'
),
batch_units AS (
    SELECT t.batch_id,
           t.component_id,
           count(DISTINCT t.unit_id) AS units,       -- a unit can fail at two stations: count it once
           sum(CASE WHEN d.linked_component_id = t.component_id THEN 1 ELSE 0 END) AS linked_defects
    FROM unit_component_trace t
    LEFT JOIN first_fail f   ON f.unit_id = t.unit_id
    LEFT JOIN defect_codes d ON d.defect_code = f.defect_code
    GROUP BY t.batch_id, t.component_id
),
with_baseline AS (
    SELECT b.*,
           1.0 * b.linked_defects / b.units                                                AS defect_rate,
           1.0 * SUM(b.linked_defects) OVER (PARTITION BY b.component_id)
               / SUM(b.units) OVER (PARTITION BY b.component_id)                          AS component_rate
    FROM batch_units b
)
SELECT w.batch_id,
       w.component_id,
       c.component_name,
       sb.supplier_id,
       sp.supplier_name,
       sb.received_date,
       sb.expedited,
       w.units,
       w.linked_defects,
       w.defect_rate,
       w.component_rate,
       w.defect_rate / NULLIF(w.component_rate, 0)                                         AS lift,
       (w.defect_rate - w.component_rate)
           / NULLIF(sqrt(w.component_rate * (1 - w.component_rate) / w.units), 0)          AS z_score,
       ((w.defect_rate - w.component_rate)
           / NULLIF(sqrt(w.component_rate * (1 - w.component_rate) / w.units), 0) >= 3
        AND w.units >= 100)                                                                AS flagged
FROM with_baseline w
JOIN supplier_batches sb ON sb.batch_id = w.batch_id
JOIN suppliers sp        ON sp.supplier_id = sb.supplier_id
JOIN components c        ON c.component_id = w.component_id
ORDER BY z_score DESC NULLS LAST;
