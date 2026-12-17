-- 10 Supplier lead-time reliability: quoted vs actual, slip, lateness, expedites.
-- LAG gives the days between consecutive purchase orders of the same component (order cadence).
WITH po AS (
    SELECT sb.*,
           sb.order_date - LAG(sb.order_date) OVER (PARTITION BY sb.component_id ORDER BY sb.order_date) AS days_since_prev_order
    FROM supplier_batches sb
    WHERE NOT sb.expedited
      AND sb.batch_id NOT LIKE '%-000'          -- opening stock, not a real purchase order
)
SELECT s.supplier_id,
       s.supplier_name,
       s.country,
       s.quoted_lead_time_days,
       count(*)                                                                             AS purchase_orders,
       count(po.actual_lead_time_days)                                                      AS received_orders,
       avg(po.actual_lead_time_days)                                                        AS mean_actual_lt_days,
       stddev_samp(po.actual_lead_time_days)                                                AS sd_actual_lt_days,
       percentile_cont(0.9) WITHIN GROUP (ORDER BY po.actual_lead_time_days)                AS p90_actual_lt_days,
       avg(po.actual_lead_time_days - po.quoted_lead_time_days)                             AS mean_slip_days,
       avg(CASE WHEN po.actual_lead_time_days > po.quoted_lead_time_days THEN 1.0
                WHEN po.actual_lead_time_days IS NOT NULL THEN 0.0 END)                     AS late_rate,
       avg(po.days_since_prev_order)                                                        AS mean_order_interval_days,
       (SELECT count(*) FROM supplier_batches x WHERE x.supplier_id = s.supplier_id AND x.expedited) AS expedites
FROM suppliers s
JOIN po ON po.supplier_id = s.supplier_id
GROUP BY s.supplier_id, s.supplier_name, s.country, s.quoted_lead_time_days
ORDER BY mean_slip_days DESC;
