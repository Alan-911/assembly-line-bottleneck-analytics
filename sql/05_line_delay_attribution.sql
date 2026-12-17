-- 05 Line-delay attribution: which stations cause the delay?
-- Delay of one unit at one station =
--     cycle-time overrun beyond the station's target (split into normal overrun and retry/retest overrun)
--   + equipment-fault downtime
--   + material-shortage downtime
-- Stations are ranked by total delay; the running share (SUM ... OVER ORDER BY) gives the Pareto of delay.
WITH unit_delay AS (
    SELECT l.station_id,
           CASE WHEN NOT l.retry_flag THEN greatest(l.cycle_time_sec - s.target_cycle_sec, 0) ELSE 0 END AS overrun_sec,
           CASE WHEN l.retry_flag     THEN greatest(l.cycle_time_sec - s.target_cycle_sec, 0) ELSE 0 END AS retry_sec,
           CASE WHEN l.downtime_reason = 'EQUIPMENT_FAULT'   THEN l.downtime_sec ELSE 0 END AS fault_sec,
           CASE WHEN l.downtime_reason = 'MATERIAL_SHORTAGE' THEN l.downtime_sec ELSE 0 END AS shortage_sec
    FROM assembly_logs l
    JOIN stations s ON s.station_id = l.station_id
),
by_station AS (
    SELECT station_id,
           sum(overrun_sec)  / 3600.0 AS overrun_h,
           sum(retry_sec)    / 3600.0 AS retry_h,
           sum(fault_sec)    / 3600.0 AS fault_h,
           sum(shortage_sec) / 3600.0 AS shortage_h,
           sum(overrun_sec + retry_sec + fault_sec + shortage_sec) / 3600.0 AS total_delay_h
    FROM unit_delay
    GROUP BY station_id
),
ranked AS (
    SELECT by_station.*,
           ROW_NUMBER() OVER (ORDER BY total_delay_h DESC)                      AS delay_rank,
           total_delay_h / SUM(total_delay_h) OVER ()                           AS share_of_delay,
           SUM(total_delay_h) OVER (ORDER BY total_delay_h DESC ROWS UNBOUNDED PRECEDING)
               / SUM(total_delay_h) OVER ()                                     AS cumulative_share
    FROM by_station
)
SELECT r.delay_rank,
       r.station_id,
       s.station_name,
       r.overrun_h,
       r.retry_h,
       r.fault_h,
       r.shortage_h,
       r.total_delay_h,
       r.share_of_delay,
       r.cumulative_share
FROM ranked r
JOIN stations s ON s.station_id = r.station_id
ORDER BY r.delay_rank;
