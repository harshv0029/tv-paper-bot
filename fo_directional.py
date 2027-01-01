"""B-2191 / B-2193: real SOLD options (instead of the opposite option buy) and real stock FUTURES (instead of delivery shares), one lot
a time, each with a stop at Kotak from the fill on. fo_choice.choose() decides; this module sends, protects, closes and records.

Both switches in main (FO_SELL_OPTION_REAL, FO_FUTURE_REAL) ship OFF: then no function here opens anything. Protection, exits and
records of legs that exist run whatever the switches say. fo_strangle_real.py (B-2252, sold strangles) opens its legs here too, under
its own limits, as do fo_ratio_real.py (B-2257), fo_optsale_real.py (B-2258) and fo_book_real.py (B-2367); only those four keep sold options overnight. The legs live in their own table, so no function written for bought options
(where SELL means close) can ever touch them.

Order of an entry: the row is written BEFORE the order ("opening"), so a restart between the order and the stop still finds the leg;
then the order, the fill from Kotak's book, the stop for exactly the filled quantity; a refused stop closes the leg at once.
sync() = the governance pass of one leg (tick, 5-minute check, 09:15): Kotak first, then the row, then act. A sold option is closed
the same day; a future is closed before its physical-delivery days and is NOT rolled: the strategy may enter the next month itself.
`m` = main."""
from __future__ import annotations

import threading
import time

import fo_choice
import kotak_fo_dir_orders as K

TABLE = "real_fo_dir_positions"
DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    leg_key TEXT PRIMARY KEY, kind TEXT NOT NULL, side TEXT NOT NULL, src TEXT NOT NULL, src_key TEXT NOT NULL, underlying TEXT NOT NULL,
    strategy_tag TEXT NOT NULL, kotak_trading_symbol TEXT NOT NULL, instrument_token TEXT NOT NULL, exchange_segment TEXT NOT NULL,
    expiry TEXT, strike REAL, lot_size INTEGER, tick REAL NOT NULL, qty INTEGER NOT NULL, entry_price REAL NOT NULL, entry_order_id TEXT,
    opened_at REAL NOT NULL, day TEXT NOT NULL, state TEXT NOT NULL, stop_price REAL NOT NULL, trail_frac REAL, best_price REAL,
    sl_order_id TEXT, sl_trigger_price REAL, unprotected_since REAL)"""
FILL_WAIT_S = 120            # an order Kotak does not show as filled within this time is cancelled and its row dropped
NO_STOP_EXIT_S = 60          # no stop could be placed for this long: out at market
MIN_DAYS_TO_EXPIRY = 5       # a future this close to its expiry is not opened
MIN_FILL_TRIES, FILL_SLEEP_S = 5, 1.0
_LOCK = threading.RLock()


def _log(m, conn, r, status, side=None, **kw):
    m._log_real_fo_attempt(conn, r["leg_key"], side or r["side"], status, kotak_trading_symbol=r["kotak_trading_symbol"], **kw)


def rows(conn, where="1=1", args=()):
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {TABLE} WHERE {where}", args).fetchall()]
    except Exception:  # noqa: BLE001 - an old database without the table holds nothing
        return []


def held_symbol(conn, symbol) -> bool:
    """A future (or a sold option) on this stock is open: no share entry on top of it."""
    return bool(rows(conn, "underlying = ?", (str(symbol).split(".")[0].upper(),)))


def reserved_inr(conn) -> float:
    """Loss still possible at the stops of the open legs, charges left out as for the other categories."""
    tot, pairs = 0.0, {}
    for r in rows(conn):
        stop = float(r["sl_trigger_price"] or r["stop_price"])
        dist = stop - r["entry_price"] if r["side"] == "S" else r["entry_price"] - stop
        one = r["qty"] * (max(dist, 0.0) + stop * K.LIMIT_GAP_PCT[r["kind"]] / 100.0)
        if r["src"] == "strangle":  # B-2252: each leg's stop already stands for the loss of the whole strangle
            pairs[r["src_key"]] = max(pairs.get(r["src_key"], 0.0), one)
        else:
            tot += one
    return round(tot + sum(pairs.values()), 2)


def charges(m, kind, price, qty) -> float:
    v = float(price) * float(qty)
    return m._ffh.round_trip_cost("opt" if kind == "option" else "fut", v, v)


# ------------------------------------------------------------------------------------------------------------------- entry
def decide(m, conn, kind, contract, side, price, stop, stats) -> dict:
    """fo_choice.choose() with live inputs: fresh free cash, today's loss room, Kotak's margin for this very contract."""
    import kotak_real_fo_orders as kf
    qty = int(contract["lot_size"])
    m._refresh_real_capital_cache()
    loss = m._real_loss_budget(conn)
    args = dict(side=side, price=price, stop=stop, qty=qty, charges=charges(m, kind, price, qty), free_cash=m._real_capital_cache.get("value"),
                risk_left=loss.get("left_inr") if loss.get("ok") and loss.get("real_pnl_today") is not None else None, stats=stats)
    first = fo_choice.choose(kind, margin=None, **args)
    if not first["why"].endswith("Kotak gave no margin figure"):
        return first                                                      # already refused: no call to Kotak needed
    try:
        margin = kf.check_margin_affordable(exchange_segment=contract["exchange_segment"], instrument_token=contract["instrument_token"],
                                            transaction_type=side, quantity=qty)
    except Exception as e:  # noqa: BLE001
        margin = {"ok": False, "detail": str(e)}
    return fo_choice.choose(kind, margin=margin, **args)


def open_leg(m, conn, *, leg_key, kind, side, src, src_key, contract, price, stop, tag, reason, trail_frac=None, sleep=time.sleep) -> str:
    """Sends one lot and protects it. "placed" = open with a live stop; "not_sent" = nothing reached Kotak, the caller may trade as
    today; anything else = an order went out, so the caller must NOT trade on top of it."""
    with _LOCK:
        if rows(conn, "leg_key = ? OR kotak_trading_symbol = ?", (leg_key, contract["kotak_trading_symbol"])):
            return "already_open"
        now, qty = time.time(), int(contract["lot_size"])
        r = dict(leg_key=leg_key, kind=kind, side=side, src=src, src_key=src_key, underlying=str(contract["underlying"]).upper(), strategy_tag=tag,
                 kotak_trading_symbol=contract["kotak_trading_symbol"], instrument_token=str(contract["instrument_token"]),
                 exchange_segment=contract["exchange_segment"], expiry=contract.get("expiry"), strike=contract.get("strike"), lot_size=qty,
                 tick=float(contract.get("tick_size") or 0.05), qty=qty, entry_price=float(price), opened_at=now, day=m.ist_now().strftime("%Y-%m-%d"),
                 state="opening", stop_price=float(stop), trail_frac=trail_frac, best_price=float(price), unprotected_since=now)
        before = K.state(r["kotak_trading_symbol"], side)
        if not before["ok"] or before["held"] != 0 or before["opening"] or before["closing"] or before["stops"]:
            _log(m, conn, r, "skipped_kotak_not_flat", detail=f"B-2191 {before.get('detail') or 'Kotak already shows a position or an order on this contract'}")
            return "not_sent"
        try:
            conn.execute(f"INSERT INTO {TABLE} ({','.join(r)}) VALUES ({','.join('?' * len(r))})", tuple(r.values()))
            conn.commit()
        except Exception as e:  # noqa: BLE001 - no record, no order
            print(f"[FO DIR] {leg_key}: row not written, no order sent: {e}")
            return "not_sent"
        _backup(m)
        res = K.open_market(r["kotak_trading_symbol"], r["exchange_segment"], qty, side)
        if not res.get("ok"):
            _log(m, conn, r, "failed", qty=qty, price_est=price, detail=f"reason: {reason}; {res.get('detail')}", raw_response=res.get("raw_response"))
            if res.get("maybe_sent"):
                conn.commit()
                return "unknown"                                          # the send broke off: the row stays, sync() finds out
            conn.execute(f"DELETE FROM {TABLE} WHERE leg_key = ?", (leg_key,))
            conn.commit()
            return "not_sent"
        conn.execute(f"UPDATE {TABLE} SET entry_order_id = ? WHERE leg_key = ?", (res["order_id"], leg_key))
        conn.commit()
        _log(m, conn, r, "confirmed", qty=qty, price_est=res.get("avg_price") or price, notional_inr=qty * float(price), order_id=res["order_id"],
             raw_response=res.get("raw_response"), detail=f"reason: {reason}; the stop follows")
        got = "waiting_for_fill"
        for i in range(MIN_FILL_TRIES):
            got = sync(m, conn, leg_key, "stop right after the fill", fresh=True)
            if got != "waiting_for_fill":
                break
            sleep(FILL_SLEEP_S)
        return "placed" if got in ("placed", "kept", "moved") else got


def _backup(m):
    try:
        m.sync_generic_tables_external(only=(TABLE,))
    except Exception as e:  # noqa: BLE001 - the 5-minute push sends it again
        print(f"[FO DIR] backup push failed: {e}")


# ------------------------------------------------------------------------------------------------------- protection and exit
def _drop(m, conn, r, why):
    conn.execute(f"DELETE FROM {TABLE} WHERE leg_key = ?", (r["leg_key"],))
    _log(m, conn, r, "closed_per_kotak", side=K.other(r["side"]), qty=r["qty"], detail=f"reason: {why}")
    conn.commit()
    _backup(m)


def close_leg(m, conn, r, reason) -> bool:
    """Out at market. Stops are cancelled first and the book is read again: with a stop still live or the leg already flat nothing is
    sent (it would open the opposite position). Kotak unreadable: nothing is sent either, it is said loudly and tried again."""
    with _LOCK:
        cur = rows(conn, "leg_key = ?", (r["leg_key"],))
        if not cur:
            return True
        r = cur[0]
        sym, back = r["kotak_trading_symbol"], K.other(r["side"])
        st = K.state(sym, r["side"])
        if st["ok"] and (st["stops"] or st["opening"]):
            for o in st["stops"] + st["opening"]:
                K._kro.cancel_real_order(o["order_id"])
            st = K.state(sym, r["side"])
        if not st["ok"]:
            print(f"[FO DIR] ALARM {r['leg_key']}: exit wanted but Kotak is unreadable ({st.get('detail')})")
            conn.execute(f"UPDATE {TABLE} SET state = 'exit_due' WHERE leg_key = ?", (r["leg_key"],))
            _log(m, conn, r, "exit_deferred", side=back, qty=r["qty"], detail=f"reason: {reason}; Kotak unreadable ({st.get('detail')}), next pass")
            conn.commit()
            return False
        if st["held"] <= 0:
            if not _surely_flat(m, r, st):
                _log(m, conn, r, "exit_deferred", side=back, qty=r["qty"], detail=f"reason: {reason}; Kotak lists no such position now, next pass")
                conn.commit()
                return False
            _drop(m, conn, r, f"{reason}; Kotak shows it closed, no order sent")
            return True
        if st["stops"] or st["closing"] or st["in_flight"]:
            conn.execute(f"UPDATE {TABLE} SET state = 'exit_due' WHERE leg_key = ?", (r["leg_key"],))
            _log(m, conn, r, "exit_deferred", side=back, qty=st["held"], detail=f"reason: {reason}; another closing order is still live, next pass")
            conn.commit()
            return False
        qty = st["held"]
        conn.execute(f"UPDATE {TABLE} SET state = 'closing', sl_order_id = NULL, sl_trigger_price = NULL WHERE leg_key = ?", (r["leg_key"],))
        conn.commit()
        res = K.close_market(sym, r["exchange_segment"], qty, r["side"])
        _log(m, conn, r, "confirmed" if res.get("ok") else "failed", side=back, qty=qty, order_id=res.get("order_id"), raw_response=res.get("raw_response"),
             detail=f"reason: {reason}; {res.get('detail') or ''}")
        conn.commit()
        if not res.get("ok"):
            print(f"[FO DIR] ALARM {r['leg_key']} exit refused: {res.get('detail')} - STILL OPEN")
            _protect(m, conn, r, st, "stop put back after a refused exit", None)
            conn.execute(f"UPDATE {TABLE} SET state = 'exit_due' WHERE leg_key = ?", (r["leg_key"],))
            conn.commit()
            return False
        after = K.state(sym, r["side"])
        if after["ok"] and after["held"] <= 0:
            _drop(m, conn, r, reason)
        return True                                                       # still filling: the next pass finds it flat and drops the row


def _surely_flat(m, r, st) -> bool:
    """Flat needs proof: Kotak lists the contract today, or the leg was opened today and its wait is over. A carried leg that is just
    missing from the answer is NOT flat."""
    return st["seen"] or (r["day"] == m.ist_now().strftime("%Y-%m-%d") and time.time() - r["opened_at"] >= FILL_WAIT_S)


def _protect(m, conn, r, st, why, ltp) -> str:
    want = r["stop_price"]
    if r["trail_frac"]:
        best = min(r["best_price"] or r["entry_price"], ltp or 1e18) if r["side"] == "S" else max(r["best_price"] or r["entry_price"], ltp or 0)
        t = best * (1 + r["trail_frac"]) if r["side"] == "S" else best * (1 - r["trail_frac"])
        want = min(want, t) if r["side"] == "S" else max(want, t)
        conn.execute(f"UPDATE {TABLE} SET best_price = ? WHERE leg_key = ?", (best, r["leg_key"]))
    ok, bad = K.stop_ok(r["kind"], r["side"], want, r["tick"], ltp)
    if not ok:
        close_leg(m, conn, r, f"the price is through the stop: {bad}")
        return "stop_passed_exit"
    res = K.ensure_stop(r["kotak_trading_symbol"], r["exchange_segment"], st["held"], r["kind"], r["side"], want, r["tick"], st["stops"])
    if res.get("ok"):
        conn.execute(f"UPDATE {TABLE} SET state = 'open', qty = ?, stop_price = ?, sl_order_id = ?, sl_trigger_price = ?, unprotected_since = NULL WHERE leg_key = ?",
                     (st["held"], want, res["order_id"], res["trigger_price"], r["leg_key"]))
        if res["action"] != "kept":
            _log(m, conn, r, f"sl_{res['action']}", side=K.other(r["side"]), qty=st["held"], order_id=res["order_id"], price_est=res["trigger_price"], detail=f"reason: {why}")
        conn.commit()
        return res["action"]
    since = r["unprotected_since"] or time.time()
    conn.execute(f"UPDATE {TABLE} SET sl_order_id = NULL, sl_trigger_price = NULL, unprotected_since = ? WHERE leg_key = ?", (since, r["leg_key"]))
    _log(m, conn, r, "sl_failed", side=K.other(r["side"]), qty=st["held"], detail=f"reason: {why}; {res.get('detail')}")
    conn.commit()
    if res.get("action") in ("wait", "stop_not_live"):
        return "stop_moving"
    print(f"[FO DIR] ALARM {r['leg_key']} has NO stop: {res.get('detail')}")
    return "sl_failed"


def _in_session(m, r) -> bool:
    return m._fo_segment_open(r["exchange_segment"]) and m.is_nse_trading_day() and not m.kotak_real_orders_closing_session()


def sync(m, conn, leg_key, why="governance pass", fresh=False) -> str:
    """One pass for one leg: Kotak, then the row, then act."""
    with _LOCK:
        got = rows(conn, "leg_key = ?", (leg_key,))
        if not got:
            return "gone"
        r = got[0]
        if not fresh and not _in_session(m, r):
            return "session_closed"
        st = K.state(r["kotak_trading_symbol"], r["side"])
        if not st["ok"]:
            if not r["sl_order_id"] and r["unprotected_since"] and time.time() - r["unprotected_since"] >= NO_STOP_EXIT_S:
                print(f"[FO DIR] ALARM {leg_key}: Kotak unreadable and no stop on record")
            return "kotak_unreadable"
        if st["held"] <= 0:
            if st["held"] < 0:
                print(f"[FO DIR] ALARM {leg_key}: Kotak shows the opposite position ({st['held']})")
                return "opposite_position"
            if r["state"] == "opening" and (time.time() - r["opened_at"] < FILL_WAIT_S):
                return "waiting_for_fill"
            for o in st["opening"]:
                K._kro.cancel_real_order(o["order_id"])
            if st["opening"] or not _surely_flat(m, r, st):
                return "waiting_for_kotak"
            for o in st["stops"]:
                K._kro.cancel_real_order(o["order_id"])
            _drop(m, conn, r, "Kotak shows no open quantity (stop filled, closed at Kotak, or the entry never filled)")
            return "closed_per_kotak"
        if st["avg"] and r["state"] == "opening":
            conn.execute(f"UPDATE {TABLE} SET entry_price = ?, best_price = ? WHERE leg_key = ?", (st["avg"], st["avg"], leg_key))
            r.update(entry_price=st["avg"], best_price=st["avg"])
        if r["state"] == "closing" and (st["closing"] or st["in_flight"]):
            return "closing"
        exit_why = _must_close(m, r)
        if exit_why:
            close_leg(m, conn, r, exit_why)
            return "exit"
        ltp = m._option_ltp(r)
        res = _protect(m, conn, r, st, why, ltp)
        if res == "sl_failed" and (fresh or time.time() - (r["unprotected_since"] or time.time()) >= NO_STOP_EXIT_S):
            close_leg(m, conn, r, "no stop could be placed: out at once (no trade without a stop)")
            return "no_stop_exit"
        return res


def _must_close(m, r):
    import nse_fo_chain
    now = m.ist_now()
    if r["state"] in ("exit_due", "closing"):
        return "exit still owed (the paper trade closed, or an earlier exit did not go through)"
    if r["src"] == "strangle":  # B-2252 (user 2026-12-29): the only sold options kept overnight, out on expiry day
        import fo_strangle_real
        return fo_strangle_real.must_close(m, r)
    if r["src"] == "mday":  # B-2267/8/9: index futures of market_day.py, out with their rule
        import market_day
        return market_day.must_close(m, r)
    if r["src"] == "utbot":  # B-2308: index futures of utbot.py
        import utbot
        return utbot.must_close(m, r)
    if r["src"] == "ratio":  # B-2257 (user 2026-12-29): the same for the ratio spreads
        import fo_ratio_real
        return fo_ratio_real.must_close(m, r)
    if r["src"] == "book":  # B-2367: the option structures of the books, kept overnight
        import fo_book_real
        return fo_book_real.must_close(m, r)
    if r["src"] == "bookfut":  # B-2369: stock futures of the books' candle rules
        import fo_bookfut_real
        return fo_bookfut_real.must_close(m, r)
    if r["src"] == "sale":  # B-2258: and for the weekly option sales
        import fo_optsale_real
        return fo_optsale_real.must_close(m, r)
    if r["kind"] == "option" and (r["day"] < now.strftime("%Y-%m-%d") or now.hour * 60 + now.minute >= m.FNO_V6_REAL_FORCE_EXIT_MIN):
        return "a sold option is never kept overnight"
    if r["kind"] == "future" and r["expiry"] and nse_fo_chain.must_force_close_before_expiry(r["underlying"], r["expiry"]):
        return "future closed before its physical-delivery days (no automatic roll)"
    return None


def sync_all(m, conn, why="governance pass") -> list:
    out = []
    for r in rows(conn):
        try:
            out.append((r["leg_key"], sync(m, conn, r["leg_key"], why)))
        except Exception as e:  # noqa: BLE001 - one leg never stops the others
            out.append((r["leg_key"], f"error: {type(e).__name__}"))
            print(f"[FO DIR] {r['leg_key']} pass failed: {e}")
    return out


def close_for(m, conn, src, src_key, reason) -> int:
    """The paper trade a leg mirrors has closed."""
    n = 0
    for r in rows(conn, "src = ? AND src_key = ?", (src, str(src_key))):
        n += 1
        if not _in_session(m, r):
            conn.execute(f"UPDATE {TABLE} SET state = 'exit_due' WHERE leg_key = ?", (r["leg_key"],))
            conn.commit()
            continue
        close_leg(m, conn, r, reason or "paper trade closed")
    return n


def traded_today(m, conn, leg_key) -> bool:
    """An order of this leg went out today: the paper trade behind it is still open after its stop filled, and must not be entered again
    (the swing retry asks every tick)."""
    return conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? AND day = ? AND status = 'confirmed' LIMIT 1",
                        (leg_key, m.ist_now().strftime("%Y-%m-%d"))).fetchone() is not None


# --------------------------------------------------------------------------------------------- legs at Kotak without a row
def adopt_or_close(m, conn, sym, seg, net, order_rows, in_session) -> dict | None:
    """A position the F&O check found at Kotak without a row in real_fo_positions. None = not ours, the old rules go on.
    tracked: only an alarm when its stop is missing. Not tracked but opened today by this module (its order id is in our own log):
    closed at market. Anything else is not touched."""
    r = rows(conn, "kotak_trading_symbol = ?", (sym,))
    if r:
        return {"tracked": True, "protected": bool(r[0]["sl_order_id"])}
    side = "B" if net > 0 else "S"
    ids = {str(o.get("nOrdNo")) for o in order_rows or [] if isinstance(o, dict) and o.get("trdSym") == sym and o.get("trnsTp") == side
           and str(o.get("ordSt", "")).lower() == "complete"}
    mine = ids and conn.execute(f"SELECT leg_key FROM real_fo_trades WHERE kotak_trading_symbol = ? AND side = ? AND status = 'confirmed' AND leg_key LIKE 'DIR:%' "
                                f"AND order_id IN ({','.join('?' * len(ids))}) LIMIT 1", (sym, side, *ids)).fetchone()
    if not mine:
        return None
    if not in_session:
        return {"tracked": False, "heal": "waiting_for_session"}
    st = K.state(sym, side)
    if not st["ok"] or st["held"] <= 0 or st["closing"]:
        return {"tracked": False, "heal": "skipped_book_flat" if st["ok"] else "kotak_unreadable"}
    for o in st["stops"]:
        K._kro.cancel_real_order(o["order_id"])
    res = K.close_market(sym, seg, st["held"], side)
    m._log_real_fo_attempt(conn, mine[0], K.other(side), "confirmed" if res.get("ok") else "failed", kotak_trading_symbol=sym, qty=st["held"],
                           order_id=res.get("order_id"), raw_response=res.get("raw_response"),
                           detail=f"reason: B-2191 leg of this bot found at Kotak without a record, closed; {res.get('detail') or ''}")
    conn.commit()
    return {"tracked": False, "closed": bool(res.get("ok")), "heal": None if res.get("ok") else "close_failed"}


# -------------------------------------------------------------------------------------------------------- the two real paths
def try_sell_option(m, conn, bought: dict, tag: str, stop_frac: float, why: str) -> str:
    """Called with the contract View 6 is about to buy. Sells the opposite right of the same strike and expiry when fo_choice says so.
    "as_today" = nothing was sent, buy as before."""
    if not m.FO_SELL_OPTION_REAL:
        return "as_today"
    try:
        right = "PE" if bought["right"] == "call" else "CE"
        label = time.strftime("%d-%b-%Y", time.strptime(str(bought["expiry"])[:10], "%Y-%m-%d"))
        c, err = m._fno_v6_real_contract(bought["underlying"], right, label, bought["strike"])
        key = f"DIR:OPT:{bought['underlying']}:{bought['expiry']}:{bought['strike']:g}{right}"
        if c is None:
            m._log_real_fo_attempt(conn, key, "S", "as_today", detail=f"B-2191 buy as today: the opposite contract was not found ({err}); tag={tag}")
            return "as_today"
        if traded_today(m, conn, key):
            return "as_today"
        px = float(c["premium"])
        low = m._win_rate_lot_block(conn, m._fo_seller_tag(tag))  # B-2262
        if low:
            m._log_real_fo_attempt(conn, key, "S", "as_today", kotak_trading_symbol=c["kotak_trading_symbol"], price_est=px, detail=f"{low}; tag={tag}")
            return "as_today"
        d = decide(m, conn, "option", c, "S", px, px * (1 + stop_frac), m._fo_seller_stats(tag))
        if d["choice"] != "sell_option":
            m._log_real_fo_attempt(conn, key, "S", "as_today", kotak_trading_symbol=c["kotak_trading_symbol"], price_est=px, detail=f"B-2191 {d['why']}; tag={tag}")
            return "as_today"
        got = open_leg(m, conn, leg_key=key, kind="option", side="S", src="view6", src_key=bought["src_key"], contract=c, price=px, stop=px * (1 + stop_frac),
                       trail_frac=stop_frac, tag=m._fo_seller_tag(tag), reason=f"B-2191 {d['why']}; {why[:200]}")
        return "as_today" if got == "not_sent" else got
    except Exception as e:  # noqa: BLE001 - before an order went out: open_leg itself never raises past its row
        print(f"[FO DIR] seller path failed for {tag}: {type(e).__name__}: {e}")
        return "error" if rows(conn, "src = 'view6' AND src_key = ?", (str(bought.get("src_key")),)) else "as_today"


def try_future(m, conn, symbol, side, spot, stop, tag, src) -> str:
    """A multi-day share signal (long "B" / short "S") about to be traded: takes one lot of the stock future instead when fo_choice says so."""
    import nse_fo_chain
    if not m.FO_FUTURE_REAL or not m.is_real_fo_trading_enabled():
        return "as_today"
    u = str(symbol).split(".")[0].upper()
    key = f"DIR:FUT:{u}"
    try:
        if u not in nse_fo_chain.STOCK_FO_UNDERLYINGS or not stop or not spot or not m._fo_segment_open("nse_fo") or not m.is_nse_trading_day():
            return "as_today"
        if traded_today(m, conn, key):
            return "already_traded_today"                                 # no shares on top either
        if not m._is_strategy_viable_for_real_money(tag):
            return "as_today"
        c, err = nse_fo_chain.select_nse_future(u)
        if c is None or int(c.get("dte") or 0) < MIN_DAYS_TO_EXPIRY:
            m._log_real_fo_attempt(conn, key, side, "as_today", detail=f"B-2193 shares as today: {err or 'the contract is within %d days of its expiry' % MIN_DAYS_TO_EXPIRY}; tag={tag}")
            return "as_today"
        px = m._option_ltp(c)
        if not px or not 0.9 < px / float(spot) < 1.1:
            m._log_real_fo_attempt(conn, key, side, "as_today", kotak_trading_symbol=c["kotak_trading_symbol"], detail=f"B-2193 shares as today: no usable future price ({px}, share {spot}); tag={tag}")
            return "as_today"
        low = m._win_rate_lot_block(conn, tag)  # B-2262: no whole lot left; the shares are sized by the same win rate
        if low:
            m._log_real_fo_attempt(conn, key, side, "as_today", kotak_trading_symbol=c["kotak_trading_symbol"], price_est=px, detail=f"{low}; tag={tag}")
            return "as_today"
        fut_stop = float(px) * float(stop) / float(spot)                  # the same distance in percent as on the share
        d = decide(m, conn, "future", c, side, float(px), fut_stop, m._fo_future_stats(tag, float(px) * int(c["lot_size"])))
        if d["choice"] != "future":
            m._log_real_fo_attempt(conn, key, side, "as_today", kotak_trading_symbol=c["kotak_trading_symbol"], price_est=px, detail=f"B-2193 {d['why']}; tag={tag}")
            return "as_today"
        got = open_leg(m, conn, leg_key=key, kind="future", side=side, src=src, src_key=symbol, contract=c, price=float(px), stop=fut_stop, tag=tag,
                       reason=f"B-2193 {d['why']}")
        return "as_today" if got == "not_sent" else got
    except Exception as e:  # noqa: BLE001
        print(f"[FO DIR] future path failed for {symbol}: {type(e).__name__}: {e}")
        return "error" if rows(conn, "leg_key = ?", (key,)) else "as_today"


