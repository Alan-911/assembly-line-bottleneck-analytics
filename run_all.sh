#!/usr/bin/env bash
# Full pipeline: generate data -> build DuckDB + run SQL -> what-if -> validation -> dashboard data.
# Run from the project root:  bash run_all.sh   (expects .venv with requirements.txt installed)
set -euo pipefail
cd "$(dirname "$0")"
PY=${PY:-.venv/bin/python}
cd src
../$PY generate_data.py ../data/raw
../$PY build_db.py ../data/raw ../data/assembly.duckdb ../outputs
../$PY whatif_reorder.py ../data/assembly.duckdb ../outputs
../$PY validate.py ../data/assembly.duckdb ../outputs
[ "${SKIP_MC:-0}" = 1 ] || ../$PY monte_carlo.py ../outputs "${MC_REPS:-1000}"   # ~3 min on 15 cores
../$PY build_dashboard.py ../outputs ../dashboard
../$PY build_tableau_package.py ../data/assembly.duckdb ../outputs ../tableau/data
