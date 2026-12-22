"""B-2170 View 10: company fundamentals for the Nifty 200. A page to read, NOT a signal: nothing in the trading code imports this.
scripts/fundamentals_collect.py builds the payload once a week with build() and uploads it as a release asset (never a commit,
which would restart the bot); the app fetches that one file (payload()) and keeps the last good copy in memory.
Screens follow the public equity-research idea-generation method (value / growth / quality / weak)."""
import os
import statistics
import threading
import time

ASSET = "fundamentals_nifty200.json"
URL = "https://github.com/{repo}/releases/download/market-data-v1/" + ASSET
FRESH_S, RETRY_S = 6 * 3600, 300
MIN_COVER = 0.8
LENDERS = "Financial Services"
SCREENS = {
    "value": "P/E below its sector's median, P/B under 1.5, free cash flow yield above 5% (financial companies: P/E and P/B only)",
    "growth": "Latest quarter against the same quarter last year: sales up over 15% and profit up over 20%",
    "quality": "ROE above 15% and debt under half of equity (financial companies: ROE only)",
    "weak": "Latest quarter against the same quarter last year: sales down and net margin lower",
}
SCORE_KEYS = ("earn_yield", "sales_yoy", "profit_yoy", "roe", "margin")
_LOCK = threading.Lock()
_ST: dict = {"payload": None, "next_at": 0.0, "error": None}


def _all(*tests):
    """True / False, or None when a needed number is missing and nothing already fails."""
    return False if False in tests else (None if None in tests else True)


def _gt(x, y):
    return None if x is None or y is None else x > y


def _lt(x, y):
    return None if x is None or y is None else x < y


def screens(r, sector_pe):
    fin = r.get("sector") == LENDERS
    pe = r.get("pe") if (r.get("pe") or 0) > 0 else None
    return {
        "value": _all(_lt(pe, sector_pe), _lt(r.get("pb"), 1.5), True if fin else _gt(r.get("fcf_yield"), 5)),
        "growth": _all(_gt(r.get("sales_yoy"), 15), _gt(r.get("profit_yoy"), 20)),
        "quality": _all(_gt(r.get("roe"), 15), True if fin else _lt(r.get("debt_eq"), 0.5)),
        "weak": _all(_lt(r.get("sales_yoy"), 0), _lt(r.get("margin"), r.get("margin_prev"))),
    }


def _pct_rank(vals, x):
    return 100.0 * (sum(v < x for v in vals) + 0.5 * sum(v == x for v in vals)) / len(vals)


def build(rows, asked, made_at):
    """rows: one dict per stock from the collector -> the payload the page reads (screens, 0-100 score, sector medians)."""
    rows = [dict(r) for r in rows]
    for r in rows:
        r["earn_yield"] = round(100 / r["pe"], 2) if (r.get("pe") or 0) > 0 else None
    med = {}
    for s in sorted({r["sector"] for r in rows if r.get("sector")}):
        g = [r for r in rows if r.get("sector") == s]
        med[s] = {"n": len(g)}
        for k in ("pe", "pb", "roe", "sales_yoy", "profit_yoy", "margin"):
            v = [r[k] for r in g if r.get(k) is not None and (k != "pe" or r[k] > 0)]
            med[s][k] = round(statistics.median(v), 2) if v else None
    pool = {k: [r[k] for r in rows if r.get(k) is not None] for k in SCORE_KEYS}
    for r in rows:
        r["screens"] = screens(r, (med.get(r.get("sector")) or {}).get("pe"))
        got = [_pct_rank(pool[k], r[k]) for k in SCORE_KEYS if r.get(k) is not None]
        r["score"] = round(sum(got) / len(got), 1) if len(got) >= 4 else None
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["symbol"]))
    return {"made_at_utc": made_at, "asked": asked, "got": len(rows), "screens": SCREENS, "sectors": med, "rows": rows}


def _fetch():
    import requests
    r = requests.get(URL.format(repo=os.environ.get("GITHUB_SYNC_REPO", "harshv0029/tv-paper-bot")), timeout=6)
    r.raise_for_status()
    p = r.json()
    if not p.get("rows"):
        raise ValueError("file has no rows")
    return p


def payload(now=None):
    """The last good file; asked again every 6 h, or 5 min after a failure. One fetch at a time; never raises."""
    now = time.time() if now is None else now
    with _LOCK:
        if now >= _ST["next_at"]:
            try:
                _ST.update(payload=_fetch(), next_at=now + FRESH_S, error=None)
            except Exception as e:  # noqa: BLE001
                _ST.update(next_at=now + RETRY_S, error=f"{type(e).__name__}: {e}"[:160])
        return {**(_ST["payload"] or {"rows": [], "sectors": {}, "screens": SCREENS}), "last_error": _ST["error"]}
