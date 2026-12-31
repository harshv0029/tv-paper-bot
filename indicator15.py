"""B-2281 (user 2026-12-31: "one intra day indicator which is giving me just buy or sell signal"; "Build it and if pfnet >1 then make this active
for live trading too, across the instruments and category wherever applicable"; the decision uses the combined backtest, all days together).

One indicator on finished 15-minute candles:
  SELL  under the day's VWAP, EMA 9 under EMA 21, MACD under its signal, RSI under 50, NIFTY under its open, 65% or more of the real-money stocks under
        their open, volume under the usual volume of that quarter of an hour; candles closing 11:15 to 13:00 IST.
  BUY   close more than 2 standard deviations under its 20-candle average, volume under the usual; candles closing 13:15 to 14:30 IST.
Stop 2 x ATR14 of the 15-minute candles, target the same distance, out the same day.
  shares SELL   the short engine (paper row, then the real order inside every limit)
  index SELL    market_day.INDEX: NIFTY and BANKNIFTY, a future or a bought put, inside every limit
  shares BUY, commodity SELL   paper only, own table (indicator15_paper)
series(), sell() and buy() are the rules; scripts/indicator15_replay.py and the live bot call the same functions. `m` = main."""
from __future__ import annotations

import datetime as dt
import threading
import time

import numpy as np
import pandas as pd

T_SELL = "ind15__fivevote_breadth65__short__15m__atr2d0_t1r__v1"
T_BUY = "ind15__lowband2sd__long__15m__atr2d0_t1r__v1"
T_MCX = "ind15__fourvote_mcx__short__15m__atr4d0_eod__v1"
SHORT_TAGS = frozenset({T_SELL})
PAPER = {T_BUY: "buy", T_MCX: "commodity"}
STOP_ATR = {T_SELL: 2.0, T_BUY: 2.0, T_MCX: 4.0}
SELL_FROM, SELL_TO = 11 * 60, 12 * 60 + 45      # candle START minutes
BUY_FROM, BUY_TO = 13 * 60, 14 * 60 + 15
LATE_MIN = 10                                   # a signal is traded within 10 minutes of its candle's close
DOWN_NET = 0.3                                  # stocks under their open less stocks over it, as a share of all: 65% against 35%
MIN_SHARE, MIN_STOCKS, FRESH_S = 0.8, 100, 300
OUT_MIN = {T_BUY: 15 * 60, T_MCX: 23 * 60}
MCX = ("GC=F", "SI=F", "CL=F", "NG=F")
MAX_BUYS_A_DAY = 10
COST = {T_BUY: 0.10, T_MCX: 0.08}
SAY = "15-minute Sell: under VWAP, EMA 9 under 21, MACD and RSI weak, NIFTY down, 65% of the stocks falling, low volume"
TABLE = "indicator15_paper"
DDL = (f"CREATE TABLE IF NOT EXISTS {TABLE} (id INTEGER PRIMARY KEY AUTOINCREMENT, tag TEXT NOT NULL, symbol TEXT NOT NULL, day TEXT NOT NULL, "
       "status TEXT NOT NULL, opened_ts REAL NOT NULL, entry_px REAL NOT NULL, stop_px REAL NOT NULL, target_px REAL, last_px REAL, close_ts REAL, "
       "exit_px REAL, close_reason TEXT, net_pct REAL, UNIQUE(tag, symbol, day))")
MARKET_TABLE = "indicator15_market"             # B-2297: what the market check read, once per Sell-window candle (View 11 shows it; no rule reads it)
MARKET_DDL = (f"CREATE TABLE IF NOT EXISTS {MARKET_TABLE} (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, min INTEGER NOT NULL, "
              "nifty REAL NOT NULL, down REAL NOT NULL, saved_ts REAL NOT NULL, UNIQUE(day, min))")
STATE = {"day": None}
_LOCK = threading.RLock()


# ------------------------------------------------------------------------------------------------------------------- rules
def _frame(df, open_min, end_min):
    t = pd.to_datetime(df["Date"])
    t = (t if t.dt.tz is not None else t.dt.tz_localize("UTC")).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)   # a bare time is UTC, as everywhere
    d = pd.DataFrame({k: df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close", "Volume")}, index=pd.DatetimeIndex(t))
    x = d.index.hour * 60 + d.index.minute
    return d[(x >= open_min) & (x < end_min) & ((x - open_min) % 15 == 0)].dropna(subset=["Open", "Close"])


def series(df, open_min=555, end_min=930, use_volume=True):
    """Per candle: votes (VWAP, EMA, MACD, RSI: -4 = all four weak), low band (z), quiet (volume under the usual), move since the open, ATR."""
    d = _frame(df, open_min, end_min)
    c, day = d["Close"], d.index.normalize()
    pc = c.shift()
    atr = pd.concat([d["High"] - d["Low"], (d["High"] - pc).abs(), (d["Low"] - pc).abs()], axis=1).max(axis=1).ewm(alpha=1 / 14, adjust=False).mean()
    v = d["Volume"].where(d["Volume"] > 0, 0.0) if use_volume else pd.Series(1.0, d.index)
    tp = (d["High"] + d["Low"] + c) / 3
    vwap = (tp * v).groupby(day).cumsum() / v.groupby(day).cumsum().replace(0, np.nan)
    ew = lambda x, n: x.ewm(span=n, adjust=False).mean()  # noqa: E731
    macd = ew(c, 12) - ew(c, 26)
    up, dn = (c - pc).clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(), (pc - c).clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    mins = d.index.hour * 60 + d.index.minute
    usual = d["Volume"].groupby(mins).transform(lambda x: x.rolling(10, min_periods=3).mean().shift(1))
    out = pd.DataFrame({
        "votes": np.sign(c - vwap) + np.sign(ew(c, 9) - ew(c, 21)) + np.sign(macd - ew(macd, 9)) + np.sign(up - dn),
        "z": (c - c.rolling(20).mean()) / c.rolling(20).std(), "quiet": (d["Volume"] < usual) if use_volume else True,
        "move": c / d["Open"].groupby(day).transform("first") - 1, "atr": atr, "close": c, "min": mins}, index=d.index)
    out.iloc[:26, out.columns.get_loc("votes")] = np.nan     # the averages need a day of candles
    return out


def sell(r, nifty_move, net_down) -> bool:
    return bool(r["votes"] <= -4 and r["quiet"] and nifty_move < 0 and net_down > DOWN_NET and SELL_FROM <= r["min"] <= SELL_TO and r["atr"] > 0)


def buy(r) -> bool:
    return bool(r["z"] < -2 and r["quiet"] and BUY_FROM <= r["min"] <= BUY_TO and r["atr"] > 0)


def sell_mcx(r) -> bool:
    return bool(r["votes"] <= -4 and r["move"] < 0 and r["quiet"] and SELL_FROM <= r["min"] <= SELL_TO and r["atr"] > 0)


def stop_price(tag, px, atr) -> float:
    d = min(STOP_ATR[tag] * atr, 0.05 * px)
    return px + d if tag != T_BUY else px - d


# ------------------------------------------------------------------------------------------------------------------- live
def _roll(today):
    if STATE.get("day") != today:
        STATE.clear()
        STATE.update(day=today, opens={}, signals={}, nifty=None, nifty_ts=0.0, note="", buys=0)


def _px(t, now_ts):
    try:
        return float(t["ltp"]) if t and float(t["ltp"]) > 0 and now_ts - float(t.get("updated_at_utc") or 0) <= FRESH_S else None
    except (TypeError, ValueError, KeyError):
        return None


def index_px(m, ticks, symbol, now_ts):
    """The live price of an index; without one the close of its newest 5-minute candle, if that is at most 10 minutes old (B-2295)."""
    px = _px(ticks.get(symbol), now_ts)
    if px:
        return px
    try:
        d = _frame5(m.fetch_ohlc(symbol, "5d", "5m"))
        return float(d.iloc[-1]) if len(d) and 0 <= now_ts - d.index[-1] <= 600 and float(d.iloc[-1]) > 0 else None
    except Exception:  # noqa: BLE001 - no candles: no price
        return None


def _frame5(df):
    """Closes by the epoch second of their candle's start."""
    t = pd.to_datetime(df["Date"])
    t = t.dt.tz_convert("UTC") if t.dt.tz is not None else t.dt.tz_localize("UTC")
    return pd.Series(df["Close"].to_numpy(float), index=[x.timestamp() for x in t]).dropna()


def note_open(today, symbol, df):
    """The day's first price of a stock, from the candles the engine reads anyway."""
    with _LOCK:
        _roll(today)
        if symbol in STATE["opens"]:
            return
    t = pd.to_datetime(df["Date"])
    t = t.dt.tz_convert("Asia/Kolkata") if t.dt.tz is not None else t.dt.tz_localize("UTC").dt.tz_convert("Asia/Kolkata")
    hit = np.flatnonzero((t.dt.strftime("%Y-%m-%d") == today).to_numpy())
    if len(hit) and t.iloc[hit[0]].hour * 60 + t.iloc[hit[0]].minute == 555 and float(df["Open"].iloc[hit[0]]) > 0:
        STATE["opens"][symbol] = float(df["Open"].iloc[hit[0]])


def market(m, today, now_ts):
    """(NIFTY's move since its open, stocks down less stocks up as a share of all), or None while it is not known."""
    import kotak_live_feed
    ticks, univ = kotak_live_feed.get_live_ticks(), m._breadth_symbols()
    with _LOCK:
        _roll(today)
        moves = [np.sign(p / STATE["opens"][s] - 1) for s in univ if s in STATE["opens"] and (p := _px(ticks.get(s), now_ts))]
    if len(moves) < max(MIN_STOCKS, MIN_SHARE * len(univ)):
        STATE["note"] = f"{len(moves)} of {len(univ)} stocks have an open and a live price"
        return None
    if STATE["nifty"] is None and now_ts >= STATE["nifty_ts"]:
        STATE["nifty_ts"] = now_ts + 60
        d = _frame(m.fetch_ohlc("^NSEI", "5d", "15m"), 555, 930)
        d = d[d.index.strftime("%Y-%m-%d") == today]
        STATE["nifty"] = float(d["Open"].iloc[0]) if len(d) and d.index[0].hour * 60 + d.index[0].minute == 555 else None
    n = index_px(m, ticks, "^NSEI", now_ts)
    if not STATE["nifty"] or not n:
        STATE["note"] = "NIFTY's open or live price is missing"
        return None
    STATE["note"] = ""
    return n / STATE["nifty"] - 1, -float(np.mean(moves))


def last_candle(s, now):
    """The candle that closed at most LATE_MIN minutes ago, or None (an older one is no signal any more)."""
    naive = now.replace(tzinfo=None)
    for t in reversed(s.index[-2:]):
        age = (naive - (t.to_pydatetime() + dt.timedelta(minutes=15))).total_seconds() / 60
        if age >= 0:
            return s.loc[t] if age <= LATE_MIN else None
    return None


def _in(mins, a, b):
    return a + 15 <= mins <= b + 15 + LATE_MIN


def due(m, conn, symbol, df5, now, now_ts=None):
    """From the short engine's scan of one stock. SELL -> its ATR (the engine opens the short); a BUY goes to the paper table. Else None."""
    now_ts, today, mins = now_ts or time.time(), f"{now:%Y-%m-%d}", now.hour * 60 + now.minute
    note_open(today, symbol, df5)
    s_win, b_win = _in(mins, SELL_FROM, SELL_TO), _in(mins, BUY_FROM, BUY_TO)
    if not s_win and not b_win:
        return None
    mk = market(m, today, now_ts) if s_win else None
    if s_win and (mk is None or mk[0] >= 0 or mk[1] <= DOWN_NET) and not b_win:
        if mk is None:
            m._remark(T_SELL, "short", "skipped_too_few_live_prices", symbol, STATE["note"])
        return None
    r = last_candle(series(m.fetch_ohlc(symbol, "5d", "15m")), now)
    if r is None:
        return None
    if mk and sell(r, *mk):
        STATE["signals"][symbol] = {"side": "SELL", "ist": f"{now:%H:%M}", "price": float(r["close"]), "atr": float(r["atr"])}
        return float(r["atr"])
    if b_win and buy(r):
        STATE["signals"][symbol] = {"side": "BUY", "ist": f"{now:%H:%M}", "price": float(r["close"]), "atr": float(r["atr"])}
        _paper_open(m, conn, T_BUY, symbol, float(r["atr"]) / float(r["close"]), today, now_ts)
    return None


def index_sell(m, symbol, now, now_ts=None) -> bool:
    """market_day.py asks this for NIFTY and BANKNIFTY (an index has no volume of its own)."""
    now_ts, mins = now_ts or time.time(), now.hour * 60 + now.minute
    if not _in(mins, SELL_FROM, SELL_TO):
        return False
    mk = market(m, f"{now:%Y-%m-%d}", now_ts)
    if not mk or mk[0] >= 0 or mk[1] <= DOWN_NET:
        return False
    r = last_candle(series(m.fetch_ohlc(symbol, "5d", "15m"), use_volume=False), now)
    if r is None or not sell(r, *mk):
        return False
    STATE["signals"][symbol] = {"side": "SELL", "ist": f"{now:%H:%M}", "price": float(r["close"]), "atr": float(r["atr"])}
    return True


def _paper_open(m, conn, tag, symbol, atr_frac, today, now_ts):
    import kotak_live_feed
    px = _px(kotak_live_feed.get_live_tick(symbol), now_ts)
    if not px:
        m._remark(tag, PAPER[tag], "skipped_no_live_tick", symbol)
        return
    if tag == T_BUY and conn.execute(f"SELECT COUNT(*) FROM {TABLE} WHERE tag = ? AND day = ?", (tag, today)).fetchone()[0] >= MAX_BUYS_A_DAY:
        return
    stop = stop_price(tag, px, atr_frac * px)
    cur = conn.execute(f"INSERT OR IGNORE INTO {TABLE} (tag, symbol, day, status, opened_ts, entry_px, stop_px, target_px, last_px) VALUES (?,?,?,'open',?,?,?,?,?)",
                       (tag, symbol, today, now_ts, px, stop, 2 * px - stop if tag == T_BUY else None, px))
    conn.commit()
    if cur.rowcount:
        m._remark(tag, PAPER[tag], "paper_opened", symbol)


def save_market(m, conn, now, now_ts) -> bool:
    """Keeps the market check of the candle that just closed, for View 11. Only a record: no entry reads it."""
    mins, today = now.hour * 60 + now.minute, f"{now:%Y-%m-%d}"
    c = mins - mins % 15 - 15
    if not SELL_FROM <= c <= SELL_TO or mins % 15 > LATE_MIN or conn.execute(f"SELECT 1 FROM {MARKET_TABLE} WHERE day = ? AND min = ?", (today, c)).fetchone():
        return False
    mk = market(m, today, now_ts)
    if not mk:
        return False
    conn.execute(f"INSERT OR IGNORE INTO {MARKET_TABLE} (day, min, nifty, down, saved_ts) VALUES (?,?,?,?,?)", (today, c, round(mk[0], 6), round(mk[1], 4), now_ts))
    conn.execute(f"DELETE FROM {MARKET_TABLE} WHERE day < ?", (f"{now - dt.timedelta(days=60):%Y-%m-%d}",))
    conn.commit()
    return True


def step(m, conn, now=None, now_ts=None) -> int:
    """Once a minute: closes the paper rows of the own table, looks for the commodity Sell. Places no order."""
    now, now_ts = now or m.ist_now(), now_ts or time.time()
    today, mins, n = f"{now:%Y-%m-%d}", now.hour * 60 + now.minute, 0
    import kotak_live_feed
    ticks = kotak_live_feed.get_live_ticks()
    for r in [dict(x) for x in conn.execute(f"SELECT * FROM {TABLE} WHERE status = 'open'").fetchall()]:
        g, px = 1 if r["tag"] == T_BUY else -1, _px(ticks.get(r["symbol"]), now_ts)
        why = None
        if px and (px - r["stop_px"]) * g <= 0:
            why = "stop"
        elif px and r["target_px"] and (px - r["target_px"]) * g >= 0:
            why = "target"
        elif r["day"] < today:
            why, px = "stale_prev_day_close", r["last_px"]
        elif mins >= OUT_MIN[r["tag"]]:
            why = "same_day_out"
            px = px or r["last_px"]
        if why:
            net = round(100 * g * (px / r["entry_px"] - 1) - COST[r["tag"]], 4)
            conn.execute(f"UPDATE {TABLE} SET status = 'closed', close_ts = ?, exit_px = ?, last_px = ?, close_reason = ?, net_pct = ? WHERE id = ?",
                         (now_ts, px, px, why, net, r["id"]))
            n += 1
        elif px:
            conn.execute(f"UPDATE {TABLE} SET last_px = ? WHERE id = ?", (px, r["id"]))
    conn.commit()
    if _in(mins, SELL_FROM, SELL_TO):
        try:
            save_market(m, conn, now, now_ts)
        except Exception as e:  # noqa: BLE001 - a record for a page must never stop the paper rows
            print(f"[INDICATOR15] market record failed (non-fatal): {type(e).__name__}: {str(e)[:120]}")
        for s in MCX:
            if s not in ticks or conn.execute(f"SELECT 1 FROM {TABLE} WHERE tag = ? AND symbol = ? AND day = ?", (T_MCX, s, today)).fetchone():
                continue
            try:
                r = last_candle(series(m.fetch_ohlc(s, "5d", "15m"), 540, 1410), now)
                m._remark(T_MCX, "commodity", m._srm.SCANNED, s)
                if r is not None and sell_mcx(r):
                    _paper_open(m, conn, T_MCX, s, float(r["atr"]) / float(r["close"]), today, now_ts)
            except Exception as e:  # noqa: BLE001 - no candles, no signal
                m._remark(T_MCX, "commodity", "data_missing", s, f"15m {type(e).__name__}: {str(e)[:100]}")
    return n


def too_late(tag, mins) -> bool:
    return tag == T_SELL and not _in(mins, SELL_FROM, SELL_TO + 15)


def report(conn) -> dict:
    out = {"signals_today": dict(STATE.get("signals") or {}), "opens_known": len(STATE.get("opens") or {}), "note": STATE.get("note") or None, "rules": {}}
    for tag in PAPER:
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM {TABLE} WHERE tag = ? ORDER BY id DESC", (tag,)).fetchall()]
        net = [r["net_pct"] for r in rows if r["status"] == "closed" and not str(r["close_reason"]).startswith("stale")]
        lost = -sum(x for x in net if x < 0)
        out["rules"][tag] = {"paper_only": True, "trades": len(net), "wins": sum(x > 0 for x in net), "net_pct_sum": round(sum(net), 3),
                             "pfnet": round(sum(x for x in net if x > 0) / lost, 3) if lost else None, "rows": rows[:60]}
    return out
