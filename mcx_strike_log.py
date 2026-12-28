"""B-2210 (user 24-Dec-2026: "Keep addition and storing data so that ur next investigation is more productive").
Once a minute in MCX hours: for each commodity the bot may buy options on, every call and put near the price, one text line per look, so a commodity option
trade can be replayed later (the 5-minute option candles cover NSE and BSE only; Kotak serves no option history).

No decision reads the stored file. The same looks (every EVERY_S, stored once a minute) also feed the 5-minute activity
watch in memory (B-2209), as the index and stock watch does for NSE. No account data. No Upstash.
Render keeps KEEP_DAYS day files; .github/workflows/mcx-strike-log.yml moves them to the market-data-v1 release.
Line: {"t": epoch s, "u": underlying, "f": [ltp, bid, ask, volume, oi] of the future, "x": option expiry,
       "k": [[strike, "C" or "P", ltp, bid, ask, volume, oi], ...]}"""
from __future__ import annotations

import datetime as dt
import glob
import gzip
import json
import os
import re
import time
import urllib.request

try:
    import nse_fo_chain as nfc
except ImportError:  # the export job and research need no Kotak SDK
    nfc = None

EVERY_S = 30     # looks; the activity watch needs one in every minute
STORE_EVERY_S = 55
BAND = 10       # strikes on each side of the price, as far as the entry picker goes
KEEP_DAYS = 4
MAX_DAY_BYTES = 12_000_000  # a full day is about 2 MB per commodity; past this the day stops growing
RELEASE = "https://github.com/harshv0029/tv-paper-bot/releases/download/market-data-v1"
STATE = {"looks": 0, "last_ts": None, "last_strikes": 0, "errors": 0, "last_error": None}
_LAST_STORED: dict = {}


def folder() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(os.environ.get("DB_PATH", "paper_trades.db"))), "mcx_strikes")


def _ist(ts=None) -> dt.datetime:
    return dt.datetime.fromtimestamp(time.time() if ts is None else ts, dt.timezone(dt.timedelta(hours=5, minutes=30)))


def _vals(q) -> list:
    liq = nfc.parse_option_liquidity([q])
    return [nfc._extract_ltp([q]), liq["bid"], liq["ask"], liq["volume"], liq["open_interest"]]


def look(underlying: str, now: float | None = None) -> dict | None:
    """One look at the future and the strikes the entry picker would see (same expiry window). None = nothing readable."""
    now = time.time() if now is None else now
    fut, err = nfc.select_nse_future(underlying)
    if fut is None:
        raise RuntimeError(f"no future: {err}")
    seg = fut["exchange_segment"]
    fq = nfc.quote_batch([fut["instrument_token"]], seg).get(str(fut["instrument_token"]))
    spot = nfc._extract_ltp([fq]) if fq else None
    if not spot:
        return None
    picked, expiry = {}, None
    for ot in ("CE", "PE"):
        rows, err = nfc._fo_rows(underlying, ot.lower())
        by: dict = {}
        for r in rows if not err else []:
            try:
                by.setdefault(nfc._parse_expiry(r["pExpiryDate"]), []).append((float(r["dStrikePrice;"]) / 100.0, r))
            except Exception:  # noqa: BLE001 - an unreadable scrip row is left out
                continue
        days = {e: (e - _ist(now).date()).days for e in by}
        pool = ([e for e, d in days.items() if nfc.OPTIONS_MIN_DTE <= d <= nfc.OPTIONS_MAX_DTE]
                or [e for e, d in days.items() if d >= 0])
        if not pool:
            continue
        expiry = min(pool)
        chain = sorted(by[expiry], key=lambda x: x[0])
        i0 = min(range(len(chain)), key=lambda i: abs(chain[i][0] - spot))
        for k, r in chain[max(0, i0 - BAND):i0 + BAND + 1]:
            picked[str(r["pSymbol"])] = (k, ot[0])
    quotes = nfc.quote_batch(list(picked), seg) if picked else {}
    ks = [[k, side, *_vals(quotes[t])] for t, (k, side) in picked.items() if t in quotes]
    for t, q in quotes.items():  # B-2209: the 5-minute activity watch of a real commodity option buy
        liq = nfc.parse_option_liquidity([q])
        nfc.record_vol_sample(t, liq["volume"], nfc._extract_ltp([q]), spread=nfc._spread_pct(liq), oi=liq["open_interest"])
    if not ks:
        return None
    return {"t": round(now), "u": underlying, "f": _vals(fq), "x": expiry.isoformat(), "k": ks}


def record(underlyings, now: float | None = None) -> int:
    """Looks at each underlying once and appends the lines. Never raises. Returns lines written."""
    n = 0
    for u in underlyings:
        try:
            row = look(u, now)
            if not row or row["t"] - _LAST_STORED.get(u, 0) < STORE_EVERY_S:
                continue
            os.makedirs(folder(), exist_ok=True)
            path = os.path.join(folder(), f"{_ist(row['t']):%Y-%m-%d}.jsonl")
            if not os.path.exists(path):
                _prune()
            elif os.path.getsize(path) > MAX_DAY_BYTES:
                continue
            with open(path, "a") as f:
                f.write(json.dumps(row, separators=(",", ":")) + "\n")
            _LAST_STORED[u] = row["t"]
            n += 1
            STATE.update(looks=STATE["looks"] + 1, last_ts=row["t"], last_strikes=len(row["k"]), last_error=None)
        except Exception as e:  # noqa: BLE001
            STATE.update(errors=STATE["errors"] + 1, last_error=f"{type(e).__name__}: {e}"[:160])
    return n


def _prune() -> None:
    for p in sorted(glob.glob(os.path.join(folder(), "*.jsonl")))[:-(KEEP_DAYS - 1)]:
        os.remove(p)


def read_local(day: str, after: int = 0) -> list:
    """The day's looks on this disk with t > after (dicts, oldest first)."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise ValueError("day must be YYYY-MM-DD")
    out = []
    try:
        with open(os.path.join(folder(), f"{day}.jsonl")) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:  # a line cut by a restart
                    continue
                if r.get("t", 0) > after:
                    out.append(r)
    except FileNotFoundError:
        pass
    return out


def merge(old: list, new: list) -> list:
    """Looks of one day, one per underlying and second, oldest first. Nothing already stored is lost."""
    return [r for _, r in sorted({(r["t"], r["u"]): r for r in [*old, *new]}.items())]


def load_day(day: str) -> list:
    """Research read of a stored day from the market-data-v1 release."""
    with urllib.request.urlopen(f"{RELEASE}/mcx_strikes__{day}.jsonl.gz", timeout=60) as r:
        return [json.loads(x) for x in gzip.decompress(r.read()).splitlines() if x]


def loop(main, sleep=time.sleep, rounds=None) -> None:
    """Own daemon thread, MCX hours only. Reads quotes; places nothing."""
    k = 0
    while rounds is None or k < rounds:
        t0 = time.time()
        try:
            if main._mcx_session_live():
                record(sorted({v for v in main._REAL_OPTION_UNDERLYING.values()
                               if str(nfc._UNDERLYING_TO_SEGMENT.get(v, "")).startswith("mcx")}))
        except Exception as e:  # noqa: BLE001
            STATE.update(errors=STATE["errors"] + 1, last_error=f"{type(e).__name__}: {e}"[:160])
        k += 1
        sleep(max(1.0, EVERY_S - (time.time() - t0)))
