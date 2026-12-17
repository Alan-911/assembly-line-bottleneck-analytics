-- 11 Reorder-point alert table (as of the last snapshot date).
-- Recommended reorder point uses OBSERVED demand and OBSERVED supplier lead times:
--   safety stock = z * sqrt( L * sd_d^2 + d^2 * sd_L^2 ),   z = 1.645 (95 % cycle service level)
--   ROP          = d * L + safety stock
-- d / sd_d   = mean / stddev of daily consumption over the last 30 days
-- L / sd_L   = mean / stddev of actual lead time of the supplier's received purchase orders
-- The current planner ROP is built on the QUOTED lead time, which is where stockouts come from.
WITH as_of AS (
    SELECT max(snapshot_date) AS d FROM component_inventory
),
demand AS (
    SELECT ci.component_id,
           avg(ci.consumed_qty)         AS d_mean,
           stddev_samp(ci.consumed_qty) AS d_sd
    FROM component_inventory ci, as_of
    WHERE ci.snapshot_date > as_of.d - 30
    GROUP BY ci.component_id
),
lead AS (
    SELECT supplier_id,
           avg(actual_lead_time_days)         AS lt_mean,
           stddev_samp(actual_lead_time_days) AS lt_sd
    FROM supplier_batches
    WHERE status = 'RECEIVED' AND NOT expedited AND batch_id NOT LIKE '%-000'
    GROUP BY supplier_id
),
latest AS (
    SELECT ci.*
    FROM component_inventory ci, as_of
    WHERE ci.snapshot_date = as_of.d
),
next_receipt AS (          -- earliest open PO, expected at order date + observed mean lead time (+1 day: lands next morning)
    SELECT sb.component_id,
           min(sb.order_date + CAST(round(l.lt_mean) AS INTEGER) + 1) AS expected_arrival
    FROM supplier_batches sb
    JOIN lead l ON l.supplier_id = sb.supplier_id
    WHERE sb.status = 'IN_TRANSIT'
    GROUP BY sb.component_id
),
calc AS (
    SELECT c.component_id,
           c.component_name,
           c.supplier_id,
           c.station_id,
           c.unit_cost_usd,
           lt.closing_on_hand                                        AS on_hand,
           lt.on_order_qty                                           AS on_order,
           lt.closing_on_hand + lt.on_order_qty                      AS inventory_position,
           d.d_mean                                                  AS daily_demand,
           d.d_sd                                                    AS daily_demand_sd,
           l.lt_mean,
           l.lt_sd,
           c.reorder_point                                           AS current_rop,
           1.645 * sqrt(l.lt_mean * d.d_sd * d.d_sd + d.d_mean * d.d_mean * l.lt_sd * l.lt_sd) AS safety_stock,
           lt.closing_on_hand / NULLIF(d.d_mean, 0)                 AS days_of_cover,
           nr.expected_arrival - (SELECT d FROM as_of)              AS days_to_next_receipt
    FROM components c
    JOIN latest lt ON lt.component_id = c.component_id
    JOIN demand d  ON d.component_id  = c.component_id
    JOIN lead l    ON l.supplier_id   = c.supplier_id
    LEFT JOIN next_receipt nr ON nr.component_id = c.component_id
)
SELECT calc.*,
       ceil(daily_demand * lt_mean + safety_stock)                          AS recommended_rop,
       ceil(daily_demand * lt_mean + safety_stock) - current_rop            AS rop_gap_units,
       (ceil(daily_demand * lt_mean + safety_stock) - current_rop) / daily_demand AS rop_gap_days,
       CASE
           WHEN days_to_next_receipt IS NOT NULL AND days_of_cover < days_to_next_receipt
               THEN 'CRITICAL: stockout before next receipt'
           WHEN days_to_next_receipt IS NULL AND days_of_cover < lt_mean
               THEN 'CRITICAL: no PO open, cover < lead time'
           WHEN inventory_position <= ceil(daily_demand * lt_mean + safety_stock)
               THEN 'REORDER NOW'
           WHEN inventory_position <= 1.25 * ceil(daily_demand * lt_mean + safety_stock)
               THEN 'WATCH'
           ELSE 'OK'
       END AS alert_status
FROM calc
ORDER BY CASE
           WHEN days_to_next_receipt IS NOT NULL AND days_of_cover < days_to_next_receipt THEN 1
           WHEN days_to_next_receipt IS NULL AND days_of_cover < lt_mean THEN 1
           WHEN inventory_position <= ceil(daily_demand * lt_mean + safety_stock) THEN 2
           WHEN inventory_position <= 1.25 * ceil(daily_demand * lt_mean + safety_stock) THEN 3
           ELSE 4 END,
         days_of_cover;
