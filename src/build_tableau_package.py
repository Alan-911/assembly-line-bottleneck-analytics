"""Export Tableau-ready CSV extracts to tableau/data/.

Each file is one flat data source (names already joined in, long format where a chart needs it), so
the workbook needs no relationships or blends. Row-level files (first-attempt inspections, unit FPY,
purchase orders, daily inventory) let Tableau filters and table calculations do the work rather than
pre-aggregated numbers.

Usage:  python build_tableau_package.py data/assembly.duckdb outputs tableau/data
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pandas as pd

SHIFT_SQL = """CASE WHEN EXTRACT(HOUR FROM {c}) >= 6 AND EXTRACT(HOUR FROM {c}) < 14 THEN 'A'
                    WHEN EXTRACT(HOUR FROM {c}) >= 14 AND EXTRACT(HOUR FROM {c}) < 22 THEN 'B' ELSE 'C' END"""
SHIFT_NAME = {"A": "A (06-14)", "B": "B (14-22)", "C": "C (22-06)"}


def main(db_path: str, out_dir: str, dest: str) -> None:
    con = duckdb.connect(db_path, read_only=True)
    o, d = Path(out_dir), Path(dest)
    d.mkdir(parents=True, exist_ok=True)
    for f in ["01_station_kpis", "02_rolling_cycle_variance", "03_control_chart", "05_line_delay_attribution",
              "09_supplier_batch_quality", "10_supplier_lead_time", "11_reorder_alerts", "13_daily_trend"]:
        con.register(f"r{f[:2]}", pd.read_csv(o / f"{f}.csv"))
    files: dict[str, pd.DataFrame] = {}

    files["station_summary"] = con.execute("""
        SELECT k.sequence_no, k.station_id, k.station_id || ' ' || k.station_name AS station,
               k.target_cycle_sec, k.mean_cycle_sec, k.sd_cycle_sec, k.cv_cycle, k.p95_cycle_sec,
               k.retry_rate, k.utilization, k.mean_wait_sec / 60 AS mean_wait_min, k.downtime_h,
               d.total_delay_h, d.share_of_delay, d.delay_rank,
               d.delay_rank <= 2 AS is_bottleneck
        FROM r01 k JOIN r05 d USING (station_id) ORDER BY k.sequence_no""").df()

    files["station_delay_long"] = con.execute("""
        SELECT d.station_id, d.station_id || ' ' || d.station_name AS station, d.delay_rank, c.cause_order, c.cause,
               CASE c.cause_order WHEN 1 THEN d.overrun_h WHEN 2 THEN d.retry_h
                                  WHEN 3 THEN d.fault_h ELSE d.shortage_h END AS delay_hours,
               d.total_delay_h, d.share_of_delay
        FROM r05 d CROSS JOIN (VALUES (1, 'Cycle overrun'), (2, 'Retry / re-test'),
                                      (3, 'Equipment fault'), (4, 'Material shortage')) c(cause_order, cause)
        ORDER BY d.delay_rank, c.cause_order""").df()

    files["control_chart_hourly"] = con.execute(f"""
        SELECT r.station_id, r.station_id || ' ' || s.station_name AS station,
               CAST(r.hour_ts AS TIMESTAMP) AS hour_ts, {SHIFT_SQL.format(c='CAST(r.hour_ts AS TIMESTAMP)')} AS shift,
               r.n, r.xbar, r.s, r.center, r.ucl, r.lcl, r.rule1_out_of_control, r.rule4_run_of_8
        FROM r03 r JOIN stations s USING (station_id) ORDER BY r.station_id, hour_ts""").df()

    files["rolling_variance_daily"] = con.execute("""
        SELECT r.station_id, r.station_id || ' ' || s.station_name AS station, CAST(r.day AS DATE) AS day,
               r.roll_mean_sec, r.roll_sd_sec, r.roll_cv, r.roll_inter_departure_sec, r.roll_idle_sec
        FROM r02 r JOIN stations s USING (station_id) ORDER BY r.station_id, day""").df()

    files["inspections_first_attempt"] = con.execute("""
        WITH fa AS (
            SELECT q.*, ROW_NUMBER() OVER (PARTITION BY q.unit_id, q.station_id
                                           ORDER BY q.inspection_ts, q.attempt_no) AS rn
            FROM quality_inspections q)
        SELECT fa.inspection_id, fa.unit_id, u.product_variant,
               fa.station_id AS inspection_station, fa.station_id || ' ' || s.station_name AS inspection_point,
               fa.inspection_ts, CAST(fa.inspection_ts AS DATE) AS inspection_date,
               l.shift, l.operator_id, fa.result,
               fa.defect_code, d.description AS defect, d.category AS defect_category,
               d.linked_component_id
        FROM fa
        JOIN assembly_logs l ON l.unit_id = fa.unit_id AND l.station_id = fa.station_id
        JOIN stations s      ON s.station_id = fa.station_id
        JOIN units u         ON u.unit_id = fa.unit_id
        LEFT JOIN defect_codes d ON d.defect_code = fa.defect_code
        WHERE fa.rn = 1
        ORDER BY fa.inspection_ts""").df()

    files["unit_fpy"] = con.execute("""
        SELECT u.unit_id, u.product_variant, u.release_shift, CAST(u.release_ts AS DATE) AS release_date,
               CAST(u.completed_ts AS DATE) AS completed_date,
               EXTRACT(EPOCH FROM (u.completed_ts - u.release_ts)) / 3600.0 AS flow_time_h,
               NOT EXISTS (SELECT 1 FROM quality_inspections q
                           WHERE q.unit_id = u.unit_id AND q.attempt_no = 1 AND q.result = 'FAIL') AS first_pass,
               u.final_disposition
        FROM units u ORDER BY u.release_ts""").df()

    files["purchase_orders"] = con.execute("""
        SELECT b.batch_id, b.component_id, c.component_name, b.supplier_id, s.supplier_name, b.order_date,
               b.received_date, b.status, b.qty, b.quoted_lead_time_days, b.actual_lead_time_days,
               b.actual_lead_time_days - b.quoted_lead_time_days AS slip_days, b.expedited
        FROM supplier_batches b
        JOIN components c ON c.component_id = b.component_id
        JOIN suppliers s  ON s.supplier_id = b.supplier_id
        WHERE b.batch_id NOT LIKE '%-000'
        ORDER BY b.order_date, b.batch_id""").df()

    files["supplier_lead_time"] = con.execute("SELECT * FROM r10").df()
    files["supplier_batch_quality"] = con.execute(
        "SELECT * EXCLUDE (flagged), coalesce(flagged, false) AS flagged FROM r09 ORDER BY z_score DESC NULLS LAST").df()

    files["reorder_alerts"] = con.execute("""
        SELECT a.*,
               CASE WHEN alert_status LIKE 'CRITICAL%' THEN 1 WHEN alert_status = 'REORDER NOW' THEN 2
                    WHEN alert_status = 'WATCH' THEN 3 ELSE 4 END AS status_rank,
               CASE WHEN alert_status LIKE 'CRITICAL%' THEN 'Critical' WHEN alert_status = 'REORDER NOW' THEN 'Reorder now'
                    WHEN alert_status = 'WATCH' THEN 'Watch' ELSE 'OK' END AS status
        FROM r11 a ORDER BY status_rank, days_of_cover""").df()

    files["inventory_daily"] = con.execute("""
        SELECT i.snapshot_date, i.component_id, i.component_id || ' ' || c.component_name AS component,
               c.supplier_id, c.station_id, i.opening_on_hand, i.received_qty, i.consumed_qty,
               i.closing_on_hand, i.on_order_qty, i.closing_on_hand + i.on_order_qty AS inventory_position,
               i.stockout_flag, i.shortage_minutes / 60.0 AS shortage_h,
               c.reorder_point AS current_rop, a.recommended_rop
        FROM component_inventory i
        JOIN components c ON c.component_id = i.component_id
        JOIN r11 a        ON a.component_id = i.component_id
        ORDER BY i.component_id, i.snapshot_date""").df()

    files["daily_trend"] = con.execute("SELECT * FROM r13").df()

    sweep = pd.read_csv(o / "whatif_service_level_sweep.csv")
    sweep["policy"] = sweep.apply(lambda r: "Mean lead time only" if r.z == 0
                                  else f"{r.service_level:.0%} service level", axis=1)
    files["whatif_service_level"] = pd.concat([
        sweep.assign(metric="Stockout downtime change", value=sweep.shortage_change_pct),
        sweep.assign(metric="Inventory value change", value=sweep.inventory_change_pct),
    ])[["z", "service_level", "policy", "metric", "value", "shortage_h", "avg_inventory_usd"]]

    files["monte_carlo_runs"] = pd.read_csv(o / "monte_carlo_runs.csv")

    for name, df in files.items():
        if "shift" in df.columns:
            df["shift"] = df["shift"].map(SHIFT_NAME).fillna(df["shift"])
        if "release_shift" in df.columns:
            df["release_shift"] = df["release_shift"].map(SHIFT_NAME)
        num = df.select_dtypes("float").columns
        df[num] = df[num].round(6)                                 # no scientific notation for Tableau
        df.to_csv(d / f"{name}.csv", index=False)
        print(f"{name:28s} {len(df):>8,d} rows  {(d / f'{name}.csv').stat().st_size / 1024:8.0f} KB")


if __name__ == "__main__":
    main(*(sys.argv[1:4] if len(sys.argv) >= 4 else ["data/assembly.duckdb", "outputs", "tableau/data"]))
