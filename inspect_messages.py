import json, os
from datetime import datetime, timedelta
from collect_openboards import Fetcher, TZ, UTC

f = Fetcher(os.environ["DB_CLIENT_ID"], os.environ["DB_API_KEY"])
d0 = datetime.now(TZ).replace(hour=6, minute=0, second=0, microsecond=0) - timedelta(days=1)
start = d0.astimezone(UTC)
data = f.post("arrivals", "8000249", start, start + timedelta(hours=4))
msgs = data.get("messages") or {}
print("categories:", {k: len(v) for k, v in msgs.items()})
for cat in ("risCauseCodes", "risQualityDeviations"):
    print("\n===", cat)
    print(json.dumps((msgs.get(cat) or [])[:3], indent=1, ensure_ascii=False))

ids = {m.get("messageID") for m in msgs.get("risCauseCodes") or [] if isinstance(m, dict)}
for e in data.get("arrivals", []):
    if set(e.get("messages") or []) & ids:
        print("\n=== Eintrag mit Ursache:", e["transport"]["journeyDescription"],
              e["timeSchedule"], e["time"], e["timeType"])
        print("messages:", e["messages"])
        break