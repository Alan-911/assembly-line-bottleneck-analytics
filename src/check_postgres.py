"""Portability check: run the same schema and SQL files on PostgreSQL and compare every result set
with the DuckDB output in outputs/.

Needs a reachable PostgreSQL (libpq env vars: PGHOST, PGPORT, PGUSER, PGDATABASE) and psycopg 3.
Usage:  python check_postgres.py data/raw outputs
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg

ROOT = Path(__file__).resolve().parent.parent
LOAD_ORDER = ["stations", "suppliers", "components", "defect_codes", "units", "assembly_logs",
              "supplier_batches", "component_inventory", "unit_component_trace",
              "quality_inspections"]
INT_TYPES = {"integer", "bigint", "smallint"}


def load(conn, raw: Path) -> None:
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
        cur.execute((ROOT / "sql" / "00_schema.sql").read_text())
        for t in LOAD_ORDER:
            cur.execute("SELECT column_name, data_type FROM information_schema.columns "
                        "WHERE table_name = %s ORDER BY ordinal_position", [t])
            cols = cur.fetchall()
            df = pd.read_parquet(raw / f"{t}.parquet")[[c for c, _ in cols]]
            for c, typ in cols:              # pandas turns nullable ints into floats: undo that
                if typ in INT_TYPES and pd.api.types.is_float_dtype(df[c]):
                    df[c] = df[c].astype("Int64")
            buf = io.StringIO()
            df.to_csv(buf, index=False, header=False)
            with cur.copy(f"COPY {t} ({', '.join(c for c, _ in cols)}) FROM STDIN WITH (FORMAT csv)") as cp:
                cp.write(buf.getvalue())
            cur.execute(f"SELECT count(*) FROM {t}")
            print(f"loaded {t:22s} {cur.fetchone()[0]:>9,d}")
        cur.execute("ANALYZE")
    conn.commit()


def normalize(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Make DuckDB-CSV and Postgres results comparable. Timestamps/dates/booleans/text become
    canonical text; numbers become float. Rows are sorted on the text columns plus numbers rounded
    to 6 significant digits (sort key only). Returns (frame, numeric columns)."""
    out, numeric = pd.DataFrame(index=df.index), []
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s):
            s = s.astype(object).map(lambda x: None if pd.isna(x) else str(x))
        num = pd.to_numeric(s, errors="coerce")
        if s.notna().sum() and num.notna().sum() == s.notna().sum() and s.dtype != bool:
            out[c] = num.astype(float)
            numeric.append(c)
        else:
            out[c] = s.map(lambda x: "" if x is None or (isinstance(x, float) and np.isnan(x))
                           else str(x).lower().replace(" 00:00:00", "").replace(".000", ""))
    key = out.copy()
    for c in numeric:
        key[c] = out[c].map(lambda x: "" if pd.isna(x) else f"{x:.6g}")
    order = key.sort_values(list(key.columns)).index
    return out.loc[order].reset_index(drop=True), numeric


def differing_rows(a: pd.DataFrame, b: pd.DataFrame, numeric: list[str]) -> tuple[int, list[str]]:
    """Numbers equal within 1e-9 relative tolerance; everything else exactly."""
    bad, cols = np.zeros(len(a), bool), []
    for c in a.columns:
        if c in numeric:
            x, y = a[c].to_numpy(float), pd.to_numeric(b[c], errors="coerce").to_numpy(float)
            d = ~(np.isclose(x, y, rtol=1e-9, atol=1e-9) | (np.isnan(x) & np.isnan(y)))
        else:
            d = (a[c] != b[c]).to_numpy()
        if d.any():
            cols.append(c)
        bad |= d
    return int(bad.sum()), cols


def main(raw_dir: str, out_dir: str) -> None:
    raw, out = Path(raw_dir), Path(out_dir)
    failures = 0
    with psycopg.connect() as conn:
        t0 = time.time()
        load(conn, raw)
        print(f"load {time.time() - t0:.1f}s; server {conn.info.server_version}")
        for f in sorted((ROOT / "sql").glob("[0-9][0-9]_*.sql")):
            if f.name.startswith("00_"):
                continue
            q0 = time.time()
            try:
                with conn.cursor() as cur:
                    cur.execute(f.read_text())
                    pg = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
            except Exception as e:                       # report and keep going
                conn.rollback()
                print(f"FAIL  {f.stem:30s} {type(e).__name__}: {str(e).splitlines()[0]}")
                failures += 1
                continue
            dk = pd.read_csv(out / f"{f.stem}.csv")
            if list(dk.columns) != list(pg.columns):
                status = f"DIFF  columns {list(pg.columns)}"
            elif dk.shape != pg.shape:
                status = f"DIFF  shape duckdb {dk.shape} vs postgres {pg.shape}"
            else:
                (a, numeric), (b, _) = normalize(dk), normalize(pg)
                bad, cols = differing_rows(a, b, numeric)
                status = "OK  " if bad == 0 else f"DIFF  {bad} of {len(a)} rows differ in {cols[:4]}"
            failures += not status.startswith("OK")
            print(f"{status[:4]}  {f.stem:30s} {len(pg):>6,d} rows {time.time() - q0:5.2f}s {status[4:]}")
    print("ALL MATCH" if failures == 0 else f"{failures} file(s) need attention")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) >= 3 else ["data/raw", "outputs"]))
