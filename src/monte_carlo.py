"""Monte Carlo robustness study: are the headline numbers stable, or one lucky seed?

Each replication draws a brand-new 90-day world from the same structural parameters (simconfig.py),
with a different random seed (cycle times, faults, lead times, batch quality all re-drawn). It then
runs the SAME SQL files as the main pipeline (05 delay attribution, 06 FPY, 10 lead times) on
Parquet views, plus the out-of-sample reorder-point replay. Replications run in parallel on CPU cores.

Usage:  python monte_carlo.py outputs [n_reps] [workers]
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

import generate_data
from simconfig import COMPONENTS, DAYS, RELEASE_SEC, START, STATIONS, SUPPLIERS, draw_inventory_streams, simulate_inventory
from whatif_reorder import SPLIT, recommended_rop, summarize

ROOT = Path(__file__).resolve().parent.parent
SQL = {n: (ROOT / "sql" / f"{n}.sql").read_text()
       for n in ["05_line_delay_attribution", "06_fpy", "10_supplier_lead_time"]}
TABLES = ["stations", "suppliers", "components", "defect_codes", "units", "assembly_logs",
          "supplier_batches", "component_inventory", "unit_component_trace", "quality_inspections"]
PLANTED_BOTTLENECKS = {s[0] for s in STATIONS if s[5] > 0}
PLANTED_LATE = {s[0] for s in SUPPLIERS if s[4] - s[3] >= 2}
ZS = [0.0, 1.645]
SHM = "/dev/shm" if os.path.isdir("/dev/shm") else None     # keep scratch Parquet in RAM, not on disk


def one_rep(seed: int) -> dict:
    tmp = tempfile.mkdtemp(prefix=f"mc{seed}_", dir=SHM)
    try:
        generate_data.main(tmp, seed=seed, verbose=False)
        con = duckdb.connect()
        for t in TABLES:
            con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet('{tmp}/{t}.parquet')")
        delay = con.execute(SQL["05_line_delay_attribution"]).df()
        fpy = con.execute(SQL["06_fpy"]).df()
        lt = con.execute(SQL["10_supplier_lead_time"]).df()
        top2 = delay.nsmallest(2, "delay_rank")
        out = dict(seed=seed,
                   top1=top2.station_id.iloc[0], top2=top2.station_id.iloc[1],
                   top2_share=float(top2.share_of_delay.sum()),
                   bottlenecks_found=set(top2.station_id) == PLANTED_BOTTLENECKS,
                   unit_fpy=float(fpy.loc[fpy.dimension == "Overall (unit)", "fpy"].iloc[0]),
                   late_found=set(lt[lt.mean_slip_days >= 1.0].supplier_id) == PLANTED_LATE)

        # out-of-sample reorder-point replay (same logic as whatif_reorder.py)
        rel = con.execute("SELECT release_ts FROM units").df().release_ts
        day = ((rel - pd.Timestamp(START)).dt.total_seconds() // 86400).astype(int)
        daily_units = np.bincount(day, minlength=DAYS)[:DAYS]
        cost = {c[0]: c[5] for c in COMPONENTS}
        rop_cur, q, init = generate_data.current_policy(86400.0 / RELEASE_SEC)

        def run(rop):
            streams = draw_inventory_streams(np.random.default_rng([seed, 1]))
            return simulate_inventory(daily_units, rop, q, init, streams)[0]

        test = range(SPLIT, DAYS)
        base = summarize(run(rop_cur), test, cost)
        out["test_shortage_h_current"] = float(base.shortage_min.sum() / 60)
        for z in ZS:
            r = recommended_rop(con, SPLIT - 1, z)
            sw = {c: np.where(np.arange(DAYS) >= SPLIT, r[c], rop_cur[c]) for c in rop_cur}
            t = summarize(run(sw), test, cost)
            tag = f"z{z:g}".replace(".", "_")
            out[f"shortage_change_{tag}"] = float(t.shortage_min.sum() / base.shortage_min.sum() - 1)
            out[f"inventory_change_{tag}"] = float(t.avg_inventory_usd.sum() / base.avg_inventory_usd.sum() - 1)
        con.close()
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(out_dir: str, n_reps: int = 200, workers: int | None = None) -> None:
    t0 = time.time()
    workers = workers or max(1, (os.cpu_count() or 2) - 1)      # leave one core free (shared machines)
    seeds = [1_000 + i for i in range(n_reps)]
    with Pool(workers) as pool:
        rows = pool.map(one_rep, seeds, chunksize=1)
    df = pd.DataFrame(rows)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "monte_carlo_runs.csv", index=False)

    def band(col):
        x = df[col]
        return dict(mean=float(x.mean()), p2_5=float(x.quantile(0.025)),
                    median=float(x.median()), p97_5=float(x.quantile(0.975)))

    metrics = ["top2_share", "unit_fpy", "test_shortage_h_current",
               "shortage_change_z0", "inventory_change_z0",
               "shortage_change_z1_645", "inventory_change_z1_645"]
    summary = dict(
        replications=n_reps, workers=workers, seconds=round(time.time() - t0, 1),
        bottlenecks_found_rate=float(df.bottlenecks_found.mean()),
        late_suppliers_found_rate=float(df.late_found.mean()),
        top2_pairs=df.apply(lambda r: "+".join(sorted([r.top1, r.top2])), axis=1).value_counts().to_dict(),
        reorder_helps_rate_z0=float((df.shortage_change_z0 < 0).mean()),
        reorder_helps_rate_z1_645=float((df.shortage_change_z1_645 < 0).mean()),
        **{m: band(m) for m in metrics})
    (out / "monte_carlo_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0] if a else "outputs", int(a[1]) if len(a) > 1 else 200, int(a[2]) if len(a) > 2 else None)
