#!/usr/bin/env python3
"""Collect arrivals/departures from the DB OpenBoards API.

One gzip-compressed CSV per service day is written to data/YYYY-MM-DD.csv.gz.
Each run fetches the last N complete days (Berlin time) and merges them into
the existing day files, so a later run can upgrade PREVIEW rows to REAL rows.

Credentials come from the environment variables DB_CLIENT_ID and DB_API_KEY.
"""
import argparse
import csv
import gzip
import io
import os
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from stations import STATIONS, TRANSPORT_TYPES

BASE = "https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/"
TZ = ZoneInfo("Europe/Berlin")
UTC = timezone.utc
CAP = 25                      # maxEntriesPerTransportType sent to the API
MIN_WINDOW = timedelta(minutes=5)
CHUNK = timedelta(hours=4)    # first window size; split in halves if capped
KINDS = ["arrivals", "departures"]
TS_FMT = "%Y-%m-%dT%H:%M:%S.000Z"

COLUMNS = [
    "kind", "eva", "station", "journey_id", "service_date",
    "description", "description_at_start", "category", "train_number", "line",
    "operator_id", "scheduled", "actual", "time_type", "delay_min",
    "platform_scheduled", "platform_actual", "cancelled", "journey_cancelled",
    "origin_eva", "destination_eva", "direction_eva",
    "differing_origin_eva", "differing_destination_eva", "via",
    "replacement_type", "travels_with", "cause_codes", "causes",
    "quality_deviations", "notes", "fetched_at",
]


# --------------------------------------------------------------------------
# API access
# --------------------------------------------------------------------------
class Fetcher:
    def __init__(self, client_id, api_key, pause=0.12):
        self.session = requests.Session()
        self.session.headers.update({
            "DB-Client-Id": client_id,
            "DB-Api-Key": api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        self.pause = pause
        self.n_requests = 0

    def post(self, kind, eva, start, end):
        body = {
            "languages": ["deu"],
            "maxEntriesPerTransportType": CAP,
            "maxViaStops": 3,
            "noCancellations": False,
            "sortBy": "TIME",
            "stopPlaceOrStation": {"evaNumbers": [eva]},
            "timeWindow": {
                "timeStart": start.strftime(TS_FMT),
                "timeEnd": end.strftime(TS_FMT),
            },
        }
        if TRANSPORT_TYPES.get(eva):
            body["transportTypes"] = list(TRANSPORT_TYPES[eva])
        last = ""
        for attempt in range(5):
            r = self.session.post(BASE + kind, json=body, timeout=60)
            self.n_requests += 1
            time.sleep(self.pause)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code} {r.text[:300]}"
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 * (attempt + 1))
                continue
            break
        raise RuntimeError(f"{kind} {eva} {start:%Y-%m-%d %H:%M}Z: {last}")


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def _text(descriptions):
    descriptions = descriptions or []
    for d in descriptions:
        if d.get("language") == "deu" and d.get("text"):
            return d["text"]
    for d in descriptions:
        if d.get("text"):
            return d["text"]
    return None


MESSAGE_CATEGORIES = ("notes", "risCauseCodes", "risQualityDeviations")


def resolve_messages(messages):
    """{category: {messageID: (code, text)}} for the categories we store.

    messageIDs are only valid inside one response, so they must be resolved
    per response. Also returns the names of all other categories (except
    'attributes') for logging."""
    out = {c: {} for c in MESSAGE_CATEGORIES}
    others = []
    if isinstance(messages, dict):
        for cat, items in messages.items():
            if cat == "attributes":
                continue
            if cat not in out:
                others.append(cat)
                continue
            for m in items or []:
                if not isinstance(m, dict):
                    continue
                text = _text(m.get("descriptions"))
                if m.get("messageID") is not None and text:
                    out[cat][m["messageID"]] = (_s(m.get("code")), " ".join(text.split()))
    return out, others


def _s(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    return str(v)


def _pick(ids, table):
    seen, items = set(), []
    for mid in ids:
        v = table.get(mid)
        if v and v not in seen:
            seen.add(v)
            items.append(v)
    return items


def to_row(kind, eva, e, msgs, fetched_at):
    tr = e.get("transport") or {}
    ji = e.get("journeyInfo") or {}
    st = ji.get("transportAtStart") or {}
    sched, act = e.get("timeSchedule"), e.get("time")
    delay = ""
    service_date = ""
    if sched:
        service_date = datetime.fromisoformat(sched).astimezone(TZ).date().isoformat()
    if sched and act:
        delta = datetime.fromisoformat(act) - datetime.fromisoformat(sched)
        delay = round(delta.total_seconds() / 60, 2)
    direction = ((tr.get("direction") or {}).get("stopPlaces") or [{}])[0]
    ids = e.get("messages") or []
    notes = _pick(ids, msgs["notes"])
    causes = _pick(ids, msgs["risCauseCodes"])
    quality = _pick(ids, msgs["risQualityDeviations"])
    row = {
        "kind": kind,
        "eva": eva,
        "station": STATIONS.get(eva, eva),
        "journey_id": e.get("journeyId"),
        "service_date": service_date,
        "description": tr.get("journeyDescription"),
        "description_at_start": st.get("journeyDescription"),
        "category": tr.get("category"),
        "train_number": tr.get("journeyNumber"),
        "line": (tr.get("line") or {}).get("name"),
        "operator_id": tr.get("administrationId"),
        "scheduled": sched,
        "actual": act,
        "time_type": e.get("timeType"),
        "delay_min": delay,
        "platform_scheduled": (e.get("platformSchedule") or {}).get("name"),
        "platform_actual": (e.get("platform") or {}).get("name"),
        "cancelled": e.get("cancelled") or False,
        "journey_cancelled": ji.get("journeyCancelled") or False,
        "origin_eva": (ji.get("origin") or {}).get("evaNumber"),
        "destination_eva": (ji.get("destination") or {}).get("evaNumber"),
        "direction_eva": direction.get("evaNumber"),
        "differing_origin_eva": (ji.get("differingOrigin") or {}).get("evaNumber"),
        "differing_destination_eva": (ji.get("differingDestination") or {}).get("evaNumber"),
        "via": ",".join(_s(v.get("evaNumber")) for v in tr.get("via") or []),
        "replacement_type": (tr.get("replacementTransport") or {}).get("realType"),
        "travels_with": ",".join(_s(t.get("journeyDescription")) for t in e.get("travelsWith") or []),
        "cause_codes": ",".join(c for c, _ in causes if c),
        "causes": " | ".join(t for _, t in causes),
        "quality_deviations": " | ".join(f"{c}: {t}" if c else t for c, t in quality),
        "notes": " | ".join(t for _, t in notes)[:600],
        "fetched_at": fetched_at,
    }
    return {c: _s(row[c]) for c in COLUMNS}


# --------------------------------------------------------------------------
# Fetching with automatic window splitting
# --------------------------------------------------------------------------
def fetch_window(fetcher, kind, eva, start, end, rows, stats, fetched_at):
    data = fetcher.post(kind, eva, start, end)
    entries = data.get(kind) or []
    per_type = Counter((e.get("transport") or {}).get("type") for e in entries)
    if per_type and max(per_type.values()) >= CAP:
        if end - start > MIN_WINDOW:
            mid = (start + (end - start) / 2).replace(microsecond=0)
            stats["splits"] += 1
            fetch_window(fetcher, kind, eva, start, mid, rows, stats, fetched_at)
            fetch_window(fetcher, kind, eva, mid, end, rows, stats, fetched_at)
            return
        stats["capped"] += 1
    msgs, others = resolve_messages(data.get("messages"))
    stats["other_message_kinds"].update(others)
    for e in entries:
        if not e.get("journeyId") or not e.get("timeSchedule"):
            stats["skipped"] += 1
            continue
        rows.append(to_row(kind, eva, e, msgs, fetched_at))


# --------------------------------------------------------------------------
# Merging and storage
# --------------------------------------------------------------------------
def key_of(row):
    return (row["kind"], row["eva"], row["journey_id"])


def _same(a, b):
    return all(a[c] == b[c] for c in COLUMNS if c != "fetched_at")


def prefer(old, new):
    """Which of two versions of the same row to keep."""
    if old is None:
        return new
    if old["time_type"] == "REAL" and new["time_type"] != "REAL":
        return old
    if _same(old, new):
        return old          # keeps the old fetched_at -> no pointless diffs
    return new


def read_day(path):
    if not path.exists():
        return {}
    rows = {}
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            for c in COLUMNS:           # files from older versions lack newer columns
                if r.get(c) is None:
                    r[c] = ""
            rows[key_of(r)] = r
    return rows


def write_day(path, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(sorted(rows, key=lambda r: (r["scheduled"], r["eva"], r["kind"], r["journey_id"])))
    raw = buf.getvalue().encode("utf-8")
    with open(path, "wb") as fh:
        # mtime=0 and no filename -> identical content gives identical bytes
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0, compresslevel=9) as gz:
            gz.write(raw)


def save(rows_by_key, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    by_date = {}
    for row in rows_by_key.values():
        by_date.setdefault(row["service_date"], []).append(row)
    report = {}
    for date, new_rows in sorted(by_date.items()):
        path = out_dir / f"{date}.csv.gz"
        existing = read_day(path)
        changed = 0
        for r in new_rows:
            k = key_of(r)
            kept = prefer(existing.get(k), r)
            if kept is not existing.get(k):
                changed += 1
            existing[k] = kept
        if changed or not path.exists():
            write_day(path, list(existing.values()))
        report[date] = (len(existing), changed)
    return report


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=2,
                    help="number of past complete days (Berlin time), ending yesterday (1-6)")
    ap.add_argument("--include-today", action="store_true",
                    help="also fetch today up to now (rows will be PREVIEW/SCHEDULE)")
    ap.add_argument("--out", default="data")
    ap.add_argument("--stations", nargs="*", help="EVA numbers (default: all in stations.py)")
    args = ap.parse_args(argv)
    if not 1 <= args.days <= 6:
        ap.error("--days must be between 1 and 6 (the API serves at most 7 days back)")

    client_id, api_key = os.environ.get("DB_CLIENT_ID"), os.environ.get("DB_API_KEY")
    if not client_id or not api_key:
        sys.exit("Please set the environment variables DB_CLIENT_ID and DB_API_KEY.")

    now_utc = datetime.now(UTC)
    today0 = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    start = (today0 - timedelta(days=args.days)).astimezone(UTC)
    end = now_utc.replace(microsecond=0) if args.include_today else today0.astimezone(UTC)
    earliest = (now_utc - timedelta(days=7) + timedelta(minutes=10)).replace(microsecond=0)
    if start < earliest:
        print(f"Note: start moved from {start:%Y-%m-%d %H:%M}Z to {earliest:%Y-%m-%d %H:%M}Z (7-day API limit)")
        start = earliest

    evas = args.stations or list(STATIONS)
    fetched_at = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    fetcher = Fetcher(client_id, api_key)
    rows_by_key, failures = {}, []

    print(f"Window: {start:%Y-%m-%d %H:%M}Z -> {end:%Y-%m-%d %H:%M}Z, stations: {len(evas)}")
    for eva in evas:
        for kind in KINDS:
            rows = []
            stats = {"splits": 0, "capped": 0, "skipped": 0, "other_message_kinds": Counter()}
            try:
                t = start
                while t < end:
                    fetch_window(fetcher, kind, eva, t, min(t + CHUNK, end), rows, stats, fetched_at)
                    t += CHUNK
            except Exception as exc:  # keep going with the other stations
                failures.append(f"{STATIONS.get(eva, eva)} {kind}: {exc}")
                print("  FAILED:", failures[-1])
            for r in rows:
                k = key_of(r)
                rows_by_key[k] = prefer(rows_by_key.get(k), r)
            types = Counter(r["time_type"] for r in rows)
            extra = ""
            if stats["capped"]:
                extra += f"  !! capped windows: {stats['capped']}"
            if stats["other_message_kinds"]:
                extra += f"  message kinds: {dict(stats['other_message_kinds'])}"
            print(f"  {STATIONS.get(eva, eva):15s} {kind:10s} rows={len(rows):5d} "
                  f"splits={stats['splits']:3d} {dict(types)}{extra}")

    if rows_by_key:
        report = save(rows_by_key, Path(args.out))
        for date, (total, changed) in report.items():
            print(f"  {date}: {total} rows in file, {changed} new/updated")
    print(f"Requests: {fetcher.n_requests}")
    if failures:
        print(f"{len(failures)} failure(s).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
