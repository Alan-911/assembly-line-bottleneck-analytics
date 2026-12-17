-- 02 Rolling cycle-time variance per station.
-- ROW_NUMBER gives each station its own build sequence; a 500-unit rolling window (about 21 h of
-- production) gives mean / stddev / CV; LAG gives the inter-departure time (how often a unit leaves
-- the station) and LEAD the idle gap before the next unit starts (starvation, i.e. not the bottleneck).
-- One row per station per day = the rolling value at the last unit of that day.
WITH ordered AS (
    SELECT station_id,
           start_ts,
           end_ts,
           cycle_time_sec,
           ROW_NUMBER() OVER w AS seq,
           EXTRACT(EPOCH FROM (end_ts - LAG(end_ts) OVER w))     AS inter_departure_sec,
           EXTRACT(EPOCH FROM (LEAD(start_ts) OVER w - end_ts))  AS idle_after_sec
    FROM assembly_logs
    WINDOW w AS (PARTITION BY station_id ORDER BY start_ts, unit_id)
),
rolling AS (
    SELECT station_id,
           start_ts,
           seq,
           avg(cycle_time_sec)          OVER r AS roll_mean_sec,
           stddev_samp(cycle_time_sec)  OVER r AS roll_sd_sec,
           avg(inter_departure_sec)     OVER r AS roll_inter_departure_sec,
           avg(idle_after_sec)          OVER r AS roll_idle_sec
    FROM ordered
    WINDOW r AS (PARTITION BY station_id ORDER BY seq ROWS BETWEEN 499 PRECEDING AND CURRENT ROW)
),
end_of_day AS (
    SELECT rolling.*,
           CAST(start_ts AS DATE) AS day,
           ROW_NUMBER() OVER (PARTITION BY station_id, CAST(start_ts AS DATE) ORDER BY seq DESC) AS rn
    FROM rolling
    WHERE seq >= 500                                  -- only full windows
)
SELECT station_id,
       day,
       roll_mean_sec,
       roll_sd_sec,
       roll_sd_sec / roll_mean_sec                                              AS roll_cv,
       roll_inter_departure_sec,
       roll_idle_sec,
       roll_sd_sec - LAG(roll_sd_sec) OVER (PARTITION BY station_id ORDER BY day) AS sd_change_vs_prev_day
FROM end_of_day
WHERE rn = 1
ORDER BY station_id, day;
