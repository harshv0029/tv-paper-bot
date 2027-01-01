"""B-2308 (user 2026-12-31: "Ut bot alerts 1,10 / Linreg candles 11,11", "Yes build and wire all / Which give pfnet >1").

UT Bot: a trailing stop key x ATR(10, Wilder) from the close; Buy / Sell when the close crosses it. LinReg candles: the 11-candle regression of open
and close; signal line = 11-candle average of the regressed close. docs/utbot_rules.json holds every rule that passed PFnet 1 at the traded cost with
30 trades or more (docs/research/utbot_linreg_20261231.py; the best of 210 stop / exit mixes each, so the number flatters).
  entry  ut = the cross | ut_and_lin = the cross with a coloured candle on the right side of the line | agree = the first candle on which both say so
  exit   utflip = the opposite UT state | sigline = a close on the wrong side of the line; and the stop / target / trail of `rule`
  shares, 1d            the swing engine (paper row, then the real order inside every limit and the user's View 1 numbers)
  NIFTY, BANKNIFTY      View 8: paper future, then its real twin through market_day.real_open (every futures limit; one real leg an index and side)
  shares 1h / 4h, commodity, currency   paper only, own table (utbot_paper)
Signals are read on finished candles and traded at the next price. `m` = main."""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time

import numpy as np
import pandas as pd

RULES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "utbot_rules.json")))
ENGINE, SRC = "utbot", "utbot"
ATR_N, LIN, SIG = 10, 11, 11
U = {"^NSEI": "NIFTY", "^NSEBANK": "BANKNIFTY"}
SWING = {t: r for t, r in RULES.items() if r["group"] == "shares" and r["tf"] == "1d" and r["side"] == "long"}
INDEX = {t: r for t, r in RULES.items() if r["group"] in U}
PAPER = {t: r for t, r in RULES.items() if t not in SWING and t not in INDEX}
MEMBERS = {"commodity": ("GC=F", "SI=F", "CL=F", "NG=F"), "currency": ("INR=X",)}
COST = {"shares_long": 0.35, "shares_short": 0.05, "commodity": 0.08, "currency": 0.05}
TF_MIN = {"15m": 15, "1h": 60, "4h": 240, "1d": 375}
PERIOD = {"15m": ("1mo", "15m"), "1h": ("3mo", "1h"), "4h": ("1y", "1h"), "1d": ("2y", "1d")}
VARIANTS = tuple({"view": 8, "tag": t, "hedge": None} for t in INDEX)
TABLE = "utbot_paper"
DDL = (f"CREATE TABLE IF NOT EXISTS {TABLE} (id INTEGER PRIMARY KEY AUTOINCREMENT, tag TEXT NOT NULL, symbol TEXT NOT NULL, bar TEXT NOT NULL, "
       "day TEXT NOT NULL, status TEXT NOT NULL, opened_ts REAL NOT NULL, entry_px REAL NOT NULL, stop_px REAL NOT NULL, target_px REAL, risk REAL NOT NULL, "
       "best_px REAL, last_px REAL, close_ts REAL, exit_px REAL, close_reason TEXT, net_pct REAL, UNIQUE(tag, symbol, bar))")
LATE_MIN = 10                    # an intraday signal is traded within 10 minutes of its candle's close
LATE_SHARES = 45                 # paper shares: the swing pass takes that long to come round
DAY_IN = (556, 630)              # a daily (or yesterday's last) signal of an index is traded 09:16 to 10:30 IST
FRESH_S = 300
MAX_FETCH = 6                    # candle downloads a minute; a late signal still has its 10 minutes
OPEN_MIN, CLOSE_MIN = 555, 930
OUT = {"index": 15 * 60 + 15, "index_short": 14 * 60 + 50, "commodity": 23 * 60, "currency": 23 * 60}
STATE = {"bars": {}, "note": {}}
_LOCK = threading.RLock()


# ------------------------------------------------------------------------------------------------------------------- rules
def ut(h, l, c, key, n=ATR_N):
    """(ATR, cross +1/-1/0, state +1/-1/0) per candle."""
    k = len(c)
    atr, t, sig, state = np.full(k, np.nan), np.zeros(k), np.zeros(k, int), np.zeros(k, int)
    if k <= n:
        return atr, sig, state
    p = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - p), abs(l - p)))
    tr[0] = h[0] - l[0]
    atr[n - 1] = tr[:n].mean()
    for i in range(n, k):
        atr[i] = (atr[i - 1] * (n - 1) + tr[i]) / n
        q, d = t[i - 1], key * atr[i]
        if c[i] > q and c[i - 1] > q:
            t[i] = max(q, c[i] - d)
        elif c[i] < q and c[i - 1] < q:
            t[i] = min(q, c[i] + d)
        else:
            t[i] = c[i] - d if c[i] > q else c[i] + d
        state[i] = 1 if c[i] > t[i] else -1
        if i > n:
            sig[i] = 1 if c[i] > t[i] and c[i - 1] <= q else -1 if c[i] < t[i] and c[i - 1] >= q else 0
    return atr, sig, state


def linreg(x, n=LIN):
    k = np.arange(n) - (n - 1) / 2
    w = 1 / n + k * k[-1] / (k ** 2).sum()
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = np.convolve(x, w[::-1], "valid")
    return out


def marks(o, h, l, c, rule):
    """(enter, leave, ATR) per finished candle for one rule."""
    g = 1 if rule["side"] == "long" else -1
    atr, sig, state = ut(h, l, c, rule["key"])
    bo, bc = linreg(o), linreg(c)
    line = pd.Series(bc).rolling(SIG).mean().to_numpy()
    with np.errstate(invalid="ignore"):
        lin = (g * (bc - bo) > 0) & (g * (c - line) > 0)
        wrong = g * (c - line) < 0
    both = (state == g) & lin
    enter = {"ut": sig == g, "ut_and_lin": (sig == g) & lin, "agree": both & ~np.r_[False, both[:-1]]}[rule["entry"]]
    return enter & (atr > 0), state == -g if rule["exit"] == "utflip" else wrong, atr


def levels(rule, px, atr):
    """(risk, stop, target or None) of an entry at px."""
    g = 1 if rule["side"] == "long" else -1
    r = min(rule["stop_atr"] * atr, (0.05 if rule["same_day"] else 0.25) * px)
    tg = float(rule["rule"][:-1]) if rule["rule"][-1:] == "r" and rule["rule"][:1].isdigit() else None
    return r, px - g * r, px + g * tg * r if tg else None


def trail(rule, entry, risk, stop, best):
    """The stop after `best` (best finished close so far). It never loosens."""
    g = 1 if rule["side"] == "long" else -1
    new = entry if rule["rule"] == "be1r" and g * (best - entry) >= risk else best - g * risk if rule["rule"] == "trail" else stop
    return max(stop, new) if g > 0 else min(stop, new)


# ----------------------------------------------------------------------------------------------------------------- candles
def finished(df, tf, now, nse=True):
    """OHLC arrays of the finished candles in IST; 4h = the two halves of the NSE day (09:15, 13:15), else four 1-hour candles by the clock."""
    t = pd.to_datetime(df["Date"])
    t = (t if t.dt.tz is not None else t.dt.tz_localize("UTC")).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if tf != "1d" \
        else (t.dt.tz_localize(None) if t.dt.tz is not None else t).dt.normalize()
    d = pd.DataFrame({k: df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")}, index=pd.DatetimeIndex(t)).dropna()
    d = d[~d.index.duplicated(keep="last") & (d > 0).all(axis=1)].sort_index()
    if tf == "1d":
        return d[d.index < pd.Timestamp(now.date())] if not nse or now.hour * 60 + now.minute < CLOSE_MIN else d[d.index <= pd.Timestamp(now.date())]
    x = d.index.hour * 60 + d.index.minute
    if nse:
        d = d[(x >= OPEN_MIN) & (x < CLOSE_MIN)]
        x = d.index.hour * 60 + d.index.minute
    if tf == "4h":
        q = (x - OPEN_MIN) // 240
        d = d.assign(ts=d.index).groupby([d.index.normalize(), q]).agg(Open=("Open", "first"), High=("High", "max"), Low=("Low", "min"), Close=("Close", "last"),
                                                                       ts=("ts", "first")).set_index("ts")
    now = pd.Timestamp(now).tz_localize(None)
    return d[[bar_end(b, tf, nse) <= now for b in d.index]]


def bar_end(b, tf, nse):
    e = b + pd.Timedelta(minutes=TF_MIN[tf])
    if tf == "4h" and not nse:                       # the 4-hour block the first hour belongs to
        x = (b.hour * 60 + b.minute - OPEN_MIN) // 240
        e = b.normalize() + pd.Timedelta(minutes=OPEN_MIN + 240 * (x + 1))
    return min(e, b.normalize() + pd.Timedelta(minutes=CLOSE_MIN)) if nse else e


def read(rule, d):
    """{bar, enter, leave, atr, close} of the last finished candle, or None when there are too few."""
    if d is None or len(d) < 40:
        return None
    o, h, l, c = (d[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    en, lv, atr = marks(o, h, l, c, rule)
    return {"bar": f"{d.index[-1]:%Y-%m-%d %H:%M}", "enter": bool(en[-1]), "leave": bool(lv[-1]), "atr": float(atr[-1]), "close": float(c[-1])}


def in_window(rule, bar, now, nse=True):
    """May a signal of candle `bar` still be traded now?"""
    now, mins = pd.Timestamp(now).tz_localize(None), now.hour * 60 + now.minute
    end = bar_end(pd.Timestamp(bar), rule["tf"], nse) if rule["tf"] != "1d" else pd.Timestamp(bar)
    last = (OUT["index"] if rule["group"] in U or rule["group"] == "shares" else OUT[rule["group"]]) - 30
    if rule["same_day"] and rule["side"] == "short" and rule["group"] in U:
        last = OUT["index_short"] - 15
    if end.date() == now.date() and rule["tf"] != "1d" and end < now.normalize() + pd.Timedelta(minutes=CLOSE_MIN if nse else 1440):
        return pd.Timedelta(0) <= now - end <= pd.Timedelta(minutes=LATE_SHARES if rule["group"] == "shares" else LATE_MIN) and mins <= last
    if rule["same_day"]:
        return False
    if nse:                                            # yesterday's last candle, or a daily one: the next session's first hour
        return DAY_IN[0] <= mins < DAY_IN[1]
    return pd.Timedelta(0) <= now - end <= pd.Timedelta(hours=30) if rule["tf"] == "1d" else pd.Timedelta(0) <= now - end <= pd.Timedelta(minutes=LATE_MIN)


# ------------------------------------------------------------------------------------------------------------- shares, swing
def swing_due(d):
    """{tag: {atr, bar}} for one stock's finished daily candles."""
    out = {}
    for t, r in SWING.items():
        x = read(r, d)
        if x and x["enter"]:
            out[t] = x
    return out


def swing_exit(tag, d, entry_day, stop):
    """Why the daily share buy ends now, or None: the stop on a finished close is the swing engine's own; here the opposite UT state."""
    if d is None or not len(d):
        return None
    if float(d["Low"].iloc[-1]) <= stop and f"{d.index[-1]:%Y-%m-%d}" >= entry_day:
        return "stop"
    x = read(SWING[tag], d)
    return "ut_bot_sell" if x and x["leave"] and x["bar"][:10] >= entry_day else None


# ------------------------------------------------------------------------------------------------------- candles, live reads
def _bars(m, sym, tf, now, nse):
    """Finished candles of one symbol; fetched again only once a new candle can have closed. A failed fetch is tried again after a minute."""
    mins = now.hour * 60 + now.minute
    slot = f"{now:%Y-%m-%d}" if tf == "1d" else f"{now:%Y-%m-%d} {(mins - (0 if not nse else OPEN_MIN)) // (15 if tf == '15m' else 60)}"
    if nse and tf != "1d" and not nse_mins(mins):
        slot = f"{now:%Y-%m-%d} pre"
    with _LOCK:
        k = STATE["bars"].get((sym, tf))
    if k and k["slot"] == slot and (k["ok"] or time.time() - k["ts"] < 60):
        return k["d"]
    minute = f"{now:%d %H:%M}"
    with _LOCK:
        if STATE.get("minute") != minute:
            STATE.update(minute=minute, fetched=0)
        if STATE["fetched"] >= MAX_FETCH:                                 # the scheduler round stays short: the rest follow next minute
            return k["d"] if k else None
        STATE["fetched"] += 1
    d, note = None, None
    try:
        d = finished(m.fetch_ohlc(sym, *PERIOD[tf]), tf, now, nse)
    except Exception as e:  # noqa: BLE001 - no candles, no signal
        note = f"{type(e).__name__}: {str(e)[:100]}"
    # the newest candle that must be there: without it the fetch came too early and is repeated
    fresh = bool(d is not None and len(d) and (tf == "1d" or not nse_mins(mins) and nse or pd.Timestamp(now).tz_localize(None) - bar_end(d.index[-1], tf, nse)
                                               <= pd.Timedelta(minutes=TF_MIN[tf] + 1) or mins < OPEN_MIN + TF_MIN[tf] and nse))
    with _LOCK:
        STATE["bars"][(sym, tf)] = {"slot": slot, "ok": fresh, "ts": time.time(), "d": d}
        STATE["note"][f"{sym} {tf}"] = note or (None if fresh else "newest candle not there yet")
    return d


def nse_mins(mins):
    return OPEN_MIN < mins <= CLOSE_MIN


# ------------------------------------------------------------------------------------------------------------ index, View 8
def _rr(tag, stop_pct):
    """The rule in the shape market_day.real_open reads."""
    r = INDEX[tag]
    short_day = r["same_day"] and r["side"] == "short"
    return {"u": U[r["group"]], "side": 1 if r["side"] == "long" else -1, "event": ENGINE, "say": say(tag), "stop": stop_pct, "hold": 0 if r["same_day"] else 99,
            "put": short_day}


def say(tag):
    r = RULES[tag]
    e = {"ut": "UT Bot", "ut_and_lin": "UT Bot with LinReg candles", "agree": "UT Bot and LinReg candles together"}[r["entry"]]
    return f"{e} say{'s' if r['entry'] != 'agree' else ''} {'Buy' if r['side'] == 'long' else 'Sell'} on {r['tf']} candles (key {r['key']})"


def sl_text(tag):
    r = RULES[tag]
    x = {"open": "fixed", "be1r": "moved to the entry price after a gain of the stop distance", "trail": "trails the best price at the same distance"}
    return (f"{r['stop_atr']:g}xATR10 of the {r['tf']} candles, {x.get(r['rule'], 'fixed; target ' + r['rule'][:-1] + ' x the stop distance')}; "
            f"out on {'the opposite UT Bot signal' if r['exit'] == 'utflip' else 'a close beyond the LinReg line'}" + (", same day" if r["same_day"] else ""))


def enter(m, conn, now=None, now_ts=None) -> int:
    """View 8's step: the paper future of every index rule with a new signal, then its real twin."""
    now, now_ts, n = now or m.ist_now(), now_ts or time.time(), 0
    if not DAY_IN[0] <= now.hour * 60 + now.minute < OUT["index"]:
        return 0
    for tag, r in INDEX.items():
        try:
            m._remark(tag, "view8_9", m._srm.SCANNED)
            x = read(r, _bars(m, r["group"], r["tf"], now, True))
            if x and x["enter"] and in_window(r, x["bar"], now):
                n += _open(m, conn, tag, r, x, now, now_ts)
        except Exception as e:  # noqa: BLE001 - one rule never stops the others
            m._FNO_FUT_HEALTH["last_error"] = f"utbot {tag}: {str(e)[:150]}"
            m._remark_error(tag, "view8_9", "entry", e, U[r["group"]])
    return n


def _open(m, conn, tag, r, x, now, now_ts) -> int:
    import market_day
    u, today = U[r["group"]], f"{now:%Y-%m-%d}"
    if conn.execute(f"SELECT 1 FROM {m._FNO_FUT_TABLE} WHERE tag = ? AND (status = 'open' OR state LIKE ?) LIMIT 1", (tag, f'%"bar": "{x["bar"]}"%')).fetchone():
        return 0                                                          # one position a rule, one trade a candle (a restart included)

    def note(why, detail=""):
        m._FNO_FUT_SKIPS.append({"ts": now_ts, "engine": ENGINE, "symbol": u, "src_entry_ts": None, "reason": why, "detail": f"{tag} {detail}".strip()})
        del m._FNO_FUT_SKIPS[:-300]
    fut = (m._fno_fut_legs().get(u) or {}).get("future")
    px, lot = m._fno_fut_price(fut["token"], now_ts) if fut else None, float((fut or {}).get("lot_size") or 0)
    if not px or lot <= 0:
        note("skipped_index_future_not_in_feed")
        return 0
    exp = str(fut.get("expiry"))[:10]
    if (dt.date.fromisoformat(exp) - now.date()).days < m._ffh.MIN_DTE_TO_OPEN and not r["same_day"]:
        note("skipped_near_expiry", exp)
        return 0
    risk, stop, target = levels(r, px, x["atr"])
    row = {"view": 8, "tag": tag, "day": today, "status": "open", "src_engine": ENGINE, "src_strategy": tag, "symbol": u, "direction": r["side"],
           "src_entry_ts": int(now_ts), "src_entry_price": px, "opened_ts": now_ts, "lot_size": lot, "fut_symbol": fut.get("kotak_trading_symbol"),
           "fut_token": str(fut["token"]), "fut_expiry": exp, "fut_entry": px, "fut_last": px, "last_ts": now_ts,
           "state": json.dumps({"stop": round(stop, 2), "risk": round(risk, 2), "target": round(target, 2) if target else None, "best": px, "bar": x["bar"]}),
           "open_reason": f"{say(tag)}; stop {stop:.2f}" + (f", target {target:.2f}" if target else "") + ", out on the opposite signal" + (", same day" if r["same_day"] else "")}
    conn.execute(f"INSERT OR IGNORE INTO {m._FNO_FUT_TABLE} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    conn.commit()                                                         # no write lock is held through the Kotak calls
    try:
        market_day.real_open(m, conn, tag, _rr(tag, 100 * risk / px), now, src=SRC)
    except Exception as e:  # noqa: BLE001 - the paper trade stands
        m._remark_error(tag, "view8_9", "real entry", e, u)
    conn.commit()
    return 1


def exit_reason(m, conn, row, fpx, now):
    """Why the paper future ends now, or None. A stop that moved is saved; it never loosens."""
    r, today, mins = INDEX.get(row["tag"]), f"{now:%Y-%m-%d}", now.hour * 60 + now.minute
    if r is None:
        return "retired_variant_close"
    try:
        st = json.loads(row["state"] or "{}")
        stop = float(st["stop"])
    except Exception:  # noqa: BLE001
        return "state_lost_close"                                         # never carried without a stop, even on paper
    g = 1 if r["side"] == "long" else -1
    if fpx and (float(fpx) - stop) * g <= 0:
        return "stop"
    if fpx and st.get("target") and (float(fpx) - st["target"]) * g >= 0:
        return "target"
    if row["fut_expiry"] <= today and mins >= OUT["index"]:
        return "expiry_day_close"
    if r["same_day"]:
        if row["day"] < today:
            return "stale_prev_day_close"
        if mins >= OUT["index" if g > 0 else "index_short"]:
            return "same_day_out"
    x = read(r, _bars(m, r["group"], r["tf"], now, True))
    if x and x["bar"] > st["bar"] and x["bar"] != st.get("seen"):         # each finished candle once
        if x["leave"]:
            return "opposite_signal"
        if fpx:
            st["best"] = (max if g > 0 else min)(st["best"], float(fpx))
        st["stop"], st["seen"] = round(trail(r, float(row["fut_entry"]), st["risk"], stop, st["best"]), 2), x["bar"]
        conn.execute(f"UPDATE {m._FNO_FUT_TABLE} SET state = ? WHERE id = ?", (json.dumps(st), row["id"]))
    return None


def closed(m, conn, row, reason) -> None:
    import market_day
    market_day.closed(m, conn, row, reason, src=SRC, label="B-2308")


def must_close(m, r):
    """fo_directional's governance: a real leg that has outlived its rule."""
    x, now = INDEX.get(r["strategy_tag"]), m.ist_now()
    mins, today = now.hour * 60 + now.minute, f"{now:%Y-%m-%d}"
    if x is None:
        return "its rule no longer exists"
    if x["same_day"] and (r["day"] < today or mins >= OUT["index" if x["side"] == "long" else "index_short"]):
        return "same-day rule: out before the close"
    if r["expiry"] and str(r["expiry"])[:10] <= today and mins >= OUT["index"]:
        return "expiry day"
    return None


# -------------------------------------------------------------------------------------------------------------- paper table
def _tick(m, sym, now_ts, now=None):
    """The live price; the rupee-dollar rate is not in Kotak's feed, so there the close of its newest finished 15-minute candle (at most 30 minutes old)."""
    import kotak_live_feed
    t = kotak_live_feed.get_live_ticks().get(sym)
    try:
        if t and float(t["ltp"]) > 0 and now_ts - float(t.get("updated_at_utc") or 0) <= FRESH_S:
            return float(t["ltp"])
    except (TypeError, ValueError, KeyError):
        pass
    if sym in MEMBERS["currency"] and now is not None:
        d = _bars(m, sym, "15m", now, False)
        if d is not None and len(d) and pd.Timestamp(now).tz_localize(None) - bar_end(d.index[-1], "15m", False) <= pd.Timedelta(minutes=30):
            return float(d["Close"].iloc[-1])
    return None


def step(m, conn, now=None, now_ts=None) -> int:
    """Commodity and currency rules, paper only. Places no order."""
    now, now_ts, n = now or m.ist_now(), now_ts or time.time(), 0
    for tag, r in PAPER.items():
        for sym in MEMBERS.get(r["group"], ()):
            try:
                d = _bars(m, sym, r["tf"], now, False)
                n += paper_one(m, conn, tag, sym, d, now, now_ts, nse=False)
            except Exception as e:  # noqa: BLE001
                m._remark_error(tag, r["group"], "paper step", e, sym)
    conn.commit()
    return n


def step_shares(m, conn, sym, df, now=None, now_ts=None) -> int:
    """The 1h / 4h share rules of one stock on the 1-hour candles the swing pass has just loaded (dates in IST). Paper only, places no order."""
    if df is None or not str(sym).endswith(".NS") or sym not in _universe(m):
        return 0
    now, now_ts, n = now or m.ist_now(), now_ts or time.time(), 0
    held = {p["tag"] for p in conn.execute(f"SELECT tag FROM {TABLE} WHERE symbol = ? AND status = 'open'", (sym,)).fetchall()}
    df = df.assign(Date=pd.to_datetime(df["Date"]).dt.tz_localize("Asia/Kolkata"))
    for tf in ("1h", "4h"):
        d = finished(df, tf, now, True)
        bar = str(d.index[-1]) if len(d) else None
        new = STATE["bars"].get((sym, tf)) != bar
        for tag, r in PAPER.items():
            if r["group"] == "shares" and r["tf"] == tf and (new or tag in held):
                n += paper_one(m, conn, tag, sym, d, now, now_ts, nse=True)
        STATE["bars"][(sym, tf)] = bar
    conn.commit()
    return n


def _universe(m):
    if STATE.get("uni") is None:
        STATE["uni"] = frozenset(m._breadth_symbols())
    return STATE["uni"]


def paper_one(m, conn, tag, sym, d, now, now_ts, nse) -> int:
    r = PAPER[tag]
    g = 1 if r["side"] == "long" else -1
    x = read(r, d)
    if x is None:
        return 0
    px = _tick(m, sym, now_ts, now)
    p = conn.execute(f"SELECT * FROM {TABLE} WHERE tag = ? AND symbol = ? AND status = 'open'", (tag, sym)).fetchone()
    if p is None:
        if not px or not x["enter"] or not in_window(r, x["bar"], now, nse):
            return 0
        risk, stop, target = levels(r, px, x["atr"] * px / x["close"])    # the candles may be a proxy in another currency
        return conn.execute(f"INSERT OR IGNORE INTO {TABLE} (tag, symbol, bar, day, status, opened_ts, entry_px, stop_px, target_px, risk, best_px, last_px) "
                            "VALUES (?,?,?,?,'open',?,?,?,?,?,?,?)", (tag, sym, x["bar"], f"{now:%Y-%m-%d}", now_ts, px, stop, target, risk, px, px)).rowcount
    if not px:
        return 0
    why = "stop" if (px - p["stop_px"]) * g <= 0 else "target" if p["target_px"] and (px - p["target_px"]) * g >= 0 else None
    if not why and r["same_day"]:
        why = "stale_prev_day_close" if p["day"] < f"{now:%Y-%m-%d}" else "same_day_out" if now.hour * 60 + now.minute >= OUT[r["group"]] else None
    if not why and x["bar"] > p["bar"] and x["leave"]:
        why = "opposite_signal"
    if why:
        cost = COST[f"shares_{r['side']}" if r["group"] == "shares" else r["group"]]
        conn.execute(f"UPDATE {TABLE} SET status = 'closed', close_ts = ?, exit_px = ?, last_px = ?, close_reason = ?, net_pct = ? WHERE id = ?",
                     (now_ts, px, px, why, round(100 * g * (px / p["entry_px"] - 1) - cost, 4), p["id"]))
        return 1
    best = (max if g > 0 else min)(p["best_px"] or px, px)
    if r["group"] == "shares" and (best == p["best_px"] or r["rule"] not in ("trail", "be1r")):
        return 0                                                          # nothing the backup would have to send again
    conn.execute(f"UPDATE {TABLE} SET last_px = ?, best_px = ?, stop_px = ? WHERE id = ?", (px, best, trail(r, p["entry_px"], p["risk"], p["stop_px"], best), p["id"]))
    return 0


def report(conn) -> dict:
    out = {}
    for tag in PAPER:
        rows = [dict(q) for q in conn.execute(f"SELECT * FROM {TABLE} WHERE tag = ? ORDER BY id DESC", (tag,)).fetchall()]
        net = [q["net_pct"] for q in rows if q["status"] == "closed" and not str(q["close_reason"]).startswith("stale")]
        lost = -sum(v for v in net if v < 0)
        out[tag] = {"paper_only": True, "trades": len(net), "open": sum(q["status"] == "open" for q in rows), "wins": sum(v > 0 for v in net),
                    "net_pct_sum": round(sum(net), 3), "pfnet": round(sum(v for v in net if v > 0) / lost, 3) if lost else None, "rows": rows[:20]}
    return {"rules": out, "notes": {k: v for k, v in STATE["note"].items() if v}}
