# Tableau Public build guide

This guide rebuilds the project dashboard in **Tableau Public** from the CSV extracts in `tableau/data/`. It takes about an hour. You end up with three dashboards: **Bottlenecks**, **Quality** and **Supply chain**. Each sheet below lists the number it should show, so you can tell your build is right.

The extracts come from `python src/build_tableau_package.py data/assembly.duckdb outputs tableau/data` and are already in the repo. Every file is one flat data source with names already joined in, so you need no relationships or blends.

## 0. Setup

1. Install **Tableau Public** (free desktop app) and sign in.
2. **Connect → To a File → Text file** and open each CSV you need (you can add them one at a time as you build each sheet).
3. Field names: Tableau shows `share_of_delay` as **Share Of Delay**. The formulas below use that form. If your version keeps the underscores, type them that way instead.
4. Data types to check on the Data Source tab:
   - `hour_ts`, `inspection_ts` → **Date & Time**. `day`, `*_date` → **Date**.
   - `first_pass`, `flagged`, `is_bottleneck`, `rule1_out_of_control`, `stockout_flag`, `expedited` → **Boolean**. If Tableau reads them as strings, change the type.
   - Ids (`inspection_id`, `unit_id`, `z`) → Dimension.
5. Colours, to match the HTML dashboard. Edit them under **Color → Edit Colors**:
   - Delay causes: Cycle overrun `#257DE0`, Retry / re-test `#F47230`, Equipment fault `#00B894`, Material shortage `#F2A600`
   - Status: Critical `#DC3C3D`, Reorder now `#F18A59`, Watch `#FBB315`, OK `#0AAC23`. Always show the status text next to the colour, never colour alone.
   - Everything else: black / grey, with one accent `#257DE0`.

Design rules used throughout: **no dual-scale axes** (two measures with different units go in two charts), sort bars by value, label selectively, and keep tooltips on.

| File | Rows | Used by |
|---|---:|---|
| `station_summary.csv` | 8 | KPI tiles, station table |
| `station_delay_long.csv` | 32 | Delay by station |
| `control_chart_hourly.csv` | 16,828 | Control chart |
| `rolling_variance_daily.csv` | 728 | Rolling SD |
| `inspections_first_attempt.csv` | 150,501 | Pareto, FPY heat map |
| `unit_fpy.csv` | 50,167 | Unit FPY tile and trend |
| `supplier_batch_quality.csv` | 165 | Flagged batches |
| `purchase_orders.csv` | 160 | Lead-time box plot |
| `supplier_lead_time.csv` | 6 | Quoted lead time reference |
| `reorder_alerts.csv` | 12 | Alert table |
| `inventory_daily.csv` | 1,080 | On hand vs reorder point |
| `daily_trend.csv` | 91 | Daily stop hours (optional) |
| `whatif_service_level.csv` | 14 | What-if trade-off |
| `monte_carlo_runs.csv` | 1,000 | Robustness histogram |

## 1. Parameters (create once)

| Parameter | Type | Values | Default |
|---|---|---|---|
| **p Station** | String, List | S1, S2, S3, S4, S5, S6, S7, S8 | S4 |
| **p Component** | String, List | C01 … C12 (Add values from → `inventory_daily` Component Id) | C08 |

Right-click each one and choose **Show Parameter** when you build the dashboards.

---

## Dashboard 1: Bottlenecks

### Sheet "KPI – Bottleneck share" (`station_summary`)
- Calculated field **Top-2 Delay Share**: `SUM(IIF([Is Bottleneck], [Share Of Delay], 0))`
- Put it on **Text** and format as a percentage with 0 decimals. Use a large font (36–48 pt).
- ✔ Shows **52%**.

Make three more tiles the same way:
| Tile | Source | Formula | Check |
|---|---|---|---|
| Unit first-pass yield | `unit_fpy` | `AVG(INT([First Pass]))` | **88.4%** |
| Stockout downtime | `inventory_daily` | `SUM([Shortage H])` | **185.7 h** |
| Robust bottleneck share | `monte_carlo_runs` | `MEDIAN([Top2 Share])` | **51%** (caption: "median of 1,000 simulated runs") |

### Sheet "Delay by station" (`station_delay_long`)
1. **Rows:** Station. Sort it by the field **Total Delay H**, Descending.
2. **Columns:** SUM(Delay Hours).
3. **Color:** Cause. In the colour legend, sort by Cause Order and apply the cause colours from step 0.
4. **Label:** Make a calc **Bar Label** = `STR(ROUND(MAX([Total Delay H]),0)) + " h · " + STR(ROUND(MAX([Share Of Delay])*100,1)) + "%"`. Put it on Label, choose "Label only the end of each line/bar" (Marks → Label → Selected → Line ends), or use a second sheet for the totals.
5. **Tooltip:** Station, Cause, SUM(Delay Hours).
- ✔ S4 Firmware Flash & Provision **309 h · 28.5%**, S7 Functional Test & Calib. **258 h · 23.8%**, then S5 119 h.

### Sheet "Control chart" (`control_chart_hourly`)
1. Calc **Station Selected** = `[Station Id] = [p Station]`. Put it on **Filters** and keep True.
2. **Columns:** Hour Ts → right-click → **Exact Date**, **Continuous**.
3. **Rows:** Measure Values. In the Measure Values card, keep only AVG(Xbar), AVG(Ucl), AVG(Lcl), AVG(Center). Marks: **Line**. All four are seconds, so they share one axis.
4. **Color:** Measure Names. Xbar `#257DE0`; Ucl/Lcl grey `#8A8A8A`; Center black. For Ucl/Lcl choose **Path → Line pattern → dashed** (Tableau 2023.2+).
5. Out-of-control points: calc **OOC Point** = `IF [Rule1 Out Of Control] THEN [Xbar] END`. Drag it onto **Rows** to the right of Measure Values, make it a **Dual Axis**, then **Synchronize Axis**. The scale stays the same (seconds), so this is not a dual-scale chart. Set the marks to **Circle**, colour `#DC3C3D`, size small, and hide the right axis header.
6. Title: `Cycle-time control chart – <p Station>` (Insert → Parameters → p Station).
7. **Tooltip:** Hour Ts, Xbar, N, Lcl–Ucl, Shift.
- ✔ For S4: **55** red points (out of control). The centre line is flat and the limits move slightly with each hour's sample size. For S2: 85 red points.

### Sheet "Rolling SD" (`rolling_variance_daily`)
- Filter: calc `[Station Id] = [p Station]` = True. Columns: Day (exact, continuous). Rows: AVG(Roll Sd Sec). Line `#257DE0`.
- ✔ S4 moves between about **36 and 47 s** (mean 41 s); S8 stays around 9 s.

### Sheet "Station table" (`station_summary`)
- Rows: Sequence No (hidden), Station. Use Measure Names / Measure Values with Target Cycle Sec, Mean Cycle Sec, Sd Cycle Sec, Retry Rate, Utilization, Mean Wait Min, Total Delay H.
- Calc **Bottleneck Row** = `IIF([Is Bottleneck], "Bottleneck", "")`. Put it on Color with Bottleneck = mint `#B8F5D0`, else white.
- ✔ S4 utilization **94.7%**, mean wait **55.0 min**; S7 93.0%, 47.4 min.

### Layout
Size **Fixed 1200 × 1000** (add a Phone layout later). Top row: the 4 KPI tiles. Left (60%): Delay by station. Right (40%): Station table. Bottom: p Station control, then the Control chart and Rolling SD below it. Dashboard title: **"Firmware Flash and Functional Test are the bottlenecks"**.

Optional action: **Dashboard → Actions → Change Parameter**. Source sheet Delay by station, target parameter p Station, field Station Id. Clicking a bar then switches the control chart to that station.

---

## Dashboard 2: Quality

### Sheet "Defect Pareto" (`inspections_first_attempt`)
1. Filter **Result** = FAIL.
2. **Columns:** Defect. Sort by Count of Inspection Id, Descending (Sort → Field → Inspection Id → Count).
3. **Rows:** CNT(Inspection Id).
4. Table calculations, all **Compute Using → Table (across)**:
   - **Defect Count** = `COUNT([Inspection Id])`
   - **Pct Of Defects** = `COUNT([Inspection Id]) / TOTAL(COUNT([Inspection Id]))`
   - **Cumulative Pct** = `RUNNING_SUM(COUNT([Inspection Id])) / TOTAL(COUNT([Inspection Id]))`
   - **Pareto Class** = `IF [Cumulative Pct] - [Pct Of Defects] < 0.8 THEN "A – vital few" ELSEIF [Cumulative Pct] - [Pct Of Defects] < 0.95 THEN "B" ELSE "C" END`
5. **Color:** Pareto Class (A = black `#111111`, B/C = grey `#BDBDBD`).
6. **Label:** Cumulative Pct (percentage, 0 decimals). This replaces the usual second-axis line, which would need a second scale.
7. **Filter:** Shift → Show Filter (single value list, include "All"). The cumulative percentages recalculate per shift.
8. Optional 80% marker: add a separate sheet with Defect on Columns and **Cumulative Pct** as a line (one axis, 0–100%), with a constant reference line at 0.8. Place it directly under the bars with the same column widths.
- ✔ Total **6,036** first-attempt failures. Solder bridge **957 (15.9%)**, Firmware checksum failure 746, Battery voltage out of range 640. **9 of 14** codes are class A.

### Sheet "FPY heat map" (`inspections_first_attempt`, no Result filter)
- Calc **FPY** = `SUM(IIF([Result] = "PASS", 1, 0)) / COUNT([Inspection Id])` (format %, 1 decimal).
- Rows: Inspection Point. Columns: Shift. Marks: **Square**. Color: FPY, using a sequential single-hue palette, **reversed** so low yield is darker. Label: FPY.
- ✔ S7 × C (22-06) = **90.3%** (the worst cell). S7 × A = 95.5%. Overall by shift: A 96.9%, B 96.5%, C 94.2%. By station: S3 96.6%, S7 93.8%, S8 97.6%.

### Sheet "Unit FPY trend" (`unit_fpy`)
- Columns: Completed Date (exact, continuous). Rows: `AVG(INT([First Pass]))` as a line.
- Add **7-day FPY** = `WINDOW_AVG(AVG(INT([First Pass])), -6, 0)` as a darker line. Use Measure Values so both lines share one axis.
- ✔ Hovers around **88%**. Overall unit FPY 88.4%.

### Sheet "Flagged supplier batches" (`supplier_batch_quality`)
- Filter Flagged = True. Rows: Batch Id, Component Name, Supplier Name. Text: Units, Defect Rate, Component Rate, Lift.
- Sort by Lift, Descending. Colour Lift with a single-hue ramp.
- ✔ **15** flagged batches. Top: B-C09-006 Battery Pack, Voltaic Cell Works, lift **7.2×** (9.1% vs 1.3%).

### Layout
Shift filter at the top. Apply it to Pareto, FPY heat map and Unit FPY trend: on the filter card choose **Apply to Worksheets → Selected**. Use the Pareto as the large left panel, with the heat map and trend on the right and the batches table across the bottom. Title: **"9 of 14 defect causes make up 80% of failures"**.

---

## Dashboard 3: Supply chain

### Sheet "Reorder alerts" (`reorder_alerts`)
- Rows: Status Rank (hidden, discrete), Status, Component Id, Component Name, Supplier Id.
- Text columns (Measure Values): On Hand, Days Of Cover, Days To Next Receipt, Current Rop, Recommended Rop, Rop Gap Days.
- **Color:** Status, with the status colours from step 0. Show the status text in its column so the colour is never the only signal.
- Show a filter on Status.
- ✔ **6 Critical**, 2 Reorder now, 2 Watch, 2 OK. The first row is C08 ESC Board: 2 units on hand, 0.0 days of cover, next receipt in 3 days, recommended reorder point 11,845 vs current 7,246.

### Sheet "On hand vs reorder point" (`inventory_daily`)
- Filter: `[Component Id] = [p Component]` = True.
- Columns: Snapshot Date (exact, continuous). Rows: Measure Values = AVG(Closing On Hand), AVG(Current Rop), AVG(Recommended Rop). Use lines: on-hand in black, current ROP in grey dashed, recommended ROP in `#257DE0` dashed. All are units, so they share one axis.
- Stockout days: calc **Stockout Marker** = `IF [Stockout Flag] THEN 0 END`, as a synchronized dual axis with red circles on the zero line.
- **Dashboard action:** Change Parameter, from Reorder alerts → p Component (field Component Id). Clicking an alert row then shows that component's history.
- ✔ C08: on hand repeatedly falls to zero, with **9 stockout days** marked (C09 Battery Pack has 13).

### Sheet "Supplier lead time" (`purchase_orders`)
- Filter Expedited = False, Status = RECEIVED.
- Rows: Supplier Name. Columns: Actual Lead Time Days. Marks: **Circle** (one per PO, jittered by Batch Id on Detail). Add **Analytics → Box Plot**.
- Reference line: per cell, AVG(Quoted Lead Time Days), labelled "Quoted".
- Sort suppliers by AVG(Slip Days), Descending.
- ✔ Lumen Circuit Co.: quoted 14 d, actual mean **19.9 d**. Torvex Motion: 12 → 15.6 d. Voltaic Cell Works: 9 → 10.8 d. The other three are within half a day.

### Sheet "What-if trade-off" (`whatif_service_level`)
- Rows: Policy (sort by Z, ascending). Columns: SUM(Value) (format %, 0 decimals). Color: Metric (Stockout downtime change `#257DE0`, Inventory value change `#F47230`). Put Metric on Rows after Policy so the bars sit side by side. Label: Value.
- ✔ Mean lead time only: **−20% / +24%**. 95% service level: **−62% / +57%**.
- Caption: "Out-of-sample replay: reorder points fitted on days 1–45 and scored on days 46–90. Projections, not measured savings."

### Sheet "Robustness" (`monte_carlo_runs`)
- Right-click Shortage Change Z0 → Create → **Bins** (size 0.025). Columns: the bin. Rows: CNT(Seed). Bars in grey.
- Reference line (Analytics → Reference Line, Table) at the **Median** of Shortage Change Z0, labelled "median".
- ✔ Median **−15%**; 83% of runs fall below zero. Build a second copy for Shortage Change Z1 645: median −56%, every run below zero.

### Layout
Use the alert table as the full-width top band, with the p Component control and On hand vs reorder point under it. At the bottom, place Supplier lead time on the left, and What-if with Robustness on the right. Title: **"6 of 12 components will run out before stock arrives"**.

---

## 4. Story and publishing

1. Optional: **Story → New Story** with three story points, one per dashboard, each with its title as the caption.
2. **File → Save to Tableau Public As…** with the name "Assembly Line & Supply Chain Bottleneck Analytics".
3. On the Tableau Public page, add a description. You can use the first paragraph of the README, plus "Synthetic data; SQL validated on DuckDB and PostgreSQL."
4. Copy the link into `README.md` (Dashboard section) and onto your resume.

## Checklist before publishing

- [ ] All ✔ numbers above match.
- [ ] No chart has two axes with different units.
- [ ] Every status colour has its text label next to it.
- [ ] Every dashboard says the data is synthetic (a small caption is enough).
- [ ] Tooltips are on and readable; the date format is "Sep 1, 2026 14:00".
