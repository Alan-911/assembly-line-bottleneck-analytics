"""Load the Parquet extracts into a DuckDB database with the relational schema, run every analysis
query in sql/, and write each result to outputs/<query>.csv (Tableau / Power BI ready).

Usage:  python build_db.py data/raw data/assembly.duckdb outputs
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
LOAD_ORDER = ["stations", "suppliers", "components", "defect_codes", "units", "assembly_logs",
              "supplier_batches", "component_inventory", "unit_component_trace",
              "quality_inspections"]


def main(raw_dir: str, db_path: str, out_dir: str) -> None:
    t0 = time.time()
    raw, out = Path(raw_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    Path(db_path).unlink(missing_ok=True)
    con = duckdb.connect(db_path)
    con.execute((ROOT / "sql" / "00_schema.sql").read_text())
    for t in LOAD_ORDER:
        cols = [r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()]
        con.execute(f"INSERT INTO {t} ({', '.join(cols)}) "
                    f"SELECT {', '.join(cols)} FROM read_parquet('{(raw / f'{t}.parquet').as_posix()}')")
        print(f"loaded {t:22s} {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]:>9,d}")

    for f in sorted((ROOT / "sql").glob("[0-9][0-9]_*.sql")):
        if f.name.startswith("00_"):
            continue
        q0 = time.time()
        df = con.execute(f.read_text()).df()
        df.to_csv(out / f"{f.stem}.csv", index=False)
        print(f"{f.stem:32s} {len(df):>7,d} rows  {time.time() - q0:5.2f}s")
    con.close()
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main(*(sys.argv[1:4] if len(sys.argv) >= 4 else ["data/raw", "data/assembly.duckdb", "outputs"]))
