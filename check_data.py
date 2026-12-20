import sqlite3
from pathlib import Path

con = sqlite3.connect("trains.db")

def show(title, sql):
    print("\n=== " + title)
    for row in con.execute(sql).fetchall():
        print(row)

show("time_type x cancelled (time_type, cancelled, journey_cancelled, n, mean delay)",
     "SELECT time_type, cancelled, journey_cancelled, COUNT(*), ROUND(AVG(delay_min),1) "
     "FROM movements GROUP BY 1,2,3 ORDER BY 4 DESC")
show("Zugarten in München Hbf (category, n)",
     "SELECT category, COUNT(*) FROM movements WHERE station='München Hbf' GROUP BY 1 ORDER BY 2 DESC")
show("RE96 je Station (station, kind, n)",
     "SELECT station, kind, COUNT(*) FROM movements "
     "WHERE description IN ('RE96','RE 96') OR line IN ('RE96','RE 96','96') GROUP BY 1,2")
show("Verspaetung je Station, nur REAL (station, n, mean, % >= 6 min)",
     "SELECT station, COUNT(*), ROUND(AVG(delay_min),1), ROUND(100.0*SUM(delay_min>=6)/COUNT(*),1) "
     "FROM delays GROUP BY 1")
print("\n=== Dateigroessen")
for p in sorted(Path("data").glob("*.csv.gz")):
    print(p.name, p.stat().st_size // 1024, "KB")