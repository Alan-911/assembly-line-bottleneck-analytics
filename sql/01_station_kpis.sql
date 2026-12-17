-- 01 Station KPIs: cycle-time level and spread, queue wait, utilisation, retry rate.
-- A bottleneck shows up as high utilisation + high cycle-time variance + the longest queue in front of it.
WITH horizon AS (
    SELECT EXTRACT(EPOCH FROM (max(end_ts) - min(start_ts))) AS secs
    FROM assembly_logs
),
per_station AS (
    SELECT l.station_id,
           count(*)                                                        AS units,
           avg(l.cycle_time_sec)                                           AS mean_cycle_sec,
           stddev_samp(l.cycle_time_sec)                                   AS sd_cycle_sec,
           percentile_cont(0.5)  WITHIN GROUP (ORDER BY l.cycle_time_sec) AS p50_cycle_sec,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY l.cycle_time_sec) AS p95_cycle_sec,
           avg(l.queue_wait_sec)                                           AS mean_wait_sec,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY l.queue_wait_sec) AS p95_wait_sec,
           sum(l.queue_wait_sec) / 3600.0                                  AS total_wait_h,
           sum(l.cycle_time_sec + l.downtime_sec)                          AS busy_sec,
           sum(l.downtime_sec) / 3600.0                                    AS downtime_h,
           avg(CASE WHEN l.retry_flag THEN 1.0 ELSE 0.0 END)               AS retry_rate,
           avg(CASE WHEN l.cycle_time_sec > s.target_cycle_sec THEN 1.0 ELSE 0.0 END) AS pct_over_target
    FROM assembly_logs l
    JOIN stations s ON s.station_id = l.station_id
    GROUP BY l.station_id
)
SELECT s.sequence_no,
       p.station_id,
       s.station_name,
       s.target_cycle_sec,
       p.units,
       p.mean_cycle_sec,
       p.sd_cycle_sec,
       p.sd_cycle_sec / p.mean_cycle_sec                    AS cv_cycle,
       p.p50_cycle_sec,
       p.p95_cycle_sec,
       p.pct_over_target,
       p.retry_rate,
       p.mean_wait_sec,
       p.p95_wait_sec,
       p.total_wait_h,
       p.downtime_h,
       p.busy_sec / h.secs                                  AS utilization,
       RANK() OVER (ORDER BY p.busy_sec DESC)               AS utilization_rank,
       RANK() OVER (ORDER BY p.sd_cycle_sec DESC)           AS variance_rank
FROM per_station p
JOIN stations s ON s.station_id = p.station_id
CROSS JOIN horizon h
ORDER BY s.sequence_no;
