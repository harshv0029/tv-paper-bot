"""B-754 / B-2129: NSE's daily open interest by kind of participant (foreign funds, domestic funds, brokers' own books, clients) back to
2019, for research. scripts/fii_dii_collect.py reads the file and keeps 90 days for View 6; this keeps every day, in the release asset
participant_oi_history.json.gz: {"days": {day: figures}, "no_file": {day: tries}}. Stored days are not asked again, one second between
two requests, stops for the night when NSE refuses three days in a row or after 45 minutes; the next run goes on from there.
Usage: python3 scripts/participant_oi_history.py [--publish] [--out F]"""
import argparse
import datetime as dt
import gzip
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scripts import fii_dii_collect as F  # noqa: E402

ASSET = "participant_oi_history.json.gz"
FIRST = dt.date(2019, 1, 1)
BUDGET_S = 45 * 60


def update(old, today, get=F.http_get, pause=1.0, deadline=float("inf")):
    """(new file content, proof line). A day already stored is never replaced or lost."""
    days = dict(old.get("days") or {})
    have = [d for d, r in days.items() if r.get("oi_file") == "full"]
    got, none, proof = F.fetch_participant(today, get, pause, have, old.get("no_file"), deadline, look_back=(today - FIRST).days, keep=10 ** 6)
    for d, r in got.items():
        if d not in days or r["oi_file"] == "full":
            days[d] = r
    return {"days": dict(sorted(days.items())), "no_file": none}, proof


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--out", default=ASSET)
    a = ap.parse_args(argv)
    store, old = F.ReleaseStore() if a.publish else None, {}
    if store and store.get(ASSET, os.path.abspath(a.out) + ".old"):  # raises on any failure but "no such file": history is never lost
        old = json.load(gzip.open(a.out + ".old", "rt"))
    new, proof = update(old, F.asof_day(), deadline=time.time() + BUDGET_S)
    print(f"{len(new['days'])} days stored, {min(new['days'], default='-')} to {max(new['days'], default='-')} | {proof}")
    if len(new["days"]) <= len(old.get("days") or {}) and new["days"] == (old.get("days") or {}):
        print("nothing new")
        return 0
    with gzip.open(a.out, "wt") as f:
        json.dump(new, f)
    if store:
        store.put(os.path.abspath(a.out), ASSET)
        print("published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
