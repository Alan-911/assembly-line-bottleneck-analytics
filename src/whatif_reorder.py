"""What-if: replace the planner's quoted-lead-time reorder points with reorder points built from
observed supplier lead times, and replay the same 90 days.

Out-of-sample design (so the result is not just fitting the data it is scored on):
  * TRAIN  = days 0-44: estimate daily demand and each supplier's actual lead time from POs
             received by day 44 only, using the same formula as sql/11_reorder_alerts.sql.
  * TEST   = days 45-89: both policies run on the same pre-drawn lead times and expedite delays;
             the new reorder points switch on at day 45. Stockout downtime is compared on TEST only.
Also reports the in-sample version (reorder points from all 90 days, applied from day 0) and the
inventory-value cost of carrying the extra safety stock.

Usage:  python whatif_reorder.py data/assembly.duckdb outputs
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from generate_data import current_policy
from simconfig import COMPONENTS, DAYS, RELEASE_SEC, SEED, START, draw_inventory_streams, simulate_inventory

Z = 1.645
SPLIT = 45


def recommended_rop(con, last_day: int, z: float = Z) -> dict:
    """Same formula as sql/11_reorder_alerts.sql, restricted to data up to `last_day`."""
    cutoff = (pd.Timestamp(START) + pd.Timedelta(days=last_day)).date()
    df = con.execute("""
        WITH demand AS (
            SELECT component_id, avg(consumed_qty) AS d, stddev_samp(consumed_qty) AS sd_d
            FROM component_inventory
            WHERE snapshot_date <= ? AND snapshot_date > CAST(? AS DATE) - 30
            GROUP BY component_id),
        lead AS (
            SELECT supplier_id, avg(actual_lead_time_days) AS l, stddev_samp(actual_lead_time_days) AS sd_l
            FROM supplier_batches
            WHERE status = 'RECEIVED' AND NOT expedited AND batch_id NOT LIKE '%-000'
              AND received_date <= ?
            GROUP BY supplier_id)
        SELECT c.component_id,
               ceil(d.d * l.l + ? * sqrt(l.l * d.sd_d * d.sd_d + d.d * d.d * l.sd_l * l.sd_l)) AS rop
        FROM components c
        JOIN demand d ON d.component_id = c.component_id
        JOIN lead l   ON l.supplier_id = c.supplier_id
    """, [cutoff, cutoff, cutoff, z]).df()
    return dict(zip(df.component_id, df.rop.astype(float)))


def summarize(snaps, days, cost):
    s = pd.DataFrame(snaps)
    s = s[s.day.isin(days)]
    g = s.groupby("component_id").agg(shortage_min=("shortage_minutes", "sum"),
                                      stockout_days=("stockout_flag", "sum"),
                                      avg_on_hand=("closing_on_hand", lambda x: np.maximum(x, 0).mean()))
    g["avg_inventory_usd"] = g.avg_on_hand * g.index.map(cost)
    return g


def main(db_path: str, out_dir: str) -> None:
    con = duckdb.connect(db_path, read_only=True)
    out = Path(out_dir)
    release = con.execute("SELECT release_ts FROM units").df().release_ts
    day = ((release - pd.Timestamp(START)).dt.total_seconds() // 86400).astype(int)
    daily_units = np.bincount(day, minlength=DAYS)[:DAYS]
    cost = {c[0]: c[5] for c in COMPONENTS}

    rop_cur, q, init = current_policy(86400.0 / RELEASE_SEC)
    rop_train = recommended_rop(con, SPLIT - 1)
    rop_full = recommended_rop(con, DAYS - 1)

    def run(rop):
        streams = draw_inventory_streams(np.random.default_rng([SEED, 1]))
        return simulate_inventory(daily_units, rop, q, init, streams)[0]

    base = run(rop_cur)
    # consistency: the replay of the current policy must reproduce the recorded data exactly
    recorded = con.execute("SELECT sum(shortage_minutes) FROM component_inventory").fetchone()[0]
    replay = sum(r["shortage_minutes"] for r in base)
    assert abs(recorded - replay) < 1e-6, (recorded, replay)

    switched = {c: np.where(np.arange(DAYS) >= SPLIT, rop_train[c], rop_cur[c]) for c in rop_cur}
    oos = run(switched)
    ins = run(rop_full)

    test_days, all_days = range(SPLIT, DAYS), range(DAYS)
    b_t, n_t = summarize(base, test_days, cost), summarize(oos, test_days, cost)
    b_a, n_a = summarize(base, all_days, cost), summarize(ins, all_days, cost)

    per = pd.DataFrame({
        "current_rop": pd.Series(rop_cur).round(0),
        "recommended_rop_train": pd.Series(rop_train),
        "test_shortage_h_current": b_t.shortage_min / 60,
        "test_shortage_h_recommended": n_t.shortage_min / 60,
        "test_stockout_days_current": b_t.stockout_days,
        "test_stockout_days_recommended": n_t.stockout_days,
        "test_avg_inventory_usd_current": b_t.avg_inventory_usd,
        "test_avg_inventory_usd_recommended": n_t.avg_inventory_usd,
    })
    per.index.name = "component_id"
    per.to_csv(out / "whatif_reorder_by_component.csv")

    def pct(a, b):
        return float((b - a) / a) if a else None

    summary = {
        "design": f"train days 0-{SPLIT - 1}, test days {SPLIT}-{DAYS - 1}; z={Z} (95% cycle service level)",
        "out_of_sample": {
            "shortage_hours_current": float(b_t.shortage_min.sum() / 60),
            "shortage_hours_recommended": float(n_t.shortage_min.sum() / 60),
            "shortage_change_pct": pct(b_t.shortage_min.sum(), n_t.shortage_min.sum()),
            "stockout_days_current": int(b_t.stockout_days.sum()),
            "stockout_days_recommended": int(n_t.stockout_days.sum()),
            "avg_inventory_usd_current": float(b_t.avg_inventory_usd.sum()),
            "avg_inventory_usd_recommended": float(n_t.avg_inventory_usd.sum()),
            "inventory_change_pct": pct(b_t.avg_inventory_usd.sum(), n_t.avg_inventory_usd.sum()),
        },
        "in_sample_full_90_days": {
            "shortage_hours_current": float(b_a.shortage_min.sum() / 60),
            "shortage_hours_recommended": float(n_a.shortage_min.sum() / 60),
            "shortage_change_pct": pct(b_a.shortage_min.sum(), n_a.shortage_min.sum()),
            "inventory_change_pct": pct(b_a.avg_inventory_usd.sum(), n_a.avg_inventory_usd.sum()),
        },
    }
    # service-level sweep: how much stockout downtime each extra inventory dollar buys (TEST window)
    rows = []
    for z in [0.0, 0.5, 0.84, 1.28, 1.645, 2.05, 2.33]:
        r = recommended_rop(con, SPLIT - 1, z)
        sw = {c: np.where(np.arange(DAYS) >= SPLIT, r[c], rop_cur[c]) for c in rop_cur}
        t = summarize(run(sw), test_days, cost)
        rows.append(dict(z=z, service_level=round(float(0.5 * (1 + math.erf(z / math.sqrt(2)))), 3),
                         shortage_h=float(t.shortage_min.sum() / 60),
                         shortage_change_pct=pct(b_t.shortage_min.sum(), t.shortage_min.sum()),
                         avg_inventory_usd=float(t.avg_inventory_usd.sum()),
                         inventory_change_pct=pct(b_t.avg_inventory_usd.sum(), t.avg_inventory_usd.sum())))
    sweep = pd.DataFrame(rows)
    sweep.to_csv(out / "whatif_service_level_sweep.csv", index=False)
    summary["service_level_sweep"] = rows
    print(sweep.round(3).to_string(index=False))
    (out / "whatif_reorder_summary.json").write_text(json.dumps(summary, indent=2))
    print(per.round(1).to_string())
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) >= 3 else ["data/assembly.duckdb", "outputs"]))
