"""Show which transport types the API uses and which ones it allows as a filter."""
import os
from collections import Counter
from datetime import datetime, timedelta

from collect_openboards import BASE, TS_FMT, TZ, UTC, Fetcher

f = Fetcher(os.environ["DB_CLIENT_ID"], os.environ["DB_API_KEY"])
start = (datetime.now(TZ).replace(hour=8, minute=0, second=0, microsecond=0)
         - timedelta(days=1)).astimezone(UTC)
end = start + timedelta(hours=1)

data = f.post("departures", "8000261", start, end)
c = Counter(((e.get("transport") or {}).get("category"),
             (e.get("transport") or {}).get("type")) for e in data.get("departures", []))
print("München Hbf, 1 Stunde: (category, transport.type) -> Anzahl")
for (cat, typ), n in c.most_common():
    print(" ", cat, typ, n)

body = {
    "languages": ["deu"],
    "maxEntriesPerTransportType": 25,
    "maxViaStops": 3,
    "noCancellations": False,
    "sortBy": "TIME",
    "stopPlaceOrStation": {"evaNumbers": ["8000261"]},
    "timeWindow": {"timeStart": start.strftime(TS_FMT), "timeEnd": end.strftime(TS_FMT)},
    "transportTypes": ["XXX"],
}
r = f.session.post(BASE + "departures", json=body, timeout=60)
print("\nTest mit ungueltigem Filter:", r.status_code)
print(r.text[:800])
