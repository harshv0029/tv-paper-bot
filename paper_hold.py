"""B-2201 (user 2026-12-24: "Paper only hold will be nullified. Holding should be checked on real money account like Kotak just before
execution"): a stock that is held ONLY on paper no longer keeps a strategy that is allowed real money away from it.

How: begin() writes down the paper holder (table paper_hold_release) and takes its row away, the engine's own entry code runs with every gate
it always had, and end() looks for the REAL position. There: the paper holder is closed in the paper record (paper_hold_released, at the
price just paid) and the new trade owns the stock. Not there, for whatever reason: the new paper trade is taken back and the holder's rows
are put back exactly as they were. While a DAY LIMIT entry rests the holder stays; on_fill() hands over when it fills. resolve() finishes a
hand-over that a restart cut in two: the real position decides who owns the row, so it always has an owner and that owner's stop.

`m` = main. Engines: swing (long, CNC), buy and short (intraday, MIS). This file sends no order and asks Kotak nothing."""
from __future__ import annotations

import contextlib
import json
import threading
import time

TABLE = "paper_hold_release"
DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    engine TEXT NOT NULL, symbol TEXT NOT NULL, state TEXT NOT NULL, tag TEXT, created_ts REAL NOT NULL, snap TEXT NOT NULL,
    PRIMARY KEY (engine, symbol))"""
REASON = "paper_hold_released"
STALE_S = 180        # an attempt older than this was cut off by a restart
BAR_S = 300          # intraday engines: one attempt per stock and 5-minute bar

# engine -> own paper table, own real table, tables whose rows step aside, extra per-stock state that belongs to the paper trade
ENGINES = {
    "swing": {"sig": "signal_state_swing", "real": "real_positions_swing", "rows": ("signal_state_swing",),
              "extra": (("swing_exit_variant", ""), ("swing_ltp_peak", ""), ("swing_trail_peak", " AND side = 'long'")), "product": "CNC"},
    "buy": {"sig": "signal_state", "real": "real_positions", "rows": ("signal_state", "signal_state_short"), "extra": (), "product": "MIS"},
    "short": {"sig": "signal_state_short", "real": "real_positions_short", "rows": ("signal_state_short", "signal_state"), "extra": (), "product": "MIS"},
}
_TLS = threading.local()
BUSY: set = set()    # stocks in the middle of a hand-over: the tick's entry retry leaves them alone
_LAST_BAR: dict = {}
WINDOW_S, MAX_ATTEMPTS = 900, 40     # one attempt reads Kotak at most 5 times: 200 extra reads in 15 minutes is the ceiling
_WIN: dict = {"no": None, "n": 0, "waits": set(), "first": set()}


def real_only() -> bool:
    """True while an engine's entry code runs for a stock that is held on paper: only strategies allowed real money may enter."""
    return bool(getattr(_TLS, "on", False))


def wired_here(m, tag) -> bool:
    return not real_only() or bool(m._is_strategy_viable_for_real_money(tag))


def _rows(conn, table, symbol, more=""):
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE symbol = ?{more}", (symbol,)).fetchall()]


def _held(rows):
    return [r for r in rows if r.get("status", "long") in ("long", "short")]


def _put(conn, table, row):
    cols = list(row)
    conn.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [row[c] for c in cols])


def real_trade_today(m, conn, symbol) -> bool:
    """A real order on this stock was filled today (any engine): the done-today rule for real trades."""
    return conn.execute("SELECT 1 FROM real_trades WHERE symbol = ? AND status = 'confirmed' AND ts >= ? LIMIT 1",
                        (symbol, m.ist_midnight_epoch(m.ist_now()))).fetchone() is not None


def done_today(m, conn, symbol, real_mirrored) -> bool:
    """One trade a stock and day (Chan long cells) counts REAL trades once real trading is on; a paper trade of today does not use it up."""
    try:
        return not (real_mirrored and m.is_real_trading_enabled(conn)) or real_trade_today(m, conn, symbol)
    except Exception:  # noqa: BLE001 - unknown = the rule as it was
        return True


@contextlib.contextmanager
def _all_or_nothing(conn):
    conn.execute("SAVEPOINT paper_hold")
    try:
        yield
        conn.execute("RELEASE paper_hold")
    except Exception:
        conn.execute("ROLLBACK TO paper_hold")
        conn.execute("RELEASE paper_hold")
        raise


def real_owner(m, conn, engine, symbol):
    """What of this bot's own real book already sits on the stock for the engine's Kotak product (row, resting or queued entry), or None."""
    e = ENGINES[engine]
    if m._db_rows_for_product(conn, symbol, e["product"]) or conn.execute(f"SELECT 1 FROM {e['real']} WHERE symbol = ?", (symbol,)).fetchone():
        return "real position"
    if m._limit_entry_resting(conn, symbol):
        return "resting limit entry"
    if hasattr(m, "_fod") and m._fod.held_symbol(conn, symbol):   # B-2193 futures / sold options, once that module ships
        return "future or sold option"
    if engine == "swing" and symbol in m._open_trigger_symbols_queued(conn):
        return "queued for the open"
    return None


def may_release(m, conn, engine, symbol) -> bool:
    """Real trading of the engine is on, its market is open, and nothing real sits on the stock or was traded in it today."""
    try:
        on = m.is_real_swing_trading_enabled() if engine == "swing" else m.is_real_trading_enabled(conn)
        if not on or not m._nse_equity_market_open_now() or real_owner(m, conn, engine, symbol) or real_trade_today(m, conn, symbol):
            return False
        return conn.execute(f"SELECT 1 FROM {TABLE} WHERE engine = ? AND symbol = ?", (engine, symbol)).fetchone() is None
    except Exception as e:  # noqa: BLE001 - unknown = as before, the stock stays blocked
        print(f"[PAPER HOLD] {symbol}: check failed, stock stays blocked: {e}")
        return False


def _within_limit(m, conn, symbol, side) -> bool:
    """At most MAX_ATTEMPTS attempts over paper holders per 15 minutes. A stock that had to wait goes first in the next 15; the wait is logged."""
    no = int(time.time() // WINDOW_S)
    if _WIN["no"] != no:
        _WIN.update(no=no, n=0, first=_WIN["waits"], waits=set())
    keep = 0 if symbol in _WIN["first"] else len(_WIN["first"])      # places kept for the stocks that waited
    if _WIN["n"] < MAX_ATTEMPTS - min(keep, MAX_ATTEMPTS - 1):
        _WIN["n"] += 1
        _WIN["first"].discard(symbol)
        return True
    if symbol not in _WIN["waits"]:
        _WIN["waits"].add(symbol)
        m._log_real_attempt(conn, symbol, side, "skipped_paper_hold_read_limit",
                            detail=f"B-2201: {MAX_ATTEMPTS} attempts over paper holders in 15 minutes; this stock goes first in the next 15")
    return False


def first_allowed(m, fired):
    """The first (tag, signal) in the engine's own scan order whose strategy is allowed real money."""
    return next(((t, s) for t, s in fired or () if m._is_strategy_viable_for_real_money(t)), None)


def begin(m, conn, engine, symbol):
    """Takes the paper holder's rows away and remembers them. Returns a token for end()."""
    e = ENGINES[engine]
    snap = {"rows": {t: _rows(conn, t, symbol) for t in e["rows"]}, "extra": {t: _rows(conn, t, symbol, w) for t, w in e["extra"]},
            "book": _rows(conn, "positions", symbol), "last_trade": conn.execute("SELECT COALESCE(MAX(id), 0) FROM trades").fetchone()[0]}
    BUSY.add(symbol)
    _TLS.on = True
    try:
        conn.execute(f"INSERT OR REPLACE INTO {TABLE} (engine, symbol, state, tag, created_ts, snap) VALUES (?, ?, 'trying', NULL, ?, ?)",
                     (engine, symbol, time.time(), json.dumps(snap)))
        for t in e["rows"]:
            conn.execute(f"DELETE FROM {t} WHERE symbol = ?", (symbol,))
        for t, w in e["extra"]:
            conn.execute(f"DELETE FROM {t} WHERE symbol = ?{w}", (symbol,))
        conn.commit()
    except Exception:
        conn.rollback()
        BUSY.discard(symbol)
        _TLS.on = False
        raise
    return {"engine": engine, "symbol": symbol, "snap": snap}


def end(m, conn, token) -> str:
    """'released' (a real position is there, the paper holder is closed), 'resting' (limit order waits, holder is back) or 'kept'."""
    if not token:
        return "none"
    try:
        return _settle(m, conn, token["engine"], token["symbol"], token["snap"])
    finally:
        BUSY.discard(token["symbol"])
        _TLS.on = False


def _real_row(conn, engine, symbol):
    r = conn.execute(f"SELECT * FROM {ENGINES[engine]['real']} WHERE symbol = ?", (symbol,)).fetchone()
    return dict(r) if r else None


def _settle(m, conn, engine, symbol, snap):
    e, real = ENGINES[engine], _real_row(conn, engine, symbol)
    mine = _rows(conn, e["sig"], symbol)
    if real:
        with _all_or_nothing(conn):
            _close_record(m, conn, engine, symbol, snap, real)
            conn.execute(f"DELETE FROM {TABLE} WHERE engine = ? AND symbol = ?", (engine, symbol))
            if engine == "swing":
                conn.execute("INSERT OR IGNORE INTO swing_done_today (day, symbol) VALUES (?, ?)", (m.ist_now().strftime("%Y-%m-%d"), symbol))
        conn.commit()   # no row of the new trade (it was lost): the 5-minute backfill builds it from the real position
        _push(m, conn, engine)
        return "released"
    new = {"rows": mine, "extra": {t: _rows(conn, t, symbol, w) for t, w in e["extra"]},
           "trades": [dict(r) for r in conn.execute("SELECT * FROM trades WHERE symbol = ? AND id > ?", (symbol, snap["last_trade"])).fetchall()]}
    rests = bool(mine) and engine == "swing" and m._limit_entry_resting(conn, symbol)
    with _all_or_nothing(conn):
        _put_back(conn, engine, symbol, snap)
        if rests:
            conn.execute(f"UPDATE {TABLE} SET state = 'limit', tag = ?, snap = ? WHERE engine = ? AND symbol = ?", (mine[0]["strategy"], json.dumps(new), engine, symbol))
        else:
            conn.execute(f"DELETE FROM {TABLE} WHERE engine = ? AND symbol = ?", (engine, symbol))
    conn.commit()
    return "resting" if rests else "kept"


def _put_back(conn, engine, symbol, snap):
    """The new paper trade never happened; the holder's rows are what they were."""
    e = ENGINES[engine]
    conn.execute("DELETE FROM trades WHERE symbol = ? AND id > ?", (symbol, snap["last_trade"]))
    conn.execute("DELETE FROM positions WHERE symbol = ?", (symbol,))
    for r in snap["book"]:
        _put(conn, "positions", r)
    for group, names in (("rows", [(t, "") for t in e["rows"]]), ("extra", e["extra"])):
        for t, w in names:
            conn.execute(f"DELETE FROM {t} WHERE symbol = ?{w}", (symbol,))
            for r in snap[group].get(t, ()):
                _put(conn, t, r)


def _close_record(m, conn, engine, symbol, snap, real):
    """Paper exit of every holder that stepped aside, at the price of the real fill, stamped just before the real position opened: a paper
    sale AFTER it would later be read as the strategy's own exit (_swing_paper_exit_on_record)."""
    px, ts = float(real.get("entry_price") or 0), float(real.get("opened_at") or time.time()) - 1
    for table, rows in snap["rows"].items():
        for r in _held(rows):
            at = px or float(r["entry_price"] or 0)
            fx, qty = float(r.get("fx_to_inr") or 1), float(r["qty"] or 0)
            if table == "signal_state_short":
                conn.execute("INSERT INTO short_trades_closed (ts, symbol, qty, entry_price, exit_price, fx_to_inr, pnl_inr, exit_reason, strategy) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (ts, symbol, qty, r["entry_price"], at, fx, (r["entry_price"] - at) * qty * fx, REASON, r.get("strategy")))
                continue
            m.apply_paper_trade(conn, symbol, "sell", qty, at)
            conn.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (?, ?, 'sell', ?, ?, ?, ?, ?)",
                         (ts, symbol, qty, at, fx, m.SWING_STRATEGY_TAG if engine == "swing" else r.get("strategy"),
                          json.dumps({"exit_reason": REASON, "gross_pnl_native": (at - r["entry_price"]) * qty, "strategy": r.get("strategy")})))
    olds = ", ".join(str(r.get("strategy")) for rows in snap["rows"].values() for r in rows) or "none"
    print(f"[PAPER HOLD] {symbol}: real {engine} position opened by {real.get('strategy')}; paper holder closed ({olds}) @ {px:.2f}")


def _push(m, conn, engine):
    try:
        if engine == "swing":
            m._sync_signal_state_swing_external(conn)
        else:
            m.sync_generic_tables_external(only=("signal_state", "signal_state_short", TABLE))
    except Exception as e:  # noqa: BLE001 - the tick's mirror pass sends it again
        print(f"[PAPER HOLD] mirror push failed (sent again by the tick): {e}")


def on_fill(m, conn, symbol, tag) -> None:
    """A resting limit entry of the swing engine was filled: its trade takes the row from the paper holder now, before the stop is placed."""
    r = conn.execute(f"SELECT * FROM {TABLE} WHERE engine = 'swing' AND symbol = ? AND state = 'limit'", (symbol,)).fetchone()
    if r is None:
        return
    new, real = json.loads(r["snap"]), _real_row(conn, "swing", symbol)
    holder = {"rows": {"signal_state_swing": _rows(conn, "signal_state_swing", symbol)}}
    with _all_or_nothing(conn):
        conn.execute("DELETE FROM signal_state_swing WHERE symbol = ?", (symbol,))
        for t, w in ENGINES["swing"]["extra"]:
            conn.execute(f"DELETE FROM {t} WHERE symbol = ?{w}", (symbol,))
            for row in new["extra"].get(t, ()):
                _put(conn, t, row)
        _close_record(m, conn, "swing", symbol, holder, real or {})
        for row in new["rows"]:
            _put(conn, "signal_state_swing", row)
            m.apply_paper_trade(conn, symbol, "buy", row["qty"], row["entry_price"])
        for t in new["trades"]:
            conn.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         tuple(t[k] for k in ("ts", "symbol", "action", "qty", "price", "fx_to_inr", "strategy", "raw_payload")))
        conn.execute(f"DELETE FROM {TABLE} WHERE engine = 'swing' AND symbol = ?", (symbol,))
        conn.execute("INSERT OR IGNORE INTO swing_done_today (day, symbol) VALUES (?, ?)", (m.ist_now().strftime("%Y-%m-%d"), symbol))
    conn.commit()


def resolve(m, conn) -> int:
    """Finishes what a restart cut in two. A real position there: its strategy keeps (or gets back) the row. None: the holder is put back."""
    n = 0
    try:
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM {TABLE}").fetchall()]
    except Exception:  # noqa: BLE001 - a database from before this table
        return 0
    for r in rows:
        eng, sym = r["engine"], r["symbol"]
        if sym in BUSY or (r["state"] == "trying" and time.time() - r["created_ts"] < STALE_S):
            continue
        try:
            if r["state"] == "limit":
                real = _real_row(conn, "swing", sym)
                if real and real.get("strategy") == r["tag"]:
                    on_fill(m, conn, sym, r["tag"])
                elif not m._limit_entry_resting(conn, sym):
                    conn.execute(f"DELETE FROM {TABLE} WHERE engine = ? AND symbol = ?", (eng, sym))
                    conn.commit()
                else:
                    continue
            else:
                _settle(m, conn, eng, sym, json.loads(r["snap"]))
            n += 1
            print(f"[PAPER HOLD] {sym}: unfinished {eng} hand-over settled after a restart")
        except Exception as e:  # noqa: BLE001 - one stock must not stop the rest
            print(f"[PAPER HOLD] {sym}: hand-over not settled, tried again: {e}")
    return n


# ------------------------------------------------------------------ the engines
def _b2063_hit(m, symbol, df, today):
    """The O'Neil entry-trigger cells of the daily pass (B-2063 Part A) come last in the chain and are not in the scan list."""
    op, hi = m._SWING_LIVE_OHL.get(symbol, (None, None))
    for tag, cell in m.B2063_CELLS.items():
        if cell["part"] == "A" and m._is_strategy_viable_for_real_money(tag):
            sig = m.b2063_daily_entry_signal(df, tag, symbol, m._SWING_LIVE_PX.get(symbol), op, hi, today)
            if sig:
                return tag, sig
    return None


def swing_daily(m, conn, symbol, df, fired, capital, today, fx=1.0) -> str:
    """Never raises: one stock must not end the daily pass."""
    try:
        return _swing_daily(m, conn, symbol, df, fired, capital, today, fx)
    except Exception as e:  # noqa: BLE001
        print(f"[PAPER HOLD] {symbol}: daily look failed, the stock stays with its paper holder: {type(e).__name__}: {e}")
        return "none"


def _swing_daily(m, conn, symbol, df, fired, capital, today, fx):
    """Daily swing pass, stock held on paper or done today on paper: the best fired strategy that is allowed real money gets its real attempt."""
    hit = first_allowed(m, fired) or _b2063_hit(m, symbol, df, today)
    if hit is None or not may_release(m, conn, "swing", symbol):
        return "none"
    tag, sig = hit
    entry = float(sig["entry_price"])
    stop = m.swing_exitinval_stop(entry, sig["atr_at_entry"]) if tag in (m.SWING_EXITINVAL_VP_TAG, m.SWING_EXITINVAL_OB_TAG) else float(sig["stop_loss"])
    risk = m.NSE_STOCK_PARAM_OVERRIDES.get(symbol, m.NSE_STOCK_DEFAULT_PARAMS)["risk_pct"]
    atr = None if tag == "gap_and_go" else sig.get("atr_at_entry")
    return swing_enter(m, conn, symbol, tag, entry, stop, atr, today, risk, capital, fx, sig.get("gap_low"), {k: sig[k] for k in ("signal_day",) if k in sig})


def swing_enter(m, conn, symbol, tag, entry, stop, atr, day, risk_pct, capital, fx=1.0, gap_low=None, more=None) -> str:
    """One swing entry over a paper holder, written like every other swing entry of the bot, then its real order."""
    qty = m._swing_position_size(conn, capital, risk_pct, entry, stop)
    if qty <= 0:
        return "none"
    small = m._swing_too_small(conn, symbol, entry, stop, tag)   # B-2245: no Kotak reads and no hand-over for a stock the account cannot buy
    if small:
        m._log_real_attempt(conn, symbol, "B", small[0], price_est=entry, strategy=tag, detail=small[1])
        return "none"
    if not _within_limit(m, conn, symbol, "B"):
        return "none"
    token = begin(m, conn, "swing", symbol)
    out = "kept"
    try:
        _put(conn, "signal_state_swing", {"symbol": symbol, "strategy": tag, "entry_day": day, "entry_price": entry, "initial_stop_loss": stop,
                                          "gap_low": gap_low, "qty": qty, "entry_ts": time.time(), "fx_to_inr": fx, "atr_at_entry": atr, "running_max_close": entry})
        m.apply_paper_trade(conn, symbol, "buy", qty, entry)
        conn.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload) VALUES (?, ?, 'buy', ?, ?, ?, ?, ?)",
                     (time.time(), symbol, qty, entry, fx, m.SWING_STRATEGY_TAG, json.dumps({"entry_reason": tag, "stop_loss": stop, "atr_at_entry": atr, **(more or {})})))
        conn.commit()
        m._maybe_place_real_swing_entry(conn, symbol, qty, entry, stop, tag)
    except Exception as e:  # noqa: BLE001 - end() looks at the real position, not at this
        print(f"[PAPER HOLD] {symbol}: entry of {tag} failed: {type(e).__name__}: {e}")
    finally:
        out = end(m, conn, token)
    return out


def hourly_begin(m, conn, symbol, fired):
    """1h / 4h swing pass: token when a fired strategy is allowed real money and the stock may be released; the pass's own entry chain then
    runs as for a free stock (only those strategies may enter) and calls end()."""
    if first_allowed(m, fired) is None or not may_release(m, conn, "swing", symbol) or not _within_limit(m, conn, symbol, "B"):
        return None
    return begin(m, conn, "swing", symbol)


def intraday(m, engine, symbol, run_core, real_entry, now_ts=None) -> str:
    """Intraday buy / short: the engine's scan is run once more per 5-minute bar as if the stock were flat, for strategies allowed real money
    only. run_core() -> the scan's result, real_entry() = the engine's own real order function."""
    cells = (*m.CHAN_LONG_CELLS, *m.CHAN_GAP_LONG_CELLS, m._top3.TAG_LONG, m._brd.TAG_FALL, *m._mkd.LONG_TAGS) if engine == "buy" else (*m.CHAN_SHORT_CELLS, m._top3.TAG_SHORT, *m._mkd.SHORT_TAGS, *m._i15.SHORT_TAGS)
    bar = int((now_ts or time.time()) // BAR_S)
    if not symbol.endswith(".NS") or _LAST_BAR.get((engine, symbol)) == bar:
        return "none"
    _LAST_BAR[(engine, symbol)] = bar
    with m.closing(m.get_db()) as conn:
        if not any(_held(_rows(conn, t, symbol)) for t in ENGINES[engine]["rows"]) or not any(m._is_strategy_viable_for_real_money(t) for t in cells) \
                or not may_release(m, conn, engine, symbol):
            return "none"
        token = begin(m, conn, engine, symbol)
        try:
            res = run_core() or {}
            if res.get("action_taken") == ("entered_long" if engine == "buy" else "entered_short"):
                _TLS.on = False
                if _within_limit(m, conn, symbol, "B" if engine == "buy" else "S"):
                    real_entry()
        except Exception as e:  # noqa: BLE001
            print(f"[PAPER HOLD] {symbol}: intraday {engine} attempt failed: {type(e).__name__}: {e}")
        finally:
            out = end(m, conn, token)
    return out
