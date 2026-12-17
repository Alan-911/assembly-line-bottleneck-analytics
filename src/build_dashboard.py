"""Bundle the SQL outputs into dashboard/index.html (self-contained: data is inlined, so the file
opens offline by double-click and can be hosted as one page).

Usage:  python build_dashboard.py outputs dashboard
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def rows(df: pd.DataFrame, nd: int = 4) -> list[dict]:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].round(nd)
    df = df.astype(object).where(pd.notna(df), None)
    return df.to_dict(orient="records")


def main(out_dir: str, dash_dir: str) -> None:
    o, d = Path(out_dir), Path(dash_dir)
    rd = lambda n: pd.read_csv(o / f"{n}.csv")

    cc = rd("03_control_chart")
    cc["hour_ts"] = pd.to_datetime(cc.hour_ts)
    t0 = cc.hour_ts.min()
    control = {}
    for sid, g in cc.groupby("station_id"):
        control[sid] = dict(
            h=((g.hour_ts - t0).dt.total_seconds() // 3600).astype(int).tolist(),
            x=g.xbar.round(1).tolist(), n=g.n.tolist(),
            ucl=g.ucl.round(1).tolist(), lcl=g.lcl.round(1).tolist(),
            c=round(float(g.center.iloc[0]), 2),
            ooc=np.flatnonzero(g.rule1_out_of_control.values).tolist(),
            run=np.flatnonzero(g.rule4_run_of_8.values).tolist())

    data = dict(
        t0=t0.strftime("%Y-%m-%dT%H:%M:%S"),
        kpis=rows(rd("01_station_kpis")),
        rolling=rows(rd("02_rolling_cycle_variance")),
        control=control,
        controlSummary=rows(rd("04_control_summary")),
        delay=rows(rd("05_line_delay_attribution")),
        fpy=rows(rd("06_fpy")),
        fpyShift=rows(rd("07_fpy_shift_station")),
        pareto=rows(rd("08_defect_pareto")),
        batches=rows(rd("09_supplier_batch_quality").pipe(
            lambda b: b[b.flagged.fillna(False).astype(bool)]).head(12)),   # NULL z -> not flagged
        leadtime=rows(rd("10_supplier_lead_time")),
        alerts=rows(rd("11_reorder_alerts")),
        stockouts=rows(rd("12_stockout_impact")),
        daily=rows(rd("13_daily_trend")),
        whatif=json.loads((o / "whatif_reorder_summary.json").read_text()),
        validation=json.loads((o / "validation.json").read_text()),
        montecarlo=(json.loads((o / "monte_carlo_summary.json").read_text())
                    if (o / "monte_carlo_summary.json").exists() else None),
    )
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    tpl = (d / "template.html").read_text(encoding="utf-8")
    html = tpl.replace("/*__DATA__*/null", payload)
    (d / "index.html").write_text(html, encoding="utf-8")
    print(f"dashboard/index.html written ({len(html) / 1024:.0f} KB)")


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) >= 3 else ["outputs", "dashboard"]))
