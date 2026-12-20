#!/usr/bin/env python3
"""Build a local SQLite database (trains.db) from data/*.csv.gz.

Usage:  python build_db.py [data_dir] [db_file]
The database is rebuilt from scratch each time. Do not commit it to git.
"""
import csv
import gzip
import sqlite3
import sys
from pathlib import Path

data_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "data")
db_file = Path(sys.argv[2] if len(sys.argv) > 2 else "trains.db")

TEXT = ["kind", "eva", "station", "journey_id", "service_date", "description",
        "description_at_start", "category", "train_number", "line", "operator_id",
        "scheduled", "actual", "time_type", "platform_scheduled", "platform_actual",
        "origin_eva", "destination_eva", "direction_eva", "differing_origin_eva",
        "differing_destination_eva", "via", "replacement_type", "travels_with",
        "cause_codes", "causes", "quality_deviations", "notes", "fetched_at"]
INT = ["cancelled", "journey_cancelled"]
COLUMNS = TEXT[:13] + ["delay_min"] + TEXT[13:] + INT  # order used for the table

files = sorted(data_dir.glob("*.csv.gz"))
if not files:
    sys.exit(f"No *.csv.gz files in {data_dir}")

if db_file.exists():
    db_file.unlink()
con = sqlite3.connect(db_file)
col_defs = ", ".join(
    f"{c} REAL" if c == "delay_min" else f"{c} INTEGER" if c in INT else f"{c} TEXT"
    for c in COLUMNS)
con.execute(f"CREATE TABLE movements ({col_defs}, PRIMARY KEY (kind, eva, journey_id))")

placeholders = ", ".join("?" * len(COLUMNS))
total = 0
for f in files:
    with gzip.open(f, "rt", encoding="utf-8", newline="") as fh:
        batch = []
        for r in csv.DictReader(fh):
            vals = []
            for c in COLUMNS:
                v = r.get(c, "")
                if c == "delay_min":
                    v = float(v) if v != "" else None
                elif c in INT:
                    v = int(v) if v != "" else 0
                elif v == "":
                    v = None
                vals.append(v)
            batch.append(vals)
        con.executemany(f"INSERT OR REPLACE INTO movements VALUES ({placeholders})", batch)
        total += len(batch)

con.execute("CREATE INDEX ix_date ON movements(service_date)")
con.execute("CREATE INDEX ix_station ON movements(eva, kind)")
con.execute("CREATE INDEX ix_line ON movements(line)")
# Rows that are usable for delay statistics: real measured time, train not cancelled.
con.execute("""
CREATE VIEW delays AS
SELECT *,
       CAST(strftime('%w', service_date) AS INTEGER) AS weekday,   -- 0 = Sunday
       CAST(substr(scheduled, 12, 2) AS INTEGER)     AS hour       -- local hour
FROM movements
WHERE time_type = 'REAL' AND cancelled = 0 AND journey_cancelled = 0
""")
con.commit()

n = con.execute("SELECT COUNT(*) FROM movements").fetchone()[0]
n_real = con.execute("SELECT COUNT(*) FROM delays").fetchone()[0]
d0, d1 = con.execute("SELECT MIN(service_date), MAX(service_date) FROM movements").fetchone()
print(f"{len(files)} files, {total} rows read, {n} rows in table, {n_real} usable for delays")
print(f"service dates: {d0} .. {d1}")
con.close()
