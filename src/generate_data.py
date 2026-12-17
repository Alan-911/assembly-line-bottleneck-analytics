"""Generate the synthetic multi-table assembly-line dataset.

Pipeline:
  1. release schedule (one unit every ~155 s, 24/7, 90 days)       -> units
  2. daily (s, Q) inventory simulation under the CURRENT policy     -> component_inventory,
                                                                       supplier_batches, shortage windows
  3. 8-station serial-line simulation (tandem queue recursion with
     equipment faults + material shortages as downtime windows)     -> assembly_logs
  4. lot genealogy: which supplier batch each unit consumed         -> unit_component_trace
  5. inspections at S3 / S7 / S8 with rework loop                   -> quality_inspections

Writes Parquet files to <out_dir>.  Usage:  python generate_data.py data/raw
"""
from __future__ import annotations

import sys
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from simconfig import (COMPONENTS, DAYS, DEFECT_CODES, INSPECTION_BASE_FAIL,
                       INSPECTION_COMPONENTS, NEW_OPERATORS, PLANNER_SAFETY_DAYS,
                       RELEASE_SEC, SEED, START, STATIONS, SUPPLIERS, draw_inventory_streams,
                       shift_of_hour, simulate_inventory)


def ts(seconds) -> pd.Series:
    """seconds since START -> timestamp (ms precision)."""
    return pd.Timestamp(START) + pd.to_timedelta(np.round(np.asarray(seconds, float), 3), unit="s")


def current_policy(daily_rate: float):
    sup = {s[0]: s for s in SUPPLIERS}
    rop, q, init = {}, {}, {}
    for cid, _, _, qty, sid, _, cover in COMPONENTS:
        d = daily_rate * qty
        rop[cid] = d * (sup[sid][3] + PLANNER_SAFETY_DAYS)    # quoted LT + 1 day
        q[cid] = d * cover
        init[cid] = rop[cid] + q[cid] / 2
    return rop, q, init


def merge_windows(win):
    """Sort and merge overlapping (start, end, reason) windows."""
    win = sorted(win)
    out = []
    for s, e, r in win:
        if out and s <= out[-1][1]:
            ps, pe, pr = out[-1]
            out[-1] = (ps, max(pe, e), pr)
        else:
            out.append((s, e, r))
    return out


def main(out_dir: str, seed: int = SEED, verbose: bool = True) -> None:
    t0 = time.time()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    horizon = DAYS * 86400.0

    # ---------------------------------------------------------------- 1. release schedule
    n = int(horizon // RELEASE_SEC)
    release = np.arange(n) * RELEASE_SEC + rng.uniform(0, 30, n)
    release.sort()
    variant = np.where(rng.random(n) < 0.6, "ZX-200", "ZX-200P")
    unit_ids = np.array([f"U{i:06d}" for i in range(1, n + 1)])
    release_day = (release // 86400).astype(int)
    daily_units = np.bincount(release_day, minlength=DAYS)[:DAYS]

    # ---------------------------------------------------------------- 2. inventory
    daily_rate = 86400.0 / RELEASE_SEC
    rop, q, init = current_policy(daily_rate)
    # separate stream so whatif_reorder.py can replay the exact same lead times
    streams = draw_inventory_streams(np.random.default_rng([seed, 1]))
    snaps, batches, shortage_windows = simulate_inventory(daily_units, rop, q, init, streams)

    # ---------------------------------------------------------------- 3. line simulation
    st_ids = [s[0] for s in STATIONS]
    windows = {sid: [] for sid in st_ids}
    for sid, _, _, _, _, _, _, faults_per_day, fault_min, _ in STATIONS:
        k = rng.poisson(faults_per_day * DAYS)
        starts = rng.uniform(0, horizon, k)
        durs = np.maximum(60.0, rng.exponential(fault_min * 60.0, k))
        windows[sid] += [(s, s + d, "EQUIPMENT_FAULT") for s, d in zip(starts, durs)]
    for station, s, e, reason, _cid in shortage_windows:
        windows[station].append((s, e, reason))
    windows = {k: merge_windows(v) for k, v in windows.items()}

    # pre-draw processing times (seconds) per unit x station
    proc = np.empty((n, len(STATIONS)))
    retry = np.zeros((n, len(STATIONS)), bool)
    for j, (sid, _, target, mean, cv, p_retry, rr, _, _, _) in enumerate(STATIONS):
        sigma = np.sqrt(np.log(1 + cv ** 2))
        base = rng.lognormal(np.log(mean) - sigma ** 2 / 2, sigma, n)
        if sid == "S5":
            base[variant == "ZX-200P"] *= 1.06          # premium variant: extra motor work
        if p_retry:
            retry[:, j] = rng.random(n) < p_retry
            base[retry[:, j]] += rng.uniform(*rr, retry[:, j].sum())
        proc[:, j] = base
    # shift / operator effects are applied inside the loop (they depend on start time)
    new_op_noise = rng.lognormal(0, 0.08, (n, len(STATIONS)))

    start = np.empty_like(proc)
    end = np.empty_like(proc)
    wait = np.empty_like(proc)
    down = np.zeros_like(proc)
    down_reason = np.full(proc.shape, None, dtype=object)
    cyc = np.empty_like(proc)
    shift_codes = np.empty(proc.shape, dtype="<U1")
    free = np.zeros(len(STATIONS))
    ptr = [0] * len(STATIONS)
    wins = [windows[s] for s in st_ids]

    for i in range(n):
        arrive = release[i]
        for j in range(len(STATIONS)):
            ready = max(arrive, free[j])
            w = wins[j]
            p = ptr[j]
            while p < len(w) and w[p][1] <= ready:
                p += 1
            dt, reason = 0.0, None
            st = ready
            if p < len(w) and w[p][0] <= ready:          # station down when unit is ready
                dt += w[p][1] - ready
                reason = w[p][2]
                st = w[p][1]
                p += 1
            hour = int(((st % 86400) // 3600))
            sh = "A" if 6 <= hour < 14 else ("B" if 14 <= hour < 22 else "C")
            c = proc[i, j]
            if sh == "C":
                c *= 1.04                                  # night-shift fatigue
            if (st_ids[j], sh) in NEW_OPERATORS:
                c *= 1.07 * new_op_noise[i, j]
            fin = st + c
            while p < len(w) and w[p][0] < fin:               # fault/shortage during processing
                dt += w[p][1] - w[p][0]
                reason = reason or w[p][2]
                fin += w[p][1] - w[p][0]
                p += 1
            ptr[j] = p
            start[i, j], end[i, j] = st, fin
            wait[i, j] = ready - arrive
            down[i, j], down_reason[i, j] = dt, reason
            cyc[i, j] = c
            shift_codes[i, j] = sh
            free[j] = fin
            arrive = fin
    if verbose:
        print(f"line simulated in {time.time() - t0:.1f}s")

    # ---------------------------------------------------------------- dimension tables
    stations_df = pd.DataFrame([dict(station_id=s[0], station_name=s[1], sequence_no=k + 1,
                                     target_cycle_sec=s[2], is_inspection_point=s[9])
                                for k, s in enumerate(STATIONS)])
    suppliers_df = pd.DataFrame([dict(supplier_id=s[0], supplier_name=s[1], country=s[2],
                                      quoted_lead_time_days=s[3]) for s in SUPPLIERS])
    components_df = pd.DataFrame([dict(component_id=c[0], component_name=c[1], station_id=c[2],
                                       qty_per_unit=c[3], supplier_id=c[4], unit_cost_usd=c[5],
                                       reorder_point=int(round(rop[c[0]])),
                                       order_qty=int(round(q[c[0]])))
                                  for c in COMPONENTS])
    defect_df = pd.DataFrame([dict(defect_code=d[0], description=d[1], category=d[2],
                                   detected_at_station=d[3], linked_component_id=d[5])
                              for d in DEFECT_CODES])

    # ---------------------------------------------------------------- units + logs
    S = len(STATIONS)
    hours = ((release % 86400) // 3600).astype(int)
    units_df = pd.DataFrame(dict(unit_id=unit_ids, serial_no=[f"ZX{26_000_000 + i}" for i in range(n)],
                                 product_variant=variant, release_ts=ts(release),
                                 release_shift=shift_of_hour(hours), completed_ts=ts(end[:, -1])))
    logs = pd.DataFrame(dict(
        unit_id=np.repeat(unit_ids, S),
        station_id=np.tile(st_ids, n),
        shift=shift_codes.ravel(),
        queue_wait_sec=np.round(wait.ravel(), 2),
        start_ts=ts(start.ravel()),
        end_ts=ts(end.ravel()),
        cycle_time_sec=np.round(cyc.ravel(), 2),
        downtime_sec=np.round(down.ravel(), 2),
        downtime_reason=down_reason.ravel(),
        retry_flag=retry.ravel(),
    ))
    logs["operator_id"] = "OP-" + logs["station_id"] + "-" + logs["shift"]
    logs.insert(0, "log_id", np.arange(1, len(logs) + 1))

    # ---------------------------------------------------------------- inventory tables
    batches_df = pd.DataFrame(batches)
    batches_df["order_date"] = [(START + timedelta(days=int(d))).date() for d in batches_df.order_day]
    batches_df["received_date"] = [(START + timedelta(days=int(d))).date() for d in batches_df.receive_day]
    # batches ordered late in the window that have not arrived by the end are still open POs
    batches_df["status"] = np.where(batches_df.receive_day >= DAYS, "IN_TRANSIT", "RECEIVED")
    batches_df.loc[batches_df.status == "IN_TRANSIT", "received_date"] = None
    batches_df.loc[batches_df.status == "IN_TRANSIT", "actual_lead_time_days"] = None
    inv_df = pd.DataFrame(snaps)
    inv_df.insert(0, "snapshot_date", [(START + timedelta(days=int(d))).date() for d in inv_df.day])
    inv_df = inv_df.drop(columns="day")

    # ---------------------------------------------------------------- 4. lot genealogy
    trace_parts = []
    unit_batch_mult = {}
    for cid, _, station, qty, *_ in COMPONENTS:
        b = batches_df[(batches_df.component_id == cid) & (batches_df.status == "RECEIVED")]
        b = b.sort_values(["receive_day", "batch_id"])
        j = st_ids.index(station)
        use_day = (start[:, j] // 86400).astype(int)
        idx = np.searchsorted(b.receive_day.values, use_day, side="right") - 1
        idx = np.clip(idx, 0, len(b) - 1)
        trace_parts.append(pd.DataFrame(dict(unit_id=unit_ids, component_id=cid,
                                             batch_id=b.batch_id.values[idx], qty=qty)))
        unit_batch_mult[cid] = b.quality_multiplier.values[idx]
    trace_df = pd.concat(trace_parts, ignore_index=True)

    # ---------------------------------------------------------------- 5. inspections
    insp_rows = []
    rework_rng = rng
    for station, base_p in INSPECTION_BASE_FAIL.items():
        j = st_ids.index(station)
        sh = shift_codes[:, j]
        p = np.full(n, base_p)
        p *= np.where(sh == "C", 1.45, 1.0)
        for (sid_, shf) in NEW_OPERATORS:
            # a new operator upstream (or at the inspection station) raises defect risk
            jj = st_ids.index(sid_)
            if jj <= j:
                p *= np.where(shift_codes[:, jj] == shf, 1.25, 1.0)
        for cid in INSPECTION_COMPONENTS[station]:
            p *= unit_batch_mult[cid] ** 0.6
        # rushed work at the inspected step (cycle well under target) raises defects
        tgt = STATIONS[j][2]
        p *= np.where(cyc[:, j] < 0.85 * tgt, 1.5, 1.0)
        p = np.clip(p, 0, 0.6)
        fail1 = rng.random(n) < p

        codes = [d for d in DEFECT_CODES if d[3] == station]
        wts = np.column_stack([
            d[4] * (unit_batch_mult[d[5]] ** 1.5 if d[5] else np.ones(n)) for d in codes])
        if station == "S7":   # firmware failures concentrate on the S4 night-shift operator
            k = [d[0] for d in codes].index("D-FW")
            wts[:, k] *= np.where(shift_codes[:, st_ids.index("S4")] == "C", 2.0, 1.0)
        cum = np.cumsum(wts, axis=1)
        pick = (rng.random(n)[:, None] * cum[:, -1:] < cum).argmax(axis=1)
        code1 = np.array([codes[k][0] for k in pick])

        t1 = end[:, j]
        insp_rows.append(pd.DataFrame(dict(unit_id=unit_ids, station_id=station, attempt_no=1,
                                           inspection_ts=ts(t1), result=np.where(fail1, "FAIL", "PASS"),
                                           defect_code=np.where(fail1, code1, None),
                                           shift=sh)))
        # rework loop (off-line rework cell; does not block the line)
        idx = np.flatnonzero(fail1)
        t2 = t1[idx] + rework_rng.uniform(600, 2700, len(idx))
        fail2 = rework_rng.random(len(idx)) < 0.10
        insp_rows.append(pd.DataFrame(dict(unit_id=unit_ids[idx], station_id=station, attempt_no=2,
                                           inspection_ts=ts(t2), result=np.where(fail2, "FAIL", "PASS"),
                                           defect_code=np.where(fail2, code1[idx], None),
                                           shift=sh[idx])))
        idx3 = idx[fail2]
        t3 = t2[fail2] + rework_rng.uniform(900, 3600, len(idx3))
        fail3 = rework_rng.random(len(idx3)) < 0.30            # third failure -> scrap
        insp_rows.append(pd.DataFrame(dict(unit_id=unit_ids[idx3], station_id=station, attempt_no=3,
                                           inspection_ts=ts(t3), result=np.where(fail3, "FAIL", "PASS"),
                                           defect_code=np.where(fail3, code1[idx3], None),
                                           shift=sh[idx3])))
    insp_df = pd.concat(insp_rows, ignore_index=True).sort_values(["inspection_ts", "unit_id"])
    insp_df.insert(0, "inspection_id", np.arange(1, len(insp_df) + 1))
    insp_df["inspector_id"] = "QI-" + insp_df["station_id"] + "-" + insp_df["shift"]
    insp_df = insp_df.drop(columns="shift")

    scrapped = set(insp_df.loc[(insp_df.attempt_no == 3) & (insp_df.result == "FAIL"), "unit_id"])
    units_df["final_disposition"] = np.where(units_df.unit_id.isin(scrapped), "SCRAPPED", "SHIPPED")

    # ---------------------------------------------------------------- write
    batches_df = batches_df.drop(columns=["order_day", "receive_day"])
    tables = dict(stations=stations_df, suppliers=suppliers_df, components=components_df,
                  defect_codes=defect_df, units=units_df, assembly_logs=logs,
                  supplier_batches=batches_df, component_inventory=inv_df,
                  unit_component_trace=trace_df, quality_inspections=insp_df)
    for name, df in tables.items():
        df.to_parquet(out / f"{name}.parquet", index=False)
        if verbose:
            print(f"{name:22s} {len(df):>9,d} rows")
    if verbose:
        print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/raw")
