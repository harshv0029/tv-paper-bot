"""B-1896 A2: PAPER ONLY engine for the books 7-12 cells that have no live engine: 5m / 15m buys, 1m / 5m / 15m shorts (same day)
and 1h / 4h / 1d shorts (several days; no real path exists for them, B-1901).

Once per trading day, after the close (15:32 IST), it reads the day's finished candles of the bot's own stocks. A signal is taken on
a closed bar, the entry is the open of the next bar, and every entry has a stop k x ATR14 away from that very bar on: a cell without
a stop is not taken (cells()). Exits are book789.exit_reason, rule for rule, in matrix form (outcomes()). Same-day trades are out at
the bot's own square-off, 14:50 IST for shorts and 15:10 IST for buys, with no entry in the last minutes before it. One position at a
time per stock and cell. Each signal is computed once per stock list (book_panel) and fanned out to its stop / exit cells.

Why after the close: the 5m sweep has no time left, and closed candles give the same answer then. No order function is reached from
here and the tags are not in main's tag map, so every real gate answers "unmapped_tag". Tables are git-tier (no Upstash traffic):
book_paper_stats (running totals per cell), book_paper_events (last days: one row per open or closed
multi-day short, one row per day and signal kind for the same-day sizes), book_paper_runs (last day done per candle
size). `m` = main."""
from __future__ import annotations

import datetime as dt
import threading
import time

import numpy as np
import pandas as pd

import book789
import book_panel as BP

GROUPS = (("5m", "long"), ("5m", "short"), ("15m", "long"), ("15m", "short"), ("1m", "short"), ("1h", "short"), ("4h", "short"), ("1d", "short"))
MINUTES = {"1m": 1, "5m": 5, "15m": 15}
FLAT_MIN = {"long": 15 * 60 + 10, "short": 14 * 60 + 50}          # CHAN_LONG_FLATTEN_START_MIN / INTRADAY_SHORT_SQUAREOFF_MIN
CUTOFF_MIN = {"long": 15 * 60, "short": 14 * 60 + 45}             # no entry from here on
BARS = {"1m": 700, "5m": 900, "15m": 560, "1h": 700, "4h": 300, "1d": 520}
MIN_BARS = 160
START_MIN = 15 * 60 + 32
KEEP_DAYS = 10
CHUNK = 50
RETRY_S, TRIES = 900, 4
STATS, EVENTS, RUNS = "book_paper_stats", "book_paper_events", "book_paper_runs"
TABLES = (STATS, EVENTS, RUNS)
DDL = (
    f"""CREATE TABLE IF NOT EXISTS {STATS} (tag TEXT PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0, wins INTEGER NOT NULL DEFAULT 0,
        gain REAL NOT NULL DEFAULT 0, loss REAL NOT NULL DEFAULT 0, gain08 REAL NOT NULL DEFAULT 0, loss08 REAL NOT NULL DEFAULT 0,
        bars INTEGER NOT NULL DEFAULT 0, last_day TEXT NOT NULL)""",
    f"""CREATE TABLE IF NOT EXISTS {EVENTS} (day TEXT NOT NULL, tf TEXT NOT NULL, signal TEXT NOT NULL, side TEXT NOT NULL, symbol TEXT NOT NULL,
        entry_bar TEXT NOT NULL, entry_px REAL, atr REAL, cells INTEGER NOT NULL, still_open INTEGER NOT NULL, wins INTEGER NOT NULL,
        avg_net_pct REAL, PRIMARY KEY (tf, signal, side, symbol, entry_bar))""",
    f"""CREATE TABLE IF NOT EXISTS {RUNS} (tf TEXT PRIMARY KEY, since TEXT NOT NULL, last_day TEXT NOT NULL, stocks INTEGER, missing INTEGER,
        signals INTEGER, trades INTEGER, seconds REAL, ran_ts REAL)""")
HEALTH: dict = {"running": False, "last_error": None, "last_try": 0.0, "tries": [None, 0], "last": None}
_CELLS: dict = {}


def has_stop(cell) -> bool:
    """Every entry of the cell gets a stop: stop_price(100, 1, k) is a real price on the losing side."""
    if not cell or not cell[6] or not cell[6] > 0:
        return False
    s = cell[0].stop_price(100.0, 1.0, cell[6], cell[3])
    return s is not None and (0 < s < 100 if cell[3] == "long" else s > 100)


def cells(m) -> dict:
    """{(tf, side): {signal key (family, variant, value): [(tag, k, exit, hold)]}} of every registered cell above 1.00 (is_wired)
    with a stop, best return per day first. Built once from the registry."""
    if not _CELLS:
        for tf, side in GROUPS:
            g = _CELLS[(tf, side)] = {}
            for tag, c in m._book_cells_for((tf,), side).items():
                if has_stop(c):
                    g.setdefault((c[1], c[2], c[5]), []).append((tag, c[6], c[7], c[8]))
    return _CELLS


def tags(m) -> set:
    return {x[0] for g in cells(m).values() for v in g.values() for x in v}


# ---------------------------------------------------------------------------------------------- calculation (no main, no database)
def flat_mask(p: BP.Panel, side: str) -> np.ndarray:
    """True on the bar at whose close a same-day trade is out: the first bar that ends at the square-off minute or later, every bar
    after it, and a stock's last bar of a day. All False on 1h / 4h / 1d."""
    if p.tf not in MINUTES:
        return np.zeros(p.c.shape, bool)
    minute = (p.ts // 60_000_000_000) % 1440
    day = p.ts // 86_400_000_000_000
    nxt = np.vstack([day[1:], np.full((1, day.shape[1]), -1)])
    return (minute + MINUTES[p.tf] >= FLAT_MIN[side]) | (nxt != day)


def outcomes(p: BP.Panel, x_flag, flat, i, j, side: str, ks, exits, hold: int):
    """Every (stop, exit) pair of every signal (bar i, column j): exit price and exit bar, arrays (signals, pairs). Same order of
    checks as book789.exit_reason: stop (worse of stop and open), target, state exit, day end, max hold, then breakeven and trail
    for the NEXT bar. A trade still open at the last bar has bar -1."""
    lng, E, P = side == "long", len(i), len(ks)
    ks = np.asarray(ks, float)
    atr = BP.atr14(p)[i, j][:, None]
    ep = p.o[i + 1, j][:, None]
    stop = ep - ks * atr if lng else ep + ks * atr
    risk, katr, best = np.abs(ep - stop), ks * atr, np.repeat(ep, P, 1)
    spec = [book789.EXIT_SPEC[x] for x in exits]
    tm = np.array([np.nan if s[0] is None else s[0] for s in spec])
    be = np.array([np.nan if s[1] is None else s[1] for s in spec])
    trails, arm = np.array([bool(s[2]) for s in spec]), np.array([s[3] for s in spec], float)
    pct = np.array([s[2] if isinstance(s[2], float) else np.nan for s in spec])
    tgt = ep + tm * risk if lng else ep - tm * risk
    px, xb = np.full((E, P), np.nan), np.full((E, P), -1)
    live = (stop > 0) & (ep > 0)                                              # stop_price() is None otherwise: no trade
    px[~live], xb[~live] = np.nan, -2
    for q in range(hold):
        b = i + 1 + q
        inside = b < p.T
        if not (live & inside[:, None]).any():
            break
        b = np.minimum(b, p.T - 1)
        o, h, lo, c = (a[b, j][:, None] for a in (p.o, p.h, p.l, p.c))
        on = live & inside[:, None]
        with np.errstate(invalid="ignore"):
            hit = on & ((lo <= stop) if lng else (h >= stop))
            px = np.where(hit, np.minimum(o, stop) if lng else np.maximum(o, stop), px)
            t = on & ~hit & ((h >= tgt) if lng else (lo <= tgt))
            px = np.where(t, np.maximum(o, tgt) if lng else np.minimum(o, tgt), px)
            out = on & ~hit & ~t & (x_flag[b, j] | flat[b, j] | (q == hold - 1))[:, None]
            px = np.where(out, c, px)
            gone = hit | t | out
            xb = np.where(gone, b[:, None], xb)
            live &= ~gone
            armed = (h - ep if lng else ep - lo) >= be * risk
            stop = np.where(live & armed, np.maximum(stop, ep) if lng else np.minimum(stop, ep), stop)
            best = np.where(live & trails, np.maximum(best, c) if lng else np.minimum(best, c), best)
            ok = live & trails & ((arm <= 0) | ((best - ep if lng else ep - best) >= arm * risk))
            dist = np.where(np.isfinite(pct), best * np.nan_to_num(pct), katr)
            stop = np.where(ok, np.maximum(stop, best - dist) if lng else np.minimum(stop, best + dist), stop)
    return px, xb


def key_trades(p: BP.Panel, sg: dict, side: str, rows, first=None, last_entry=None):
    """Trades of one signal for its cells `rows` = [(tag, k, exit, hold)]. first / last_entry = bounds on the entry bar's time
    (ns). Returns (i, j, px, xb, taken): taken = the cell was free (one position at a time per stock and cell)."""
    s = sg["sig"] == (1 if side == "long" else -1)
    flat = flat_mask(p, side)
    s = s & ~flat
    s[-1:] = False
    nts = np.vstack([p.ts[1:], p.ts[-1:]])
    if p.tf in MINUTES:
        s &= (nts // 60_000_000_000) % 1440 < CUTOFF_MIN[side]
    if first is not None:
        s &= nts >= first
    if last_entry is not None:
        s &= nts <= last_entry
    j, i = np.nonzero(s.T)
    if not len(i):
        return None
    good = p.o[i + 1, j] > 0
    i, j = i[good], j[good]
    px, xb = outcomes(p, sg["xl"] if side == "long" else sg["xs"], flat, i, j, side, [r[1] for r in rows], [r[2] for r in rows], rows[0][3])
    taken = np.zeros(px.shape, bool)
    busy, col = None, -1
    for e in range(len(i)):
        if j[e] != col:
            busy, col = np.full(len(rows), -1), j[e]
        free = (i[e] > busy) & (xb[e] != -2)
        taken[e] = free
        busy = np.where(free, np.where(xb[e] == -1, p.T, xb[e]), busy)        # still open: nothing new for that cell
    return i, j, px, xb, taken


def net_pct(p, side, i, j, px):
    r = px / p.o[i + 1, j][:, None]
    return ((r - 1) if side == "long" else (1 - r)) * 100


# --------------------------------------------------------------------------------------------------------------- candles
def _fetch(m, sym, period, iv):
    """One download that does not stay in the shared candle cache (the pass would push the live engines' frames out)."""
    had = m.data_fetch.cache_entry_time(sym, period, iv) is not None
    df = m.fetch_ohlc(sym, period, iv)
    if not had:
        with m.data_fetch._CACHE_LOCK:
            m.data_fetch._DATA_CACHE.pop((sym, period, iv), None)
    return df


def _frame(df):
    t = pd.DatetimeIndex(pd.to_datetime(df["Date"]))
    d = df[list(BP.COLS)].astype(float)
    d.index = t.tz_convert("Asia/Kolkata").tz_localize(None) if t.tz is not None else t
    return d.dropna(subset=["Open", "High", "Low", "Close"])


def load(m, sym, need, day: str) -> dict:
    """{tf: frame} up to and including `day`; 15m is built from 5m and 4h from 1h, so a stock costs one download per source."""
    out, end = {}, pd.Timestamp(day) + pd.Timedelta(days=1)
    try:
        if need & {"5m", "15m"}:
            raw = _fetch(m, sym, "1mo", "5m")
            out["5m"], out["15m"] = _frame(raw), _frame(m.data_fetch.resample_from_5m(raw, "15m"))
        if need & {"1h", "4h"}:
            raw = m._hourly_with_str_date(_fetch(m, sym, m.BOOK_BARS_PERIOD, "1h"), m.ist_now().replace(tzinfo=None))
            for tf in ("1h", "4h"):                                           # the 15:15 bar of the day is not final at 15:32
                f = m._book_bars_frame(raw, tf)
                out[tf] = f[f.index < pd.Timestamp(day)]
        if "1d" in need:
            f = m._book_daily_frame(_fetch(m, sym, "2y", "1d")).dropna(subset=["Open", "High", "Low", "Close"])
            out["1d"] = f[f.index < pd.Timestamp(day)]                        # the bar of the day itself may still change
        if "1m" in need:
            out["1m"] = _frame(_fetch(m, sym, "2d", "1m"))
    except Exception as e:  # noqa: BLE001 - one stock never stops the pass
        HEALTH["last_fetch_error"] = f"{sym}: {type(e).__name__}: {str(e)[:120]}"
    return {tf: f[f.index < end] for tf, f in out.items() if tf in need and f is not None and len(f)}


def _bench(m, need, day):
    f = load(m, m.UNIVERSAL_REFERENCE_INDEX, need, day)
    return {tf: x["Close"] for tf, x in f.items()}


# --------------------------------------------------------------------------------------------------------------- one day
def _costs(m) -> dict:
    import strategy_registry as sr
    return {tf: sr.product_cost_pct(sr.AssetClass.EQUITY_INTRADAY if tf in MINUTES else sr.AssetClass.EQUITY_SWING) for tf in BARS}


def compute(m, tf, frames, bench, since: str, after: str, day: str, acc: dict, events: list, cost: float) -> int:
    """Adds the trades of one candle size and one batch of stocks to acc / events. Same-day sizes: entries of the days after
    `after`. Longer sizes: the walk starts at `since`, and a trade counts on the day it closes."""
    p = BP.Panel({s: f for s, f in frames.items() if len(f) >= MIN_BARS}, tf, BARS[tf], bench)
    if not p.syms:
        return 0
    ns = lambda d, k=0: int((pd.Timestamp(d) + pd.Timedelta(days=k)).value)  # noqa: E731
    same_day, sigs, n_sig = tf in MINUTES, {}, 0
    for side in ("long", "short"):
        for key, rows in cells(m).get((tf, side), {}).items():
            if key not in sigs:
                sigs[key] = BP.signals(p, *key)
            got = key_trades(p, sigs[key], side, rows, ns(after, 1) if same_day else ns(since), ns(day, 1) - 1)
            if got is None:
                continue
            i, j, px, xb, taken = got
            g = net_pct(p, side, i, j, px)
            xday = np.where(xb >= 0, p.ts[np.clip(xb, 0, None), j[:, None]], np.iinfo(np.int64).max)
            closed = taken & (xb >= 0) & (xday >= ns(after, 1)) & (xday < ns(day, 1))
            held = xb - i[:, None]
            for c in np.flatnonzero(closed.any(0)):
                on = closed[:, c]
                x, y = g[on, c] - cost, g[on, c] - 0.8
                a = acc.setdefault(rows[c][0], [0, 0, 0.0, 0.0, 0.0, 0.0, 0])
                for k, v in enumerate((on.sum(), (x > 0).sum(), x[x > 0].sum(), -x[x <= 0].sum(), y[y > 0].sum(), -y[y <= 0].sum(), held[on, c].sum())):
                    a[k] += v.item()
            if same_day:                                                      # thousands of signals a day: one line per signal kind and day
                eday = p.ts[i + 1, j] // 86_400_000_000_000
                for d in np.unique(eday):
                    tk = taken[eday == d]
                    net = g[eday == d][tk] - cost
                    n = int(tk.any(1).sum())
                    n_sig += n
                    events.append([str(pd.Timestamp(d, unit="D"))[:10], tf, "|".join(map(str, key)), side, n, len(net), int((net > 0).sum()), float(net.sum())])
                continue
            for e in np.flatnonzero(taken.any(1)):
                tk, done = taken[e], taken[e] & (xb[e] >= 0)
                t0 = pd.Timestamp(p.ts[i[e] + 1, j[e]])
                if done.sum() == tk.sum() and not closed[e].any():
                    continue                                                  # finished on an earlier day: already recorded
                n_sig += 1
                net = g[e, done] - cost
                events.append((str(t0)[:10], tf, "|".join(map(str, key)), side, p.syms[j[e]], str(t0)[:16], round(float(p.o[i[e] + 1, j[e]]), 4),
                               round(float(BP.atr14(p)[i[e], j[e]]), 4), int(tk.sum()), int((tk & (xb[e] == -1)).sum()), int((net > 0).sum()),
                               round(float(net.mean()), 4) if len(net) else None))
    return n_sig


def _event_rows(tf, events) -> list:
    """Rows of the events table. A same-day size gets one row per day and signal kind over all stock batches."""
    if tf not in MINUTES:
        return events
    tot: dict = {}
    for *k, n, trades, wins, net in events:
        a = tot.setdefault(tuple(k), [0, 0, 0, 0.0])
        for x, v in enumerate((n, trades, wins, net)):
            a[x] += v
    return [(d, tf, sig, side, f"{a[0]} signals", d, None, None, a[1], 0, a[2], round(a[3] / a[1], 4) if a[1] else None)
            for (d, _tf, sig, side), a in tot.items()]


def _prev_day(m, day: str) -> str:
    d = pd.Timestamp(day)
    while True:
        d -= pd.Timedelta(days=1)
        if m.is_nse_trading_day(d.date()):
            return str(d.date())


def run_day(m, conn, day: str) -> dict:
    """One pass for `day` (idempotent: a candle size already done for the day is left alone; missed days are caught up as far as the
    downloaded candles reach). Everything of one candle size is written in one transaction."""
    t0 = time.time()
    done = {r["tf"]: dict(r) for r in conn.execute(f"SELECT * FROM {RUNS}").fetchall()}
    prev = _prev_day(m, day)
    target = {tf: (day if tf in MINUTES else prev) for tf in BARS}             # 1h / 4h / 1d: through the last finished day
    need = {tf for tf, side in GROUPS if cells(m).get((tf, side)) and done.get(tf, {}).get("last_day", "") < target[tf]}
    if not need:
        return {"status": "already done", "day": day}
    syms = sorted(set(m.SWING_WATCHLIST) - set(m.ETF_SYMBOLS))
    since = {tf: done[tf]["since"] if tf in done else target[tf] for tf in need}
    after = {tf: done[tf]["last_day"] if tf in done else _prev_day(m, target[tf]) for tf in need}
    cost, bench = _costs(m), _bench(m, need, day)
    acc, events = {tf: {} for tf in need}, {tf: [] for tf in need}
    seen, spent, sigs = dict.fromkeys(need, 0), dict.fromkeys(need, 0.0), dict.fromkeys(need, 0)
    pool = m._prefetch_pool(4, "book-paper")
    for a in range(0, len(syms), CHUNK):
        part = syms[a:a + CHUNK]
        got = dict(zip(part, pool.map(lambda s: load(m, s, need, day), part)))
        for tf in sorted(need):
            fr = {s: f[tf] for s, f in got.items() if tf in f}
            seen[tf] += sum(1 for f in fr.values() if str(f.index[-1])[:10] >= target[tf])
            t1 = time.time()
            sigs[tf] += compute(m, tf, fr, bench.get(tf), since[tf], after[tf], target[tf], acc[tf], events[tf], cost[tf])
            spent[tf] += time.time() - t1
        del got
        m._malloc_trim_only()
    out = {"status": "done", "day": day, "tf": {}}
    for tf in sorted(need):
        if seen[tf] < 0.5 * len(syms):                                        # half the list without the day's candles: try again later
            out["tf"][tf] = {"status": "too few candles", "stocks": seen[tf]}
            out["status"] = "incomplete"
            continue
        d = target[tf]
        for tag, v in acc[tf].items():
            conn.execute(f"""INSERT INTO {STATS} (tag, n, wins, gain, loss, gain08, loss08, bars, last_day) VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(tag) DO UPDATE SET n = n + excluded.n, wins = wins + excluded.wins, gain = gain + excluded.gain, loss = loss + excluded.loss,
                gain08 = gain08 + excluded.gain08, loss08 = loss08 + excluded.loss08, bars = bars + excluded.bars, last_day = excluded.last_day
                WHERE {STATS}.last_day < excluded.last_day""", (tag, v[0], v[1], *(round(x, 4) for x in v[2:6]), v[6], d))
        conn.executemany(f"INSERT OR REPLACE INTO {EVENTS} VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", _event_rows(tf, events[tf]))
        trades = sum(v[0] for v in acc[tf].values())
        conn.execute(f"INSERT OR REPLACE INTO {RUNS} VALUES (?,?,?,?,?,?,?,?,?)",
                     (tf, since[tf], d, seen[tf], len(syms) - seen[tf], sigs[tf], trades, round(spent[tf], 2), time.time()))
        conn.execute(f"DELETE FROM {EVENTS} WHERE tf = ? AND still_open = 0 AND day < ?", (tf, str((pd.Timestamp(d) - pd.Timedelta(days=KEEP_DAYS)).date())))
        conn.commit()
        out["tf"][tf] = {"status": "done", "stocks": seen[tf], "signals": sigs[tf], "trades": trades, "calc_s": round(spent[tf], 2)}
    out["seconds"] = round(time.time() - t0, 1)
    return out


def due(m, now=None) -> str | None:
    now = now or m.ist_now()
    if now.hour * 60 + now.minute < START_MIN or not m.is_nse_trading_day(now.date()) or HEALTH["running"]:
        return None
    day = now.strftime("%Y-%m-%d")
    last = HEALTH["last"] or {}
    if (last.get("day"), last.get("status")) in ((day, "done"), (day, "already done")) or time.time() - HEALTH["last_try"] < RETRY_S:
        return None
    if HEALTH["tries"][0] == day and HEALTH["tries"][1] >= TRIES:
        return None                                                           # the next trading day's pass catches the day up
    if not set(TABLES) <= set(m._git_tier_hydrated):
        return None                                                           # totals not restored yet: a new row would hide the old ones
    return day


def launch(m, now=None) -> bool:
    """Called by every scheduler tick; starts at most one background pass a day (again after 15 min when candles were missing)."""
    day = due(m, now)
    if not day:
        return False
    HEALTH.update(running=True, last_try=time.time(), tries=[day, HEALTH["tries"][1] + 1 if HEALTH["tries"][0] == day else 1])

    def work():
        try:
            conn = m.get_db()
            try:
                HEALTH["last"] = run_day(m, conn, day)
            finally:
                conn.close()
            HEALTH["last_error"] = None
            print(f"[BOOK PAPER] {HEALTH['last']}")
        except Exception as e:  # noqa: BLE001
            HEALTH["last_error"] = f"{type(e).__name__}: {str(e)[:200]}"
            print(f"[BOOK PAPER] pass failed (non-fatal): {HEALTH['last_error']}")
        finally:
            import gc
            gc.collect()
            m._malloc_trim_only()                                             # the candles and matrices of the pass go back to the system
            HEALTH["running"] = False
    threading.Thread(target=work, name="book-paper", daemon=True).start()
    return True


def report(m, conn, top: int = 100) -> dict:
    ist = lambda t: dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%d-%b-%Y %H:%M IST") if t else None  # noqa: E731
    pf = lambda g, l: round(g / l, 3) if l else None  # noqa: E731, E741
    rows = [dict(tag=r["tag"], trades=r["n"], wins=r["wins"], pfnet=pf(r["gain"], r["loss"]), pfnet_at_0_8=pf(r["gain08"], r["loss08"]),
                 net_pct_sum=round(r["gain"] - r["loss"], 2), avg_bars=round(r["bars"] / r["n"], 1), last_trade_day=r["last_day"])
            for r in conn.execute(f"SELECT * FROM {STATS} WHERE n > 0").fetchall()]
    rows.sort(key=lambda r: -r["net_pct_sum"])
    return {"paper_only": True, "cost_pct": _costs(m), "cells": {f"{tf} {side}": sum(map(len, g.values())) for (tf, side), g in cells(m).items()},
            "cells_total": len(tags(m)), "cells_with_trades": len(rows), "runs": [dict(r, ran_ist=ist(r["ran_ts"])) for r in conn.execute(f"SELECT * FROM {RUNS}").fetchall()],
            "best": rows[:top], "worst": rows[::-1][:top],
            "signals": [dict(r) for r in conn.execute(f"SELECT * FROM {EVENTS} ORDER BY entry_bar DESC LIMIT 300").fetchall()],
            "health": {k: (ist(v) if k == "last_try" else v) for k, v in HEALTH.items()}}
