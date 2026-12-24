"""B-1899: fetch one IST day of 5m option bars from /fo-option-candles-export in pages of PAGE chunks (an Upstash day
read whole took > 120 s). Writes $OUT_DIR/<day>.json.gz only when every page came back;
the workflow puts it on the market-data-v1 release (B-2197), never in git.
One retry per page (each attempt makes Render read Upstash again: B-1902 budget). usage: fo_candles_fetch.py <day>"""
import gzip
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("BOT_URL", "https://tv-paper-bot-gdan.onrender.com")
AUTH = {"Authorization": "Bearer " + os.environ["KOTAK_NEO_API_TOKEN"]} if os.environ.get("KOTAK_NEO_API_TOKEN") else {}  # B-2108
OUT_DIR = os.environ.get("OUT_DIR", "docs/backtest_data/fo_option_candles")
PAGE = int(os.environ.get("PAGE_CHUNKS", "3"))


def _get(day, start, n, timeout=110):
    url = f"{BASE}/fo-option-candles-export?day={day}&chunk_from={start}&chunk_n={n}"
    req = urllib.request.Request(url, headers={"Accept-Encoding": "identity", "User-Agent": "fo-candles-export", **AUTH})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            print(f"{day} page {start}: attempt {attempt} failed: {e}", flush=True)
            time.sleep(5)
    return None


def fetch_day(day, get=_get, page=PAGE):
    first = get(day, 0, page)
    if not first or not first.get("complete", True):
        return None
    out = dict(first)
    rows = list(first.get("rows") or [])
    total = first.get("chunks_total") or 0
    if first.get("source") in ("upstash", "local"):  # B-2197: a local day is paged too
        for start in range(page, int(total), page):
            pg = get(day, start, page)
            if not pg or not pg.get("complete", True):
                return None
            rows.extend(pg.get("rows") or [])
    out["rows"], out["count"] = rows, len(rows)
    return out


def main(day):
    res = fetch_day(day)
    if res is None:
        print(f"{day}: incomplete, nothing written")
        return 1
    print(f"{day}: {res['count']} rows from {res.get('source')} ({res.get('chunks_total')} chunks)")
    if res["count"] > 0:
        os.makedirs(OUT_DIR, exist_ok=True)
        with gzip.open(f"{OUT_DIR}/{day}.json.gz", "wt", compresslevel=9) as f:
            json.dump(res, f)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
