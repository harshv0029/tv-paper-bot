"""B-2190 (user 2026-12-23 "Every pfnet >1 must be wired if backtested ... SL is must have"): the daily / weekly share rules whose backtest
is above 1, on PAPER ONLY. No order function is reached from here (tests/test_b2190_share_paper.py asserts it). `m` = main.

The trades themselves are worked out after the close by scripts/share_paper_book.py in market-history.yml: every rule through its own test
harness, with the stop it was tested with, on the bot's stock list. That job publishes one file per trading day in the research release.
The bot (own thread, never the scheduler tick) reads the last trading day's file line by line, keeps one short line per rule on disk for
the /share-paper page, and from 09:17 IST writes down its own live price of every stock that goes in that morning (table
share_paper_prices). A trade with a recorded price is judged at that price, the others at the official open; cost 0.8%.
A missing, old or cut-off file is an error on the page and in /scheduler-status."""
from __future__ import annotations

import datetime as dt
import gzip
import html
import json
import os
import tempfile
import time

_DIR = os.path.dirname(os.path.abspath(__file__))
TAGS_FILE = os.path.join(_DIR, "docs", "share_paper_tags.json")
TABLE = "share_paper_prices"
ASSET = "share_paper_{day}.json.gz"
URL = "https://github.com/{repo}/releases/download/market-data-v1/" + ASSET
SUMMARY = os.path.join(tempfile.gettempdir(), "share_paper_summary.jsonl")
COST_PCT = 0.8
RETRY_S, LOOP_S = 600, 30
QUIET = (9 * 60 + 5, 9 * 60 + 17)          # the open belongs to the protection of real holdings
PRICES_FROM, PRICES_TO = 9 * 60 + 17, 10 * 60 + 30
DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, symbol TEXT NOT NULL, px REAL NOT NULL, ts REAL NOT NULL, UNIQUE (day, symbol))"""


def _variants() -> tuple:
    with open(TAGS_FILE) as f:
        return tuple(t for tags in json.load(f)["adapters"].values() for t in tags)


VARIANTS = _variants()   # registry tags that trade on paper here; the wired count reads it
_ST: dict = {"day": None, "want": None, "error": "not read yet", "retry_at": 0.0, "head": {}, "read_ts": None, "with_prices": False, "prices_day": None,
             "prices": 0, "took_s": None}


def _today_ist(m):
    return m.ist_now()


def want_day(m, now) -> str:
    """The trading day whose file should be there: today's from 23:00 IST, else the last one before today."""
    d = now.date()
    if not (m._nse_regular_trading_day(d) and now.hour >= 23):
        d -= dt.timedelta(days=1)
        while not m._nse_regular_trading_day(d):
            d -= dt.timedelta(days=1)
    return f"{d:%Y-%m-%d}"


def _lines(m, day):
    """The day's file, one decoded line at a time."""
    r = m.requests.get(URL.format(repo=os.environ.get("GITHUB_SYNC_REPO", "harshv0029/tv-paper-bot"), day=day), timeout=30, stream=True)
    try:
        if r.status_code == 404:
            raise FileNotFoundError(f"no file for {day} yet")
        r.raise_for_status()
        with gzip.GzipFile(fileobj=r.raw) as f:
            for line in f:
                yield line
    finally:
        r.close()


def at_price(t, px, splits) -> float:
    """Return in % before cost of trade `t` when it was opened at the bot's own price px. A split since then moves px like the candles."""
    for day, k in splits.get(t["s"], ()):
        if t["e"] < day:
            px = px / k
    return t["d"] * ((1 + t["d"] * t["g"] / 100) * t["ep"] / px - 1) * 100


def tag_row(rec, prices, splits):
    """[tag, closed, wins, sum of gains, sum of losses, open, open result %, at the bot's price, new tomorrow] for one line of the file."""
    old = rec.get("old") or [0, 0, 0.0, 0.0]
    n, w, gain, loss, opened, mark, own, new = old[0], old[1], old[2], old[3], 0, 0.0, 0, 0
    for t in rec["t"]:
        if t.get("new"):
            new += 1
            continue
        px = prices.get((t["e"], t["s"]))
        g = at_price(t, px, splits) if px else t["g"]
        own += bool(px)
        if "x" not in t:
            opened, mark = opened + 1, mark + g
            continue
        net = g - COST_PCT
        n, w = n + 1, w + (net > 0)
        gain, loss = gain + max(net, 0.0), loss + max(-net, 0.0)
    return [rec["tag"], n, w, round(gain, 2), round(loss, 2), opened, round(mark, 2), own, new]


def load(m, conn, day) -> dict:
    """Reads the file of `day` once, line by line, and writes the summary. Raises on a missing, wrong or cut-off file."""
    t0 = time.time()
    prices = {(r[0], r[1]): r[2] for r in conn.execute(f"SELECT day, symbol, px FROM {TABLE}")}
    rows, head, end = [], None, None
    for line in _lines(m, day):
        d = json.loads(line)
        if head is None:
            head = d
            if d.get("day") != day:
                raise ValueError(f"file says {d.get('day')}, need {day}")
        elif "end" in d:
            end = d["end"]
        else:
            rows.append(tag_row(d, prices, head.get("splits") or {}))
    if head is None or end != len(rows) or end != head.get("tags"):
        raise ValueError(f"file is cut off: {len(rows)} of {(head or {}).get('tags')} rules")
    _ST["sold"] = {r[0]: r[1:5] for r in rows if r[0].endswith("__sold")}
    rows.sort(key=lambda r: (-(r[1] >= 5), -(r[3] / r[4] if r[4] else r[3] and 999.0), -r[1], r[0]))
    tmp = SUMMARY + ".tmp"
    with open(tmp, "w") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    os.replace(tmp, SUMMARY)
    n, w, gain, loss = (sum(r[i] for r in rows) for i in (1, 2, 3, 4))
    head.update(closed=n, wins=w, pfnet=round(gain / loss, 3) if loss else None, open=sum(r[5] for r in rows), at_own_price=sum(r[7] for r in rows))
    _ST.update(day=day, error=None, head=head, read_ts=time.time(), with_prices=bool(prices), took_s=round(time.time() - t0, 1))
    return head


def record_prices(m, conn, now, now_ts) -> int:
    """The bot's own price, once per day and stock, for every stock that goes in this morning."""
    today = f"{now:%Y-%m-%d}"
    need = set(_ST["head"].get("goes_in") or ())
    have = {r[0] for r in conn.execute(f"SELECT symbol FROM {TABLE} WHERE day = ?", (today,))}
    live = m._SWING_LIVE_PX
    new = [(today, s, float(live[s]), now_ts) for s in sorted(need - have) if (live.get(s) or 0) > 0]
    if new:
        if now.day <= 7 and now.weekday() == 0:  # once a month: every row moves in the mirror then. The file keeps 90 days of trades
            conn.execute(f"DELETE FROM {TABLE} WHERE day < ?", (f"{now - dt.timedelta(days=100):%Y-%m-%d}",))
        conn.executemany(f"INSERT OR IGNORE INTO {TABLE} (day, symbol, px, ts) VALUES (?,?,?,?)", new)
        conn.commit()
    _ST.update(prices_day=today, prices=len(have) + len(new), prices_need=len(need))
    return len(new)


def restored(m) -> bool:
    return not (m.UPSTASH_REDIS_REST_URL and m.UPSTASH_REDIS_REST_TOKEN) or TABLE in m._generic_mirror_hydrated | m._git_tier_hydrated


def step(m, now=None, now_ts=None) -> None:
    """One pass of the thread."""
    now, now_ts = now or _today_ist(m), now_ts or time.time()
    mins, trading = now.hour * 60 + now.minute, m._nse_regular_trading_day(now.date())
    if trading and QUIET[0] <= mins < QUIET[1]:
        return
    _ST["want"] = want_day(m, now)
    ready = restored(m)
    if (_ST["day"] != _ST["want"] or (ready and not _ST["with_prices"] and _ST.get("prices_checked") != _ST["want"])) and now_ts >= _ST["retry_at"]:
        _ST["retry_at"] = now_ts + RETRY_S
        try:
            with m.closing(m.get_db()) as conn:
                load(m, conn, _ST["want"])
            if ready:
                _ST["prices_checked"] = _ST["want"]
        except Exception as e:  # noqa: BLE001 - shown on the page and in /scheduler-status
            _ST["error"] = f"{type(e).__name__}: {str(e)[:160]}"
            print(f"[SHARE PAPER] file of {_ST['want']} not read: {_ST['error']}")
    if trading and ready and PRICES_FROM <= mins <= PRICES_TO and _ST["day"] == _ST["want"]:
        with m.closing(m.get_db()) as conn:
            record_prices(m, conn, now, now_ts)


def loop(m) -> None:
    while True:
        time.sleep(LOOP_S)
        try:
            step(m)
        except Exception as e:  # noqa: BLE001
            _ST["error"] = f"{type(e).__name__}: {str(e)[:160]}"
            print(f"[SHARE PAPER] pass failed (non-fatal): {_ST['error']}")


def status() -> dict:
    h = _ST["head"]
    old = _ST["day"] != _ST["want"] or _ST["day"] is None
    failed = h.get("failed") or {}
    err = _ST["error"] or (f"rule groups that failed in the nightly run: {', '.join(sorted(failed))}" if failed else None)
    return {"ok": not old and err is None, "paper_only": True, "rules": len(VARIANTS), "file_day": _ST["day"], "file_needed": _ST["want"], "error": err,
            "read_ts": _ST["read_ts"], "read_took_s": _ST["took_s"], "rules_in_file": h.get("tags"), "open": h.get("open"), "closed": h.get("closed"), "pfnet": h.get("pfnet"),
            "prices_day": _ST["prices_day"], "prices": _ST["prices"], "prices_need": _ST.get("prices_need"), "trades_at_own_price": h.get("at_own_price")}


def seller_stats(tag) -> dict | None:
    """{pfnet, trades} of the seller twin of a View 6 variant from the night book; None while there is no loss to divide by."""
    n, _w, gain, loss = (_ST.get("sold") or {}).get(f"{tag}__sold") or (0, 0, 0.0, 0.0)
    return {"pfnet": round(gain / loss, 3), "trades": n} if n and loss > 0 else None


def page(q="", offset=0, limit=200) -> str:
    s, rows, seen = status(), [], 0
    q, offset, limit = (q or "").strip().lower(), max(int(offset), 0), min(max(int(limit), 1), 500)
    if os.path.exists(SUMMARY) and s["file_day"]:
        with open(SUMMARY) as f:
            for line in f:
                if q and q not in line.lower():
                    continue
                seen += 1
                if offset < seen <= offset + limit:
                    rows.append(json.loads(line))
    cell = lambda x: "-" if x is None else html.escape(str(x))  # noqa: E731
    body = "".join(f"<tr><td>{cell(r[0])}</td><td>{r[1]}</td><td>{round(100 * r[2] / r[1]) if r[1] else '-'}</td><td>{round(r[3] / r[4], 2) if r[4] else '-'}</td>"
                   f"<td>{round((r[3] - r[4]) / r[1], 2) if r[1] else '-'}</td><td>{r[5]}</td><td>{round(r[6] / r[5], 2) if r[5] else '-'}</td><td>{r[8]}</td></tr>" for r in rows)
    bad = "" if s["ok"] else f"<p class=bad>Problem: {cell(s['error'] or 'the file of ' + str(s['file_needed']) + ' is not here yet')}. Figures below are from {cell(s['file_day'])}.</p>"
    nxt = f"<a href='/share-paper?q={html.escape(q)}&offset={offset + limit}'>next {limit}</a>" if seen > offset + limit else ""
    return ("<!doctype html><meta name=viewport content='width=device-width'><title>Night book on paper</title><style>body{font:14px system-ui;margin:16px}"
            "td,th{padding:4px 8px;border-bottom:1px solid #ddd;text-align:right}td:first-child,th:first-child{text-align:left;word-break:break-all}.bad{color:#b00020;font-weight:600}</style>"
            f"<h2>Night book: share, option and index-future rules on paper</h2>{bad}<p>Paper only: no order is ever placed from here. {s['rules']} rules, every trade with a stop from entry. "
            f"Trades up to {cell(s['file_day'])}; closed {cell(s['closed'])}, open {cell(s['open'])}, PFnet {cell(s['pfnet'])} after cost (shares 0.8%).</p>"
            f"<form><input name=q value='{html.escape(q)}' placeholder='part of a rule name'><button>Find</button></form><p>{seen} rules</p>"
            "<table><tr><th>Rule</th><th>Closed</th><th>Win %</th><th>PFnet</th><th>Average net %</th><th>Open</th><th>Open now %</th><th>Goes in next</th></tr>"
            f"{body}</table><p>{nxt}</p>")
