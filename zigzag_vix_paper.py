"""B-2168 (2026-12-23): one PAPER ONLY rule on the daily candles of the swing list.

Buy at the first session after a stock closed 10% above its low since the last 10% fall (unwired_rules.zigzag) while India VIX
closed at 20 or more. Stop 1 ATR below the entry, fixed. Out at the stop, on a 10% fall from the high since the last turn, or at
the close of day 30. The replay (scripts/store_replay.py) gave PFnet 1.59 on 1,643 trades at 0.8% cost since 2016.

It keeps its own table (zigzag_paper_trades), so it never takes a stock's slot from a wired swing rule, and no real-order
function is reached from here. The tag is not in main's tag map, which closes every real gate ("unmapped_tag"). `m` = main.
"""
from __future__ import annotations

import datetime as dt
import json
import time

import numpy as np

import book789
import unwired_rules as U

TAG = "chan_alexander__zigzag_mr__long__1d__atr1d0_exitfixed_hold30_vix20_x0d1__v1"
TABLE = "zigzag_paper_trades"
PARAMS = {"x": 0.1, "vix": 20}
CELL = (book789, "chan_alexander", "zigzag_mr", "long", "1d", 0.1, 1.0, "fixed", 30)
COST_PCT = 0.8
PAPER_INR = 10_000   # paper size of a trade; results are read in percent
SIZABLE_STOP_PCT = 4.6   # widest stop the account can size at 1% risk (B-2165)
MIN_BARS = 160
DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tag TEXT NOT NULL, symbol TEXT NOT NULL, signal_day TEXT NOT NULL, entry_day TEXT NOT NULL,
    opened_ts REAL NOT NULL, qty INTEGER NOT NULL, entry_px REAL NOT NULL, stop_px REAL NOT NULL, atr REAL NOT NULL, ref_close REAL NOT NULL,
    vix REAL NOT NULL, sizable INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open', close_ts REAL, exit_px REAL, close_reason TEXT, net_pct REAL,
    UNIQUE (tag, symbol, signal_day))"""
_VIX: dict = {}      # signal day -> India VIX close
_SAID: set = set()   # skip lines already printed today


def _say(day, line):
    if (day, line) not in _SAID:
        _SAID.difference_update({x for x in _SAID if x[0] != day})
        _SAID.add((day, line))
        print(f"[ZIGZAG PAPER] {line}")


def vix_close(m, day: str):
    """India VIX close of that very day, or None. Fetched only when a stock has turned; asked again until the day is there."""
    if day not in _VIX:
        try:
            d = m.fetch_ohlc("^INDIAVIX", "3mo", "1d")
            v = dict(zip(m._oneil_daily_dates(d), d["Close"].astype(float))).get(day)
        except Exception as e:  # noqa: BLE001 - no VIX, no entry
            print(f"[ZIGZAG PAPER] India VIX fetch failed: {e}")
            v = None
        if v is None or not np.isfinite(v):
            return None
        _VIX.clear()
        _VIX[day] = v
    return _VIX[day]


def _exits(m, conn, rows, dfs) -> int:
    n = 0
    for r in rows:
        df = dfs.get(r["symbol"])
        if df is None or len(df) < 2:
            continue
        frame, days = m._book_daily_frame(df), m._oneil_daily_dates(df)
        if r["signal_day"] not in days:
            _say(days[-1], f"{r['symbol']}: signal day {r['signal_day']} is not in the candles, exit not checked")
            continue
        f = float(df["Close"].iloc[days.index(r["signal_day"])]) / r["ref_close"]  # a split or bonus since entry moves every past price
        res = m._book_replay_exit(frame, CELL, days, r["entry_day"], r["entry_px"] * f, r["stop_px"] * f, r["atr"] * f,
                                  m._SWING_LIVE_PX.get(r["symbol"]), pre=U.precompute(frame, "1d", "chan_alexander", {"x": PARAMS["x"]}))
        if res is None:
            continue
        reason, px = res[0].replace("book_", "zigzag_"), res[1] / f
        net = round((px / r["entry_px"] - 1) * 100 - COST_PCT, 4)
        conn.execute(f"UPDATE {TABLE} SET status = 'closed', close_ts = ?, exit_px = ?, close_reason = ?, net_pct = ? WHERE id = ?",
                     (time.time(), px, reason, net, r["id"]))
        n += 1
        print(f"[ZIGZAG PAPER] exit {r['symbol']} {reason} @ {px:.2f} net {net}%")
    return n


def _entries(m, conn, held, dfs, today) -> int:
    turned = []
    for sym, df in dfs.items():
        if sym in held or len(df) < MIN_BARS:
            continue
        day = m._oneil_daily_dates(df)[-1]
        if m._add_nse_trading_days(day, 1) == today and U.zigzag(df["Close"].to_numpy(float), PARAMS["x"])[-1] == 1:
            turned.append((sym, day))
    n = 0
    for sym, day in turned:
        if conn.execute(f"SELECT 1 FROM {TABLE} WHERE tag = ? AND symbol = ? AND signal_day = ?", (TAG, sym, day)).fetchone():
            continue
        px, vix = m._SWING_LIVE_PX.get(sym), vix_close(m, day)
        if vix is None or vix < PARAMS["vix"]:
            _say(today, f"{sym}: skipped_{'no_vix_close' if vix is None else 'vix_below_20'} (signal {day})")
            continue
        if not px or px <= 0:
            continue  # market not open yet: the next pass of the day takes it
        frame = m._book_daily_frame(dfs[sym])
        atr = float(U.atr14(*(frame[x].to_numpy(float) for x in ("High", "Low", "Close")))[-1])
        stop = book789.stop_price(px, atr, CELL[6], "long")
        if stop is None or not 0 < stop < px:
            _say(today, f"{sym}: skipped_no_valid_stop (signal {day})")
            continue
        conn.execute(f"INSERT INTO {TABLE} (tag, symbol, signal_day, entry_day, opened_ts, qty, entry_px, stop_px, atr, ref_close, vix, sizable) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (TAG, sym, day, today, time.time(), max(1, int(PAPER_INR // px)), px, stop, atr, float(dfs[sym]["Close"].iloc[-1]), vix,
                      int((px - stop) / px * 100 <= SIZABLE_STOP_PCT)))
        n += 1
        print(f"[ZIGZAG PAPER] entry {sym} @ {px:.2f} stop {stop:.2f} (VIX {vix:.1f})")
    return n


def step(m, conn, dfs, today) -> dict:
    """One pass, on the candles the swing pass already holds: exits first, then entries. dfs = finished daily candles."""
    if m.UPSTASH_REDIS_REST_URL and m.UPSTASH_REDIS_REST_TOKEN and TABLE not in m._generic_mirror_hydrated | m._git_tier_hydrated:
        return {"skip": "table not yet restored"}  # a new row would stop the restore of the old ones
    rows = [dict(r) for r in conn.execute(f"SELECT * FROM {TABLE} WHERE status = 'open'").fetchall()]
    closed = _exits(m, conn, rows, dfs)
    opened = _entries(m, conn, {r["symbol"] for r in rows}, dfs, today)
    if closed or opened:
        conn.commit()
    return {"closed": closed, "opened": opened}


def report(conn) -> dict:
    rows = [dict(r) for r in conn.execute(f"SELECT * FROM {TABLE} ORDER BY id DESC").fetchall()]
    ist = lambda t: dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%d-%b-%Y %H:%M IST") if t else None  # noqa: E731
    for r in rows:
        r["opened_ist"], r["closed_ist"] = ist(r.pop("opened_ts")), ist(r.pop("close_ts"))
    out = {"tag": TAG, "paper_only": True, "cost_pct": COST_PCT}
    for name, some in (("all", rows), ("sizable", [r for r in rows if r["sizable"]])):
        net = [r["net_pct"] for r in some if r["status"] == "closed"]
        win, loss = sum(x for x in net if x > 0), -sum(x for x in net if x <= 0)
        out[name] = {"closed": len(net), "wins": sum(x > 0 for x in net), "net_pct_sum": round(sum(net), 2),
                     "pfnet": round(win / loss, 3) if loss else None}
    return json.loads(json.dumps(dict(out, open=[r for r in rows if r["status"] == "open"], closed=[r for r in rows if r["status"] == "closed"][:200])))
