"""B-2089 (user 2026-12-22 "keep storing this uptrend downtrend flag for now for each executed trade"): daily trend of the
underlying of every executed trade, real and paper. RECORD ONLY: nothing here is read by an entry, sizing or exit path.

up       = last close > EMA50, EMA20 > EMA50, EMA50 higher than SLOPE_BARS days ago, ADX(14) >= ADX_MIN, +DI > -DI
down     = the exact mirror
sideways = enough history, neither of the above
unknown  = fewer than MIN_BARS completed daily bars before the trade day

Only bars dated before the trade day count (no lookahead). One row per (day, symbol) in trend_day_flags; a trade is joined
to its row on read, so a day with 1,000 paper trades on NIFTY stores one row.
B-397: the row also keeps what the daily chart looked like at the last close before the trade (FACTS): RSI 14, ATR 14 in % of
price, volume against its 20-day average, and the distance in % from the 20-day high, the 250-day high and the 200-day average.
"""
import re
import time

import numpy as np
import pandas as pd

EMA_FAST, EMA_SLOW, SLOPE_BARS, ADX_N, ADX_MIN, MIN_BARS = 20, 50, 10, 14, 20.0, 60


def _ema(x, n):
    out = np.empty(len(x))
    a, e = 2.0 / (n + 1), float(x[0])
    for i, v in enumerate(x):
        e = v if i == 0 else a * v + (1 - a) * e
        out[i] = e
    return out


def _wilder(x, n):
    out = np.empty(len(x))
    e = float(x[0])
    for i, v in enumerate(x):
        e = v if i == 0 else e + (v - e) / n
        out[i] = e
    return out


def series(high, low, close):
    """Per-bar dict of arrays; every value at bar i uses bars <= i only."""
    h, l, c = (np.asarray(x, dtype=float) for x in (high, low, close))
    n = len(c)
    up, dn, tr = np.zeros(n), np.zeros(n), np.zeros(n)
    u, d = np.diff(h), -np.diff(l)
    up[1:] = np.where((u > d) & (u > 0), u, 0.0)
    dn[1:] = np.where((d > u) & (d > 0), d, 0.0)
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    atr, su, sd = _wilder(tr, ADX_N), _wilder(up, ADX_N), _wilder(dn, ADX_N)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi, mdi = 100 * su / atr, 100 * sd / atr
        dx = np.nan_to_num(100 * np.abs(pdi - mdi) / (pdi + mdi))
    return {"close": c, "fast": _ema(c, EMA_FAST), "slow": _ema(c, EMA_SLOW), "pdi": pdi, "mdi": mdi,
            "adx": _wilder(dx, ADX_N)}


def state_at(s, i, adx_min=ADX_MIN):
    if i + 1 < MIN_BARS:
        return "unknown"
    vals = [s[k][i] for k in ("close", "fast", "slow", "pdi", "mdi", "adx")] + [s["slow"][i - SLOPE_BARS]]
    if not np.all(np.isfinite(vals)):
        return "unknown"
    c, f, sl, p, m, a, sl0 = vals
    if a >= adx_min and c > sl and f > sl and sl > sl0 and p > m:
        return "up"
    if a >= adx_min and c < sl and f < sl and sl < sl0 and p < m:
        return "down"
    return "sideways"


FACTS = ("rsi14", "atr_pct", "vol_ratio", "from_high20", "from_high250", "from_avg200")


def facts_at(p):
    """The FACTS of the last bar of a frame of completed bars; a value without enough bars is left out."""
    h, l, c = (np.asarray(p[k], dtype=float) for k in ("High", "Low", "Close"))
    if not np.isfinite(c[-1]) or c[-1] <= 0:
        return {}
    d = np.diff(c, prepend=c[0])
    up, dn = _wilder(np.maximum(d, 0), 14)[-1], _wilder(np.maximum(-d, 0), 14)[-1]
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    out = {"rsi14": 100 * up / (up + dn) if up + dn > 0 else 50.0, "atr_pct": 100 * _wilder(tr, 14)[-1] / c[-1],
           "from_high20": 100 * (c[-1] / h[-20:].max() - 1)}
    if len(c) >= 250:
        out["from_high250"] = 100 * (c[-1] / h[-250:].max() - 1)
    if len(c) >= 200:
        out["from_avg200"] = 100 * (c[-1] / c[-200:].mean() - 1)
    if "Volume" in p:
        v = np.asarray(p["Volume"], dtype=float)
        if v[-21:-1].mean() > 0:
            out["vol_ratio"] = v[-1] / v[-21:-1].mean()
    return {k: round(float(x), 2) for k, x in out.items() if np.isfinite(x)}


def facts_text(row):
    """One plain line for the Remarks column, or None."""
    words = (("rsi14", "RSI 14 {:.0f}"), ("atr_pct", "daily range {:.1f}% of price"), ("vol_ratio", "volume {:.1f}x its 20-day average"),
             ("from_high20", "{:+.1f}% from the 20-day high"), ("from_high250", "{:+.1f}% from the 1-year high"),
             ("from_avg200", "{:+.1f}% from the 200-day average"))
    bits = [t.format(row[k]) for k, t in words if row.get(k) is not None]
    trend = {"up": "uptrend", "down": "downtrend", "sideways": "sideways"}.get(row.get("state"))
    return ", ".join(([trend] if trend else []) + bits) or None


def flag_for_day(df, day):
    """Row fields for one trade day from a daily frame (Date, High, Low, Close), or None when the frame is unusable."""
    if df is None or not len(df) or "Date" not in df:
        return None
    d = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")
    p = df[(d < day).to_numpy()]
    n = len(p)
    if n < MIN_BARS:
        return {"state": "unknown", "bars": n}
    s = series(p["High"], p["Low"], p["Close"])
    i = n - 1
    r = lambda x: round(float(x), 4)
    return {"state": state_at(s, i), "bars": n, "close": r(s["close"][i]), "ema_fast": r(s["fast"][i]),
            "ema_slow": r(s["slow"][i]), "ema_slow_prev": r(s["slow"][i - SLOPE_BARS]), "adx": r(s["adx"][i]), **facts_at(p)}


def relation(state, direction):
    """with / against / sideways / unknown / n/a (multi-leg has no single direction)."""
    if direction not in ("long", "short"):
        return "n/a"
    if state not in ("up", "down"):
        return state or "unknown"
    return "with" if (state == "up") == (direction == "long") else "against"


# Executed trades of every engine: (source, table, WHERE, symbol, direction, strategy, ts, result %). Direction is on the
# underlying: a bought put is short. Exit rows, skipped and failed attempts are left out.
SOURCES = (
    ("real_equity", "real_trades", "status = 'confirmed' AND strategy IS NOT NULL AND COALESCE(detail,'') NOT LIKE '[exit]%'",
     "symbol", "CASE side WHEN 'S' THEN 'short' ELSE 'long' END", "strategy", "ts", "NULL"),
    ("real_option", "real_fo_trades", "status = 'confirmed' AND side = 'B'", "leg_key", "NULL", "detail", "ts", "NULL"),
    ("paper_equity_or_option", "trades", "action = 'buy'", "symbol", "NULL", "strategy", "ts", "NULL"),
    ("paper_short_closed", "short_trades_closed", "1=1", "symbol", "'short'", "strategy", "ts",
     "100.0 * (entry_price - exit_price) / NULLIF(entry_price, 0)"),
    ("paper_swing_short_open", "signal_state_swing_short", "1=1", "symbol", "'short'", "strategy", "entry_ts", "NULL"),
    ("paper_news", "news_trades", "opened_ts IS NOT NULL", "symbol", "direction", "tag", "opened_ts", "pnl_pct"),
    ("paper_news_variant", "news_paper_variants", "opened_ts IS NOT NULL", "symbol", "direction", "tag", "opened_ts", "pnl_pct"),
    ("paper_view6", "fno_momo_paper_trades", "1=1", "underlying", "CASE option_type WHEN 'PE' THEN 'short' ELSE 'long' END",
     "tag", "opened_ts", "net_pct"),
    ("paper_view7", "fno_ml_paper_trades", "1=1", "underlying", "'multi'", "tag", "opened_ts", "net_pct"),
    ("paper_view8_9", "fno_fut_paper_trades", "1=1", "symbol", "direction", "tag", "opened_ts", "net_pct"),
    ("paper_mcx", "mcx_intraday_paper_trades", "1=1", "symbol", "direction", "tag", "opened_ts", "net_pct"),
    ("paper_index", "index_intraday_paper_trades", "1=1", "symbol", "direction", "tag", "opened_ts", "net_pct"),
)
_RIGHT = re.compile(r"(?:^|[^A-Z])(CE|PE|CALL|PUT)(?:$|[^A-Z])")


def underlying_of(raw, index_map):
    """(price-history symbol, option right or None) of a trade's symbol / leg key. "V6:NIFTY 24000 PE 29-Dec-2026" ->
    ("^NSEI", "PE"); "GOLDM:CALL" -> ("GC=F", "CE"); "TCS.NS" -> ("TCS.NS", None). index_map: F&O name -> symbol."""
    s = str(raw or "").strip()
    if not s:
        return None, None
    m = _RIGHT.search(s.upper())
    right = {"CALL": "CE", "PUT": "PE"}.get(m.group(1), m.group(1)) if m else None
    if s.startswith("V6:"):
        s = s[3:]
    name = re.split(r"[:\s]", s, maxsplit=1)[0]
    if not name or name.startswith("__"):
        return None, None
    if name in index_map:
        return index_map[name], right
    if name[0] == "^" or "." in name or "=" in name:
        return name, right
    return name + ".NS", right


def executed_trades(conn, index_map, since_ts):
    """Every executed trade since since_ts as dicts. A source that cannot be read is reported, never raised."""
    from datetime import datetime, timedelta, timezone
    ist = timezone(timedelta(hours=5, minutes=30))
    out, errors = [], {}
    for src, table, where, sym, direction, tag, ts, res in SOURCES:
        try:
            rows = conn.execute(f"SELECT {sym}, {direction}, {tag}, {ts}, {res} FROM {table} WHERE {where} AND {ts} >= ?",
                                (since_ts,)).fetchall()
        except Exception as e:  # noqa: BLE001
            errors[src] = str(e)[:120]
            continue
        for r in rows:
            u, right = underlying_of(r[0], index_map)
            if not u:
                continue
            tag_v = str(r[2] or "")
            if src == "real_option":
                m = re.search(r"(?:strategy_tag|tag)=([^\s;,]+)", tag_v)
                tag_v = m.group(1) if m else ""
            d = r[1] or ("short" if right == "PE" else "long")
            if "STRADDLE" in str(r[0]).upper():
                d = "multi"
            out.append({"source": src, "symbol": u, "direction": d, "strategy": tag_v, "ts": float(r[3]),
                        "day": datetime.fromtimestamp(float(r[3]), ist).strftime("%Y-%m-%d"), "result_pct": r[4]})
    return out, errors


COLS = ("state", "bars", "close", "ema_fast", "ema_slow", "ema_slow_prev", "adx", *FACTS)


def collect(conn, fetch, index_map, since_ts, max_symbols=15, skip=()):
    """Stores the missing (day, symbol) rows, newest trades first, at most max_symbols fetches. Returns a summary."""
    trades, errors = executed_trades(conn, index_map, since_ts)
    have = {(r[0], r[1]) for r in conn.execute("SELECT day, symbol FROM trend_day_flags").fetchall()}
    need: dict = {}
    for t in sorted(trades, key=lambda t: -t["ts"]):
        if (t["day"], t["symbol"]) not in have and t["symbol"] not in skip:
            need.setdefault(t["symbol"], set()).add(t["day"])
    stored, failed = 0, []
    for sym in list(need)[:max_symbols]:
        try:
            df = fetch(sym)
        except Exception:  # noqa: BLE001
            df = None
        rows = [(d, flag_for_day(df, d)) for d in sorted(need[sym])]
        if any(f is None for _, f in rows):
            failed.append(sym)
            continue
        conn.executemany(f"INSERT OR IGNORE INTO trend_day_flags (day, symbol, computed_ts, {','.join(COLS)}) VALUES "
                         f"(?,?,?,{','.join('?' for _ in COLS)})",
                         [(d, sym, time.time(), *(f.get(c) for c in COLS)) for d, f in rows])
        conn.commit()  # one short write per symbol, no lock held while fetching
        stored += len(rows)
    return {"trades": len(trades), "stored": stored, "failed": failed, "errors": errors,
            "symbols_left": max(0, len(need) - max_symbols)}


def joined(conn, index_map, since_ts):
    """Each executed trade with its trend, and counts by source x direction x relation."""
    trades, errors = executed_trades(conn, index_map, since_ts)
    flags = {(r["day"], r["symbol"]): dict(r) for r in conn.execute("SELECT * FROM trend_day_flags").fetchall()}
    summary: dict = {}
    for t in trades:
        f = flags.get((t["day"], t["symbol"])) or {}
        t.update(trend=f.get("state"), adx=f.get("adx"), at_entry=facts_text(f), relation=relation(f.get("state"), t["direction"]) if f else "pending")
        k = (t["source"], t["direction"], t["relation"])
        s = summary.setdefault(k, {"source": k[0], "direction": k[1], "relation": k[2], "n": 0, "n_result": 0, "win": 0.0, "loss": 0.0})
        s["n"] += 1
        if t["result_pct"] is not None:
            v = float(t["result_pct"])
            s["n_result"] += 1
            s["win" if v > 0 else "loss"] += abs(v)
    for s in summary.values():
        w, l = s.pop("win"), s.pop("loss")
        s["pf"] = round(w / l, 3) if l > 0 else None
    return {"trades": sorted(trades, key=lambda t: -t["ts"]), "summary": sorted(summary.values(), key=lambda s: -s["n"]), "errors": errors}
