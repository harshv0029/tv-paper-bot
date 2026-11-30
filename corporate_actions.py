"""B-1765: corporate actions (bonus, split, consolidation) for open positions.

On the ex-date the exchange re-bases the price: a 1:1 bonus halves it, a 10 -> 2 face-value split divides it by 5.
Our stored entry, stop, trail and target prices are in the old scale, so without an adjustment a held long reads as a
-50% loss, its stop is "breached" at the open and the bot market-sells a position that did not move (TECHM 1:1 bonus,
ex 30-Nov-2026: 14 rejected market SELLs and a SELL stop at 1764.5 with LTP 906).

factor = new price / old price for the same holding value:
  bonus a:b (a new shares for every b held)  -> b / (a + b)        (1:1 -> 0.5, 1:2 -> 0.6667, 3:1 -> 0.25)
  split from FV x to FV y                     -> y / x              (10 -> 2 = 0.2)
  consolidation from FV x to FV y (y > x)    -> y / x              (1 -> 10 = 10.0)
Prices are multiplied by factor and share counts divided by it. Dividends and rights are ignored (no share-count
change; the price move is small and a real stop should see it).

Sources, in order: NSE corporate actions API (official), then Yahoo splits (yfinance records bonuses as splits).
Every fetch is best effort and never raises.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import time

_BONUS = re.compile(r"\bbonus\b[^0-9]*(\d+)\s*:\s*(\d+)", re.I)
_FV = re.compile(r"(?:split|sub-?division|consolidat)\D*?(?:from\s*)?(?:rs\.?|re\.?|inr)?\s*(\d+(?:\.\d+)?)\s*/?-?\s*"
                 r"(?:per\s*share\s*)?(?:to|-)\s*(?:rs\.?|re\.?|inr)?\s*(\d+(?:\.\d+)?)", re.I)
# Standard ratios a corporate action produces; a price gap close to one of these is suspicious (see suspect_factor).
STANDARD_FACTORS = (0.5, 2 / 3, 1 / 3, 0.25, 0.2, 0.1, 0.6, 0.75, 0.8, 0.4, 0.125, 1 / 6)


def parse_factor(purpose: str):
    """Price factor for an NSE corporate-action purpose text, or None when it does not re-base the price."""
    p = str(purpose or "")
    m = _BONUS.search(p)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a > 0 and b > 0:
            return b / (a + b)
    m = _FV.search(p)
    if m:
        old, new = float(m.group(1)), float(m.group(2))
        if old > 0 and new > 0 and old != new:
            return new / old
    return None


def _nse_date(s: str):
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            continue
    return None


def fetch_nse(symbol: str, since: dt.date, until: dt.date, timeout: float = 8.0) -> tuple:
    """(events, error). events: [{"ex_date": date, "factor": f, "purpose": str, "source": "nse"}]."""
    import http.cookiejar
    import urllib.request
    sym = str(symbol).upper().replace(".NS", "").replace("-EQ", "")
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    hdrs = {"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"}
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        req = urllib.request.Request("https://www.nseindia.com/companies-listing/corporate-filings-actions",
                                     headers=dict(hdrs, Accept="text/html,*/*"))
        with opener.open(req, timeout=timeout) as r:
            r.read(2000)
    except Exception:  # noqa: BLE001 - the API call below may still work
        pass
    url = ("https://www.nseindia.com/api/corporates-corporateActions?index=equities&symbol=" + sym
           + "&from_date=" + since.strftime("%d-%m-%Y") + "&to_date=" + until.strftime("%d-%m-%Y"))
    try:
        req = urllib.request.Request(url, headers=dict(hdrs, Accept="application/json, text/plain, */*",
                                                       Referer="https://www.nseindia.com/companies-listing/"
                                                               "corporate-filings-actions"))
        with opener.open(req, timeout=timeout) as r:
            payload = json.loads(r.read(2_000_000).decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001
        return [], "nse: " + str(e)[:160]
    rows = payload if isinstance(payload, list) else (payload or {}).get("data") or []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("series") or "EQ").upper() not in ("EQ", "BE", ""):
            continue
        ex = _nse_date(row.get("exDate") or row.get("exdate") or "")
        f = parse_factor(row.get("subject") or row.get("purpose") or "")
        if ex and f and since <= ex <= until:
            out.append({"ex_date": ex, "factor": f, "purpose": str(row.get("subject") or row.get("purpose")),
                        "source": "nse"})
    return out, None


def fetch_yahoo(symbol: str, since: dt.date, until: dt.date) -> tuple:
    """(events, error) from yfinance splits (ratio r new-for-old -> factor 1/r)."""
    try:
        import yfinance as yf
        s = yf.Ticker(symbol if symbol.endswith(".NS") else symbol + ".NS").splits
    except Exception as e:  # noqa: BLE001
        return [], "yahoo: " + str(e)[:160]
    out = []
    try:
        for idx, ratio in s.items():
            d = idx.date() if hasattr(idx, "date") else _nse_date(str(idx)[:10])
            r = float(ratio)
            if d and since <= d <= until and r > 0 and abs(r - 1) > 1e-6:
                out.append({"ex_date": d, "factor": 1.0 / r, "purpose": f"yahoo split ratio {r:g}",
                            "source": "yahoo"})
    except Exception as e:  # noqa: BLE001
        return [], "yahoo parse: " + str(e)[:160]
    return out, None


_cache: dict = {}
_CACHE_TTL_S = 3 * 3600


def actions_for(symbol: str, since: dt.date, until: dt.date, fetchers=None) -> dict:
    """{"events": [...], "errors": [...], "checked": bool}. checked=True when at least one source answered (an empty
    list then means "no corporate action"). Cached per (symbol, since, until) for 3 h."""
    key = (symbol, since, until)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < (_CACHE_TTL_S if hit[1]["checked"] else 600) and fetchers is None:
        return hit[1]
    errors, events, checked = [], [], False
    for fn in (fetchers or (fetch_nse, fetch_yahoo)):
        ev, err = fn(symbol, since, until)
        if err:
            errors.append(err)
            continue
        checked = True
        if ev:
            events = ev
            break
    seen, uniq = set(), []
    for e in sorted(events, key=lambda e: e["ex_date"]):
        if e["ex_date"] not in seen:
            seen.add(e["ex_date"])
            uniq.append(e)
    res = {"events": uniq, "errors": errors, "checked": checked}
    if fetchers is None:
        _cache[key] = (time.time(), res)
    return res


def suspect_factor(live: float, ref: float, tol: float = 0.04):
    """The standard corporate-action factor that live/ref is within `tol` (relative) of, else None. Only gaps of
    40%+ are considered (a real overnight move that size is rare; a bonus or split is not)."""
    try:
        live, ref = float(live), float(ref)
    except (TypeError, ValueError):
        return None
    if live <= 0 or ref <= 0:
        return None
    r = live / ref
    if 0.6 < r < 1.67:
        return None
    for f in STANDARD_FACTORS + tuple(1 / x for x in STANDARD_FACTORS):
        if abs(math.log(r / f)) <= tol:
            return f
    return None


def needs_scaling(stored: float, live: float, factor: float) -> bool:
    """True when `stored` is still in the pre-action scale relative to `live` (guards double application): the
    scaled value is closer (in log terms) to the live price than the stored one."""
    try:
        stored, live = float(stored), float(live)
    except (TypeError, ValueError):
        return True
    if stored <= 0 or live <= 0:
        return True
    return abs(math.log(stored * factor / live)) < abs(math.log(stored / live))
