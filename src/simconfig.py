"""Shared configuration and the inventory simulator.

Everything here is synthetic. The parameters below are the *hidden ground truth* that the SQL
analysis is supposed to rediscover (bottleneck stations, late suppliers, bad batches, a
weaker night shift). Keeping them in one place makes the generator and the what-if
reorder-point simulation use exactly the same world.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

SEED = 20261217
START = datetime(2026, 9, 1)          # first production day (00:00)
DAYS = 90                              # 24/7 line, three 8h shifts
RELEASE_SEC = 155.0                    # planned takt: one unit released every 155 s

# station_id, name, target cycle (s), mean actual (s), cv, retry prob, retry range (s),
# equipment faults per day, mean fault minutes, inspection point
STATIONS = [
    ("S1", "Chassis Prep",               110, 104, 0.10, 0.00, (0, 0),     0.6,  8, False),
    ("S2", "Wiring Harness Install",     120, 116, 0.12, 0.00, (0, 0),     0.6,  8, False),
    ("S3", "PCB Mount & AOI",            125, 121, 0.10, 0.00, (0, 0),     0.7,  9, True),
    ("S4", "Firmware Flash & Provision", 135, 131, 0.20, 0.07, (60, 160),  2.5, 12, False),
    ("S5", "Motor & ESC Assembly",       130, 124, 0.12, 0.00, (0, 0),     0.6,  8, False),
    ("S6", "Battery & BMS Integration",  128, 122, 0.11, 0.00, (0, 0),     0.6,  8, False),
    ("S7", "Functional Test & Calib.",   138, 129, 0.18, 0.06, (70, 170),  2.0, 15, True),
    ("S8", "Final QC & Pack",            105,  98, 0.09, 0.00, (0, 0),     0.5,  7, True),
]

SHIFTS = {"A": (6, 14), "B": (14, 22), "C": (22, 6)}
# operators who are newer on a station/shift: slower, noisier, more defects
NEW_OPERATORS = {("S4", "C"), ("S7", "C"), ("S2", "B")}

# supplier_id, name, country, quoted lead time (days), actual mean, actual sd,
# P(bad batch), bad-batch defect multiplier
SUPPLIERS = [
    ("SUP-01", "Kestrel Metals",      "CN", 10, 10.5, 1.5, 0.03, 1.8),
    ("SUP-02", "Lumen Circuit Co.",   "MY", 14, 18.0, 4.0, 0.10, 2.5),
    ("SUP-03", "Harbor Harness",      "MX",  7,  7.5, 1.0, 0.04, 1.8),
    ("SUP-04", "Torvex Motion",       "KR", 12, 16.0, 3.5, 0.05, 2.0),
    ("SUP-05", "Voltaic Cell Works",  "US",  9, 11.0, 2.5, 0.15, 3.0),
    ("SUP-06", "Northfold Packaging", "US",  4,  4.2, 0.8, 0.02, 1.5),
]

# component_id, name, consumed at station, qty per unit, supplier, unit cost ($), order cover (days)
COMPONENTS = [
    ("C01", "Chassis Frame",      "S1", 1, "SUP-01",  38.0, 14),
    ("C02", "Fastener Kit",       "S1", 1, "SUP-01",   2.4, 21),
    ("C03", "Wiring Harness",     "S2", 1, "SUP-03",  14.5, 10),
    ("C04", "Main PCB Assembly",  "S3", 1, "SUP-02", 112.0, 14),
    ("C05", "IMU Sensor Module",  "S3", 1, "SUP-02",  26.0, 14),
    ("C06", "GNSS Module",        "S3", 1, "SUP-02",  31.0, 14),
    ("C07", "BLDC Motor",         "S5", 4, "SUP-04",  22.0, 14),
    ("C08", "ESC Board",          "S5", 1, "SUP-04",  41.0, 14),
    ("C09", "Battery Pack",       "S6", 1, "SUP-05",  88.0, 10),
    ("C10", "BMS Board",          "S6", 1, "SUP-05",  19.0, 10),
    ("C11", "Shipping Carton",    "S8", 1, "SUP-06",   3.1,  7),
    ("C12", "Label Set",          "S8", 1, "SUP-06",   0.6, 14),
]

# defect_code, description, category, inspection station, base weight, linked component
DEFECT_CODES = [
    ("D-SB",  "Solder bridge",                 "Soldering",   "S3", 40, "C04"),
    ("D-MC",  "Missing / wrong component",     "Placement",   "S3", 18, None),
    ("D-TS",  "Tombstoned passive",            "Soldering",   "S3", 10, "C04"),
    ("D-MA",  "Misaligned IMU/GNSS module",    "Placement",   "S3",  8, "C05"),
    ("D-FW",  "Firmware checksum failure",     "Firmware",    "S7", 22, None),
    ("D-MT",  "Motor torque below spec",       "Electromech", "S7", 25, "C07"),
    ("D-SC",  "Sensor calibration drift",      "Calibration", "S7", 16, "C05"),
    ("D-CN",  "Connector not seated",          "Assembly",    "S7", 14, "C03"),
    ("D-BV",  "Battery voltage out of range",  "Power",       "S7", 18, "C09"),
    ("D-BM",  "BMS comms fault",               "Power",       "S7",  6, "C10"),
    ("D-CS",  "Cosmetic scratch / dent",       "Cosmetic",    "S8", 20, "C01"),
    ("D-LF",  "Loose fastener",                "Assembly",    "S8", 12, "C02"),
    ("D-LB",  "Label misprint",                "Packaging",   "S8",  6, "C12"),
    ("D-PK",  "Packaging damage",              "Packaging",   "S8",  5, "C11"),
]
INSPECTION_BASE_FAIL = {"S3": 0.025, "S7": 0.030, "S8": 0.015}
# components whose batch quality affects each inspection
INSPECTION_COMPONENTS = {
    "S3": ["C04", "C05", "C06"],
    "S7": ["C03", "C04", "C05", "C07", "C08", "C09", "C10"],
    "S8": ["C01", "C02", "C11", "C12"],
}

PLANNER_SAFETY_DAYS = 1.0   # current policy: ROP = demand x QUOTED lead time + 1 day of cover
EXPEDITE_HOURS = (2.0, 6.0)  # an emergency shipment closes a shortage within 2-6 h


def shift_of_hour(hour: np.ndarray) -> np.ndarray:
    return np.where((hour >= 6) & (hour < 14), "A", np.where((hour >= 14) & (hour < 22), "B", "C"))


@dataclass
class InventoryStreams:
    """Pre-drawn randomness so a policy change can be replayed against the same world."""
    lead_times: dict          # component_id -> array of actual lead-time draws (days, int)
    expedite_hours: dict      # component_id -> array of expedite delays (hours)
    batch_mult: dict          # component_id -> array of batch defect multipliers


def draw_inventory_streams(rng: np.random.Generator, n: int = 400) -> InventoryStreams:
    sup = {s[0]: s for s in SUPPLIERS}
    lt, ex, bm = {}, {}, {}
    for cid, _, _, _, sid, _, _ in COMPONENTS:
        _, _, _, _, mu, sd, p_bad, bad_mult = sup[sid]
        lt[cid] = np.maximum(1, np.rint(rng.normal(mu, sd, n))).astype(int)
        ex[cid] = rng.uniform(*EXPEDITE_HOURS, n)
        mult = rng.lognormal(0.0, 0.25, n)
        bad = rng.random(n) < p_bad
        mult[bad] *= bad_mult
        bm[cid] = mult
    return InventoryStreams(lt, ex, bm)


def simulate_inventory(daily_units: np.ndarray, rop: dict, order_qty: dict, init_on_hand: dict,
                       streams: InventoryStreams):
    """Daily (s, Q) inventory simulation per component.

    Receipts land at 00:00 of their arrival day. If a day's demand exceeds on-hand stock the
    line runs out partway through the day; an expedited shipment closes the gap after 2-6 h.
    Returns (snapshot_rows, batch_rows, shortage_windows).
    """
    sup = {s[0]: s for s in SUPPLIERS}
    snapshots, batches, windows = [], [], []
    for cid, _, station, qty, sid, _, _ in COMPONENTS:
        quoted = sup[sid][3]
        demand = daily_units * qty
        on_hand = float(init_on_hand[cid])
        pipeline = []           # (arrival_day, qty, batch_id)
        k_order = k_exp = 0
        # opening stock is batch 0, received before the window
        batches.append(dict(batch_id=f"B-{cid}-000", component_id=cid, supplier_id=sid,
                            order_day=-quoted - 1, receive_day=-1, qty=int(on_hand),
                            quoted_lead_time_days=quoted, actual_lead_time_days=quoted,
                            expedited=False, quality_multiplier=1.0))
        for d in range(len(daily_units)):
            received = 0
            for arr in [p for p in pipeline if p[0] == d]:
                received += arr[1]
                pipeline.remove(arr)
            on_hand += received
            opening = on_hand
            dem = float(demand[d])
            shortage_min = 0.0
            if dem > on_hand:
                runout = on_hand / dem if dem else 1.0
                hours = streams.expedite_hours[cid][k_exp % len(streams.expedite_hours[cid])]
                shortage_min = min((1 - runout) * 1440.0, hours * 60.0)
                exp_qty = int(np.ceil(dem - on_hand + dem))     # cover gap + one day
                k_exp += 1
                bid = f"B-{cid}-X{k_exp:02d}"
                batches.append(dict(batch_id=bid, component_id=cid, supplier_id=sid,
                                    order_day=d, receive_day=d, qty=exp_qty,
                                    quoted_lead_time_days=0, actual_lead_time_days=0,
                                    expedited=True, quality_multiplier=1.0))
                on_hand += exp_qty
                received += exp_qty
                start = d * 86400 + runout * 86400
                windows.append((station, start, start + shortage_min * 60, "MATERIAL_SHORTAGE", cid))
            on_hand -= dem
            position = on_hand + sum(p[1] for p in pipeline)
            ordered = 0
            # rop may be a constant or a per-day array (policy switch mid-window)
            r = rop[cid][d] if np.ndim(rop[cid]) else rop[cid]
            if position <= r:
                lt = int(streams.lead_times[cid][k_order % len(streams.lead_times[cid])])
                q = int(order_qty[cid])
                k_order += 1
                bid = f"B-{cid}-{k_order:03d}"
                pipeline.append((d + lt + 1, q, bid))
                batches.append(dict(batch_id=bid, component_id=cid, supplier_id=sid,
                                    order_day=d, receive_day=d + lt + 1, qty=q,
                                    quoted_lead_time_days=quoted, actual_lead_time_days=lt,
                                    expedited=False,
                                    quality_multiplier=float(streams.batch_mult[cid][k_order % 400])))
                ordered = q
            snapshots.append(dict(day=d, component_id=cid, opening_on_hand=int(round(opening)),
                                  received_qty=int(received), consumed_qty=int(dem),
                                  closing_on_hand=int(round(on_hand)),
                                  on_order_qty=int(sum(p[1] for p in pipeline)),
                                  order_placed_qty=ordered,
                                  stockout_flag=shortage_min > 0,
                                  shortage_minutes=round(shortage_min, 1)))
    return snapshots, batches, windows
