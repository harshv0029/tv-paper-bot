"""B-446 / B-445 / B-2072: MCX end-of-day prices per contract month (and per option strike), read-only, research only.
Source: POST https://www.mcxindia.com/backpage.aspx/GetDateWiseBhavCopy {"Date": "YYYYMMDD", "InstrumentName": "ALL"}, the call behind
MCX's own bhav copy page. Kept: every futures contract, and options of the energy and bullion names that traded that day.
Newest day first, only days not read yet, inside a time budget; the next run resumes. A day without rows is a holiday only when
MCX answers properly; a refusal stays open and is asked again. With --publish: release assets mcx_bhav__YYYY.csv.gz and
mcx_bhav_days.json of market-data-v1, no commit. Usage: python3 scripts/mcx_bhav_collect.py [--publish] [--start 2021-01-01]"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scripts.market_history_collect import ReleaseStore, asof_day  # noqa: E402

PAGE = "https://www.mcxindia.com/market-data/bhavcopy"
API = "https://www.mcxindia.com/backpage.aspx/GetDateWiseBhavCopy"
DAYS_ASSET, YEAR_ASSET = "mcx_bhav_days.json", "mcx_bhav__{}.csv.gz"
COLS = ("day", "kind", "symbol", "expiry", "right", "strike", "open", "high", "low", "close", "prev_close", "volume", "oi")
OPTION_NAMES = ("GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL", "CRUDEOILM", "NATURALGAS", "NATGASMINI", "COPPER")
BUDGET_S, MAX_FAILS = 480, 4


def session_post():
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
                      "Accept": "application/json, text/javascript, */*; q=0.01", "Accept-Language": "en-US,en;q=0.5", "Content-Type": "application/json",
                      "Origin": "https://www.mcxindia.com", "Referer": PAGE, "X-Requested-With": "XMLHttpRequest"})
    try:
        s.get(PAGE, timeout=25)
    except requests.RequestException:
        pass

    def post(day):
        try:
            r = s.post(API, data=json.dumps({"Date": f"{day:%Y%m%d}", "InstrumentName": "ALL"}), timeout=40)
            return r.status_code, r.content
        except requests.RequestException:
            return 0, b""
    return post


def _num(v):
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _expiry(v):
    v = str(v or "").strip()
    for f in ("%d%b%Y", "%d-%b-%Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(v.title(), f).strftime("%Y-%m-%d")
        except ValueError:
            continue
    m = re.search(r"\((\d{11,})", v)  # /Date(1766361600000)/
    return dt.datetime.fromtimestamp(int(m.group(1)) / 1000 + 19800, dt.timezone.utc).strftime("%Y-%m-%d") if m else ""


def parse(raw, day):
    """Rows of one day. Raises when the answer is not MCX's list."""
    d = json.loads(raw)
    d = d.get("d", d) if isinstance(d, dict) else d
    d = json.loads(d) if isinstance(d, str) else d
    data = d.get("Data") if isinstance(d, dict) else None
    if not isinstance(data, list):
        raise ValueError("no Data list")
    out = []
    for r in data:
        kind, sym = str(r.get("InstrumentName") or "").strip().upper(), str(r.get("Symbol") or "").strip().upper()
        fut = kind.startswith("FUT")
        if not sym or not (fut or (kind.startswith("OPT") and sym in OPTION_NAMES and _num(r.get("Volume")) > 0)):
            continue
        out.append([f"{day:%Y-%m-%d}", kind, sym, _expiry(r.get("ExpiryDate")), "" if fut else str(r.get("OptionType") or "").strip().upper(),
                    "" if fut else _num(r.get("StrikePrice")), *(_num(r.get(k)) for k in ("Open", "High", "Low", "Close", "PreviousClose", "Volume", "OpenInterest"))])
    if data and not out:
        raise ValueError(f"{len(data)} rows, none readable; keys {sorted(data[0])[:12]}")
    return out


def collect(done, today, start, post, pause=1.2, deadline=float("inf")):
    """(new rows, days read, proof). `done` = days already read."""
    rows, read, fails, note, day = [], set(), 0, "complete", today
    while day >= start:
        d, day = day, day - dt.timedelta(days=1)
        if d.weekday() > 4 or str(d) in done:
            continue
        if time.time() > deadline:
            note = f"time budget reached at {d}, the next run resumes"
            break
        code, body = post(d)
        time.sleep(pause)
        try:
            if code != 200:
                raise ValueError(f"HTTP {code}")
            got = parse(body, d)
        except ValueError as e:
            fails += 1
            note = f"{d}: {str(e)[:120]}"
            if fails >= MAX_FAILS:
                note += f"; stopped after {fails} failures"
                break
            continue
        rows += got
        if got or d < today - dt.timedelta(days=3):  # an empty recent day may only be late
            read.add(str(d))
    return rows, read, f"read {len(read)} days, {len(rows)} rows, failures {fails}, {note}"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2021-01-01")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--dir", default="mcx_bhav")
    a = ap.parse_args(argv)
    os.makedirs(a.dir, exist_ok=True)
    path = lambda n: os.path.abspath(os.path.join(a.dir, n))  # noqa: E731
    store, done = ReleaseStore() if a.publish else None, set()
    if store and store.get(DAYS_ASSET, path(DAYS_ASSET)):  # raises on anything but "not there yet"
        done = set(json.load(open(path(DAYS_ASSET))))
    rows, read, proof = collect(done, asof_day(), dt.date.fromisoformat(a.start), session_post(), deadline=time.time() + BUDGET_S)
    print(f"{'' if read else '::warning::'}MCX bhav copy: {'WORKS' if read else 'NOTHING NEW'} | {proof} | days covered {len(done | read)}")
    for year in sorted({r[0][:4] for r in rows}):
        name, old = YEAR_ASSET.format(year), []
        if store and store.get(name, path(name)):
            old = [r for r in csv.reader(gzip.open(path(name), "rt")) if r and r[0] != "day" and r[0] not in read]
        with gzip.open(path(name), "wt", newline="") as f:
            w = csv.writer(f)
            w.writerow(COLS)
            w.writerows(sorted(old + [[str(x) for x in r] for r in rows if r[0][:4] == year]))
        if store:
            store.put(path(name), name)
    with open(path(DAYS_ASSET), "w") as f:
        json.dump(sorted(done | read), f)
    if store and read:  # last: a day counts as read only once its rows are stored
        store.put(path(DAYS_ASSET), DAYS_ASSET)
        print("published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
