-- 03 X-bar control chart of station cycle time, hourly subgroups.
-- Phase I limits come from the first 14 days; every later hour is judged against them.
--   UCL/LCL = X-double-bar +/- 3 * S-bar / (c4 * sqrt(n)),  c4 ~= 4(n-1) / (4n-3)
-- Western Electric rule 1: a point outside the 3-sigma limits.
-- Western Electric rule 4 (run rule): 8 consecutive subgroups on the same side of the centre line.
WITH sub AS (
    SELECT station_id,
           date_trunc('hour', start_ts)     AS hour_ts,
           count(*)                         AS n,
           avg(cycle_time_sec)              AS xbar,
           stddev_samp(cycle_time_sec)      AS s
    FROM assembly_logs
    GROUP BY station_id, date_trunc('hour', start_ts)
    HAVING count(*) >= 5
),
baseline AS (
    SELECT station_id,
           avg(xbar) AS center,
           avg(s)    AS sbar
    FROM sub
    WHERE hour_ts < (SELECT min(hour_ts) FROM sub) + INTERVAL '14 days'
    GROUP BY station_id
),
limits AS (
    SELECT sub.station_id,
           sub.hour_ts,
           sub.n,
           sub.xbar,
           sub.s,
           b.center,
           b.sbar / ((4.0 * (sub.n - 1)) / (4.0 * sub.n - 3)) / sqrt(sub.n) AS sigma_xbar
    FROM sub
    JOIN baseline b ON b.station_id = sub.station_id
),
flags AS (
    SELECT limits.*,
           center + 3 * sigma_xbar AS ucl,
           center - 3 * sigma_xbar AS lcl,
           SUM(CASE WHEN xbar > center THEN 1 ELSE 0 END)
               OVER (PARTITION BY station_id ORDER BY hour_ts ROWS BETWEEN 7 PRECEDING AND CURRENT ROW) AS above_last8,
           SUM(CASE WHEN xbar < center THEN 1 ELSE 0 END)
               OVER (PARTITION BY station_id ORDER BY hour_ts ROWS BETWEEN 7 PRECEDING AND CURRENT ROW) AS below_last8
    FROM limits
)
SELECT station_id,
       hour_ts,
       n,
       xbar,
       s,
       center,
       ucl,
       lcl,
       (xbar > ucl OR xbar < lcl)               AS rule1_out_of_control,
       (above_last8 = 8 OR below_last8 = 8)     AS rule4_run_of_8
FROM flags
ORDER BY station_id, hour_ts;
