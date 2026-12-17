# Assembly Line & Supply Chain Bottleneck Analytics

**Goal.** This project finds the production bottlenecks, station-level cycle-time variance, quality losses and inventory stockout risk on a multi-stage hardware assembly line. It then tests whether better reorder points would cut stockout downtime.

**Stack.** Python (NumPy/pandas) simulates the data. DuckDB runs the SQL (CTEs and window functions). The same schema and all 13 queries were also run on **PostgreSQL 17** and give identical results (`src/check_postgres.py`, log in `outputs/postgres_check.txt`). A self-contained HTML dashboard holds the interactive views, and the CSV extracts in `outputs/` are ready for Tableau or Power BI.

> All data is **synthetic**. The simulator plants known problems, and `src/validate.py` checks that the SQL finds them without reading the hidden parameters (see *Validation*).

## Results (seed 20261217, 90 days, 24/7, 3 shifts)

| Question | Answer |
|---|---|
| Where is the bottleneck? | **S4 Firmware Flash** (28.5% of line-delay hours) and **S7 Functional Test** (23.8%) together cause **52.3%** of line delay. They run at 94.7% / 93.0% utilization, with cycle-time CV of 29% vs 9–13% at the other stations and a 47–55 min average queue in front of each. |
| What is in that delay? | At S4/S7 combined, 45% of the delay is ordinary cycle overrun, 38% is retries and re-tests (7.1% / 6.2% of units) and 17% is equipment faults. |
| Quality | Unit first-pass yield is **88.4%** (S3 AOI 96.6%, S7 functional test 93.8%, S8 final QC 97.6%). Work done on the night shift fails S7 at **9.7% vs 4.5%** on the day shift (1.6× the station average). |
| Defect Pareto | 9 of 14 defect codes make up 80% of first-attempt failures. Solder bridge (15.9%), firmware checksum (12.4%) and battery voltage (10.6%) lead. |
| Supplier batches | 15 batches were flagged (z ≥ 3). The worst battery-pack batch had 7.2× the component's normal defect rate. |
| Suppliers | 3 of 6 suppliers deliver later than quoted: Lumen Circuit +5.9 d (late on 85% of POs), Torvex Motion +3.6 d, Voltaic Cell Works +1.8 d. |
| Stockouts | The current reorder points use **quoted** lead times. They caused 186 h of component shortage and 84 emergency expedites in 90 days. On the last day, 6 of 12 components will run out before their next receipt. |
| What-if (out of sample) | Basing reorder points on **actual** mean lead times cuts projected stockout downtime by **20%** for +24% average inventory value. Adding a 95% service-level safety stock cuts it by **62%** for +57% inventory. |

The what-if is a replay, not a measured saving. Reorder points are estimated on days 1–45 and switched on for days 46–90. Both policies face the same pre-drawn lead times and expedite delays. In-sample (fitted and scored on all 90 days), the gain looks much bigger (−95%), which is why the out-of-sample number is the one to quote. The full trade-off curve is in `outputs/whatif_service_level_sweep.csv`.

## Robustness: 1,000 simulated quarters

The table above comes from one random draw. `src/monte_carlo.py` reruns the whole pipeline on 1,000 independently drawn 90-day worlds. Each world re-draws cycle times, faults, lead times and batch quality but keeps the same planted structure, and runs the same SQL files plus the out-of-sample replay. The runs are spread over 15 CPU cores (160 s on a 16-core server). Results are in `outputs/monte_carlo_summary.json` and `monte_carlo_runs.csv`.

| Metric | Median | 95% of runs |
|---|---:|---:|
| Line delay from S4 + S7 | **51%** | 49% – 53% (same two stations in 100% of runs) |
| Unit first-pass yield | 87.5% | 83.3% – 89.9% |
| Stockout downtime, reorder on actual mean lead time | **−15%** | −40% – +14% (helps in 83% of runs) |
| Inventory value, same policy | +16% | +2% – +30% |
| Stockout downtime, 95% service-level reorder point | **−56%** | −76% – −34% (helps in 100% of runs) |
| Inventory value, same policy | +53% | +32% – +80% |

The −20% from the single run is on the favourable side. The robust claim is about −15%, and the mean-lead-time fix alone does not always pay off. The 95% service-level policy reliably cuts downtime, but at a large inventory cost.

The late-supplier check (`slip ≥ 1 day`) matches the planted set in 67% of runs. Most of the misses are false alarms on SUP-01 and SUP-03: they were built 0.5 days late, and with about 10 orders in 90 days they cross the 1-day line by chance. SUP-05 (+2 days planted) is missed in about 7% of runs. Those suppliers really are slightly late, and the reorder-point formula uses actual lead times anyway, so the false alarms don't change the alerts.

## Data model (10 tables)

| Table | Rows | Grain |
|---|---:|---|
| `stations` | 8 | station, target cycle time, inspection point |
| `suppliers` | 6 | supplier, quoted lead time |
| `components` | 12 | component, consuming station, supplier, current reorder point / order qty |
| `defect_codes` | 14 | code, category, station that detects it, linked component |
| `units` | 50,167 | one unit build: release / completion time, disposition |
| `assembly_logs` | 401,336 | unit × station: queue wait, start/end, cycle time, downtime + reason, retry, operator |
| `quality_inspections` | 157,138 | inspection attempt at S3 / S7 / S8: result, defect code |
| `supplier_batches` | 172 | purchase order / lot: quoted vs actual lead time, expedited |
| `component_inventory` | 1,080 | component × day: on hand, received, consumed, on order, shortage minutes |
| `unit_component_trace` | 602,004 | lot genealogy: which batch each unit consumed |

How the line is simulated: one unit is released every ~155 s and flows through 8 stations in series (tandem-queue recursion). Equipment faults and material-shortage windows stop a station. The inventory is a daily (s, Q) simulation per component, and when a component runs out, an expedite arrives within 2–6 h. Schema: `sql/00_schema.sql`.

## SQL (`sql/`)

| File | What it computes | Techniques |
|---|---|---|
| `01_station_kpis` | mean/SD/CV/p95 cycle, wait, utilization, retry rate | CTE, `percentile_cont`, `RANK` |
| `02_rolling_cycle_variance` | 500-unit rolling mean/SD/CV, inter-departure and idle time, day-over-day SD change | `ROW_NUMBER`, `LAG`, `LEAD`, `ROWS BETWEEN 499 PRECEDING` |
| `03_control_chart` | hourly X-bar chart, Phase-I limits from first 14 days, WE rule 1 + run-of-8 | CTEs, windowed `SUM` |
| `04_control_summary` | % hours out of control per station and shift | CTE |
| `05_line_delay_attribution` | delay hours by station × cause, share and cumulative share | `ROW_NUMBER`, running `SUM() OVER` |
| `06_fpy` | unit FPY, rolled throughput yield, FPY by station / shift / variant | `ROW_NUMBER` first attempt, `bool_and`, `exp(sum(ln))` |
| `07_fpy_shift_station` | defect rate per station × shift, lift vs station | `SUM() OVER (PARTITION BY)` |
| `08_defect_pareto` | Pareto with shift split and A/B/C class | running `SUM() OVER`, `FILTER` |
| `09_supplier_batch_quality` | defect rate per supplier batch vs component, binomial z-score | lot genealogy join, window baseline |
| `10_supplier_lead_time` | quoted vs actual lead time, slip, late rate, order cadence | `LAG`, `percentile_cont` |
| `11_reorder_alerts` | recommended ROP = d·L + z·√(L·σd² + d²·σL²), status per component | CTEs |
| `12_stockout_impact` | stockout days/hours, expedites, inventory value | window share |
| `13_daily_trend` | daily output, flow time, FPY, stop hours, 7-day rolling | named `WINDOW` |

## Dashboard

`dashboard/index.html` is one self-contained file (data inlined, opens offline). It contains:
- line-delay hours by station and cause (stacked bars)
- an hourly **cycle-time control chart** per station, with hover and a rolling SD
- a **defect Pareto** with a shift filter and the 80% cut line
- FPY by shift and the flagged supplier batches
- the **reorder-point alert table**, filterable by status
- a supplier lead-time dot plot and daily stop hours
- the what-if trade-off curve

**Tableau Public:** `tableau/data/` holds 14 flat, Tableau-ready extracts (row-level inspections, unit FPY, purchase orders and daily inventory, so filters and table calculations work in Tableau). [`tableau/BUILD_GUIDE.md`](tableau/BUILD_GUIDE.md) walks through three dashboards sheet by sheet, with the exact calculated fields and the number each sheet should show. The CSVs in `outputs/` are the raw result sets of the SQL files, for Power BI or other tools.

## Run it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
bash run_all.sh        # generate → DuckDB + 13 queries → what-if → validation → Monte Carlo → dashboard
SKIP_MC=1 bash run_all.sh   # ~10 s without the 1,000-run Monte Carlo (~3 min on 15 cores)
```

The data is generated locally (16 MB of Parquet plus the DuckDB file), so nothing is downloaded and `data/` is not committed.

To check the SQL on PostgreSQL, point the libpq variables at any PostgreSQL 13+ database you can write to (the check drops and recreates its `public` schema, so use a scratch database):

```bash
pip install "psycopg[binary]"
PGHOST=... PGPORT=... PGDATABASE=scratch python src/check_postgres.py data/raw outputs   # prints ALL MATCH
```

## Validation

`outputs/validation.json` compares the analysis with the planted ground truth:
- bottlenecks planted S4, S7 → found S4, S7
- late suppliers planted SUP-02/04/05 → found SUP-02/04/05
- bad supplier batches: 7 of 9 found (recall 78%), precision 47%. Some flagged batches are moderately worse than average but below the "bad" cut-off used for the check.
- the night shift has the lowest FPY → yes

## Limits

- The data is simulated. The planted effect sizes set the headline numbers, so these show the method working, not facts about a real line.
- Rework happens in an off-line cell and does not feed back into line timing.
- Consumption is booked on the release day. Demand is almost flat because the line runs at a fixed takt, so the safety stock is driven mostly by lead-time variance.
- Shortage hours in the what-if are component-hours. Two components short at the same station at the same time count twice.
