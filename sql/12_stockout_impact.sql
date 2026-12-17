-- 12 Stockout impact per component: stockout days, shortage hours, expedites, and the line downtime
-- logged at the consuming station.
WITH inv AS (
    SELECT component_id,
           sum(CASE WHEN stockout_flag THEN 1 ELSE 0 END) AS stockout_days,
           sum(shortage_minutes) / 60.0                   AS shortage_h,
           avg(closing_on_hand)                           AS avg_on_hand
    FROM component_inventory
    GROUP BY component_id
),
exp AS (
    SELECT component_id, count(*) AS expedites
    FROM supplier_batches
    WHERE expedited
    GROUP BY component_id
)
SELECT c.component_id,
       c.component_name,
       c.supplier_id,
       s.supplier_name,
       c.station_id,
       inv.stockout_days,
       inv.shortage_h,
       coalesce(exp.expedites, 0)                                 AS expedites,
       inv.avg_on_hand,
       inv.avg_on_hand * c.unit_cost_usd                          AS avg_inventory_value_usd,
       inv.shortage_h / SUM(inv.shortage_h) OVER ()               AS share_of_shortage
FROM components c
JOIN suppliers s ON s.supplier_id = c.supplier_id
JOIN inv         ON inv.component_id = c.component_id
LEFT JOIN exp    ON exp.component_id = c.component_id
ORDER BY inv.shortage_h DESC;
