"""Check that the SQL analysis recovers the problems planted in the simulator (simconfig.py).

The analysis queries never read the hidden parameters; this script compares their outputs with the
ground truth so we know the method works before reading anything into the numbers.

Usage:  python validate.py data/assembly.duckdb outputs
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

from simconfig import STATIONS, SUPPLIERS


def main(db_path: str, out_dir: str) -> None:
    out = Path(out_dir)
    con = duckdb.connect(db_path, read_only=True)
    checks = {}

    # 1. bottlenecks: planted = the two stations with retries/re-tests and the most faults
    planted = {s[0] for s in STATIONS if s[5] > 0}
    delay = pd.read_csv(out / "05_line_delay_attribution.csv")
    found = set(delay.nsmallest(2, "delay_rank").station_id)
    checks["bottlenecks"] = dict(planted=sorted(planted), found_top2_delay=sorted(found),
                                 ok=planted == found,
                                 top2_share_of_delay=float(delay.nsmallest(2, "delay_rank").share_of_delay.sum()))

    # 2. late suppliers: planted = actual mean lead time > quoted by >= 2 days
    planted = {s[0] for s in SUPPLIERS if s[4] - s[3] >= 2}
    lt = pd.read_csv(out / "10_supplier_lead_time.csv")
    found = set(lt[lt.mean_slip_days >= 1.0].supplier_id)
    checks["late_suppliers"] = dict(planted=sorted(planted), found_slip_ge_1day=sorted(found),
                                    ok=planted == found)

    # 3. bad batches: hidden quality_multiplier >= 1.5 among batches that built >= 100 units
    b = pd.read_csv(out / "09_supplier_batch_quality.csv")
    truth = con.execute("SELECT batch_id, quality_multiplier FROM supplier_batches").df()
    b = b.merge(truth, on="batch_id")
    eligible = b[b.units >= 100]
    bad = eligible.quality_multiplier >= 1.5
    tp = int((eligible.flagged & bad).sum())
    checks["bad_batches"] = dict(eligible_batches=int(len(eligible)), truly_bad=int(bad.sum()),
                                 flagged=int(eligible.flagged.sum()), true_positives=tp,
                                 precision=tp / max(1, int(eligible.flagged.sum())),
                                 recall=tp / max(1, int(bad.sum())))

    # 4. night shift: planted fatigue + new operators on shift C -> lowest FPY should be shift C
    fpy = pd.read_csv(out / "06_fpy.csv")
    sh = fpy[fpy.dimension == "Shift (work inspected)"].set_index("member").fpy
    checks["night_shift"] = dict(fpy_by_shift=sh.round(4).to_dict(), ok=sh.idxmin() == "C")

    (out / "validation.json").write_text(json.dumps(checks, indent=2, default=str))
    print(json.dumps(checks, indent=2, default=str))


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) >= 3 else ["data/assembly.duckdb", "outputs"]))
