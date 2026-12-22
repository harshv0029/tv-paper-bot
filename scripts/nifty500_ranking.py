#!/usr/bin/env python3
"""B-2094 (user 2026-12-22): rank the Nifty 500 by market cap so the live list can grow 200 -> 250 -> 300 in rank order.

Research only: writes a JSON file, changes no trading list. Rank = average full market cap over weekly samples of the last
6 months (NSE's own basis for these indices), from the exchange's daily MCAP file. The current Nifty 200 stays as the base;
`next_50` and `next_100` are the highest-ranked Nifty 500 names outside it. Median daily turnover (last 20 sessions) is
reported beside the rank, never used to change it. usage: nifty500_ranking.py <out.json>"""
import csv
import datetime as dt
import io
import json
import os
import statistics
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOSTS = ("nsearchives.nseindia.com", "archives.nseindia.com")
WEEKS, TURNOVER_DAYS, MIN_WEEKS = 26, 20, 13


def http_get(path, pause=0.4):
    import requests
    for h in HOSTS:
        time.sleep(pause)
        try:
            r = requests.get(f"https://{h}/{path}", timeout=20, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"})
            if r.status_code == 200 and r.content:
                return r.content
        except requests.RequestException:
            pass
    return None


def _rows(body):
    rd = csv.DictReader(io.StringIO(body.decode("utf-8-sig", "replace")))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in rd]


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def parse_index(body):
    return {r["symbol"]: r.get("industry", "") for r in _rows(body) if r.get("symbol")}


def parse_mcap(zip_body):
    """symbol -> market cap (Rs crore) from the MCAP*.csv inside NSE's daily PR zip; EQ / BE main-board rows only."""
    z = zipfile.ZipFile(io.BytesIO(zip_body))
    name = next(n for n in z.namelist() if os.path.basename(n).lower().startswith("mcap"))
    out = {}
    for r in _rows(z.read(name)):
        cap_key = next((k for k in r if k.startswith("market cap")), None)
        v = _num(r.get(cap_key)) if cap_key else None
        if r.get("symbol") and r.get("series") in ("EQ", "BE") and v and v > 0:
            out[r["symbol"]] = v / 1e7
    return out


def parse_turnover(body):
    return {r["symbol"]: _num(r.get("turnover_lacs")) / 100 for r in _rows(body)
            if r.get("series") in ("EQ", "BE") and r.get("symbol") and _num(r.get("turnover_lacs")) is not None}


def rank(n500, n200, caps, turns, fno=()):
    """caps / turns: list of {symbol: value}, newest first. A name with fewer than MIN_WEEKS samples is ranked on what it
    has and flagged, never dropped; one with no market cap at all is listed in `unranked`."""
    rows, unranked = [], []
    for s, ind in n500.items():
        c = [d[s] for d in caps if s in d]
        if not c:
            unranked.append(s)
            continue
        t = [d[s] for d in turns if s in d]
        rows.append({"symbol": s, "industry": ind, "avg_mcap_cr": round(sum(c) / len(c), 1), "weeks": len(c),
                     "short_history": len(c) < min(MIN_WEEKS, len(caps)), "in_nifty200": s in n200, "fno": s in fno,
                     "median_turnover_cr": round(statistics.median(t), 1) if t else None})
    rows.sort(key=lambda r: (-r["avg_mcap_cr"], r["symbol"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    add = [r["symbol"] for r in rows if not r["in_nifty200"]]
    return {"rows": rows, "unranked": sorted(unranked), "next_50": add[:50], "next_100": add[50:100],
            "nifty200_not_in_nifty500": sorted(set(n200) - set(n500))}


def collect(get=http_get, today=None):
    today = today or dt.date.today()
    body = get("content/indices/ind_nifty500list.csv")
    n500 = parse_index(body) if body else {}
    if len(n500) < 450:
        raise SystemExit(f"Nifty 500 list unusable ({len(n500)} names)")
    with open(os.path.join(ROOT, "docs", "nifty200_universe.json")) as f:
        n200 = {s.replace(".NS", "") for s in json.load(f)["symbols"]}
    caps, cap_days, turns, d = [], [], [], today - dt.timedelta(days=1)
    for w in range(WEEKS):  # one sample a week, stepping back over holidays
        for back in range(5):
            day = d - dt.timedelta(days=7 * w + back)
            z = get(f"archives/equities/bhavcopy/pr/PR{day:%d%m%y}.zip") if day.weekday() < 5 else None
            if z:
                try:
                    c = parse_mcap(z)
                except (StopIteration, zipfile.BadZipFile):
                    continue
                if len(c) > 1000:
                    caps.append(c)
                    cap_days.append(str(day))
                    break
    if len(caps) < MIN_WEEKS:
        raise SystemExit(f"only {len(caps)} weekly market-cap files, need {MIN_WEEKS}: refusing to rank")
    for back in range(40):
        day = d - dt.timedelta(days=back)
        b = get(f"products/content/sec_bhavdata_full_{day:%d%m%Y}.csv") if day.weekday() < 5 else None
        if b:
            turns.append(parse_turnover(b))
        if len(turns) == TURNOVER_DAYS:
            break
    import nse_fo_chain
    out = rank(n500, n200, caps, turns, set(nse_fo_chain.STOCK_FO_UNDERLYINGS))
    lm = get("content/indices/ind_niftylargemidcap250list.csv")
    out["official_largemidcap250_adds"] = sorted(set(parse_index(lm)) - n200) if lm else None
    out.update(as_of=str(today), mcap_samples=cap_days, turnover_days=len(turns),
               basis="average full market cap, weekly samples over 6 months, NSE MCAP file")
    return out


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    res = collect()
    with open(sys.argv[1], "w") as fh:
        json.dump(res, fh, indent=1)
    print(f"ranked {len(res['rows'])}, unranked {res['unranked']}, samples {len(res['mcap_samples'])}, "
          f"turnover days {res['turnover_days']}\nnext 50: {res['next_50']}\nnext 100: {res['next_100']}")
