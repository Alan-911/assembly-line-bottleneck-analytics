-- 04 Control-chart summary: share of hours out of control, per station and shift.
-- Re-uses the hourly X-bar logic of 03 (kept self-contained so each file runs on its own).
WITH sub AS (
    SELECT station_id,
           date_trunc('hour', start_ts) AS hour_ts,
           count(*)                     AS n,
           avg(cycle_time_sec)          AS xbar,
           stddev_samp(cycle_time_sec)  AS s
    FROM assembly_logs
    GROUP BY station_id, date_trunc('hour', start_ts)
    HAVING count(*) >= 5
),
baseline AS (
    SELECT station_id, avg(xbar) AS center, avg(s) AS sbar
    FROM sub
    WHERE hour_ts < (SELECT min(hour_ts) FROM sub) + INTERVAL '14 days'
    GROUP BY station_id
),
judged AS (
    SELECT sub.station_id,
           CASE WHEN EXTRACT(HOUR FROM sub.hour_ts) >= 6  AND EXTRACT(HOUR FROM sub.hour_ts) < 14 THEN 'A'
                WHEN EXTRACT(HOUR FROM sub.hour_ts) >= 14 AND EXTRACT(HOUR FROM sub.hour_ts) < 22 THEN 'B'
                ELSE 'C' END AS shift,
           CASE WHEN abs(sub.xbar - b.center)
                     > 3 * b.sbar / ((4.0 * (sub.n - 1)) / (4.0 * sub.n - 3)) / sqrt(sub.n)
                THEN 1 ELSE 0 END AS ooc,
           CASE WHEN sub.xbar > b.center
                     + 3 * b.sbar / ((4.0 * (sub.n - 1)) / (4.0 * sub.n - 3)) / sqrt(sub.n)
                THEN 1 ELSE 0 END AS ooc_high
    FROM sub
    JOIN baseline b ON b.station_id = sub.station_id
)
SELECT station_id,
       count(*)                                         AS hours,
       avg(ooc * 1.0)                                   AS pct_hours_ooc,
       avg(ooc_high * 1.0)                              AS pct_hours_above_ucl,
       avg(CASE WHEN shift = 'A' THEN ooc * 1.0 END)    AS pct_ooc_shift_a,
       avg(CASE WHEN shift = 'B' THEN ooc * 1.0 END)    AS pct_ooc_shift_b,
       avg(CASE WHEN shift = 'C' THEN ooc * 1.0 END)    AS pct_ooc_shift_c
FROM judged
GROUP BY station_id
ORDER BY station_id;
