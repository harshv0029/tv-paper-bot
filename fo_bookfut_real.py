"""B-2369 (user 2027-01-02: "if pfnet greater than 1 then it must be wired for respective category too"): the REAL side of the six book candle rules
of View 8 (oi_washout.py: BOOK_TAGS), one lot of the stock future, buy or sell. It follows the paper trade, as fo_book_real.py does for View 7.

Orders, fills, the stop at Kotak and restarts are fo_directional.py's (table real_fo_dir_positions, src "bookfut"). Limits: F&O switch and ALL TRADING on,
the View 1 viability definition in force, loss at the stop inside 1% of half the free Kotak cash and today's loss room, Kotak's margin plus a reserve
inside half the free cash, the win-rate size rule, one future a stock. main.FO_FUTURE_REAL (B-2193, a future instead of any share signal) stays off: it
is another question. The stop rests at Kotak at the rule's distance from the fill on; target and session count close it with the paper trade. Never
rolled: a 20-session rule takes the month that outlives it, and every future is out before its physical-delivery days (B-2193)."""
from __future__ import annotations

import datetime as dt
import json
import math

import fo_directional as D
import oi_washout as W

SRC = "bookfut"
TAGS = W.BOOK_TAGS
FRESH_S = 12 * 60            # a paper entry older than this is not followed
LONG_HOLD = 20               # from this many sessions on the contract has to outlive the hold


def _key(row) -> str:
    return f"{row['tag']}|{row['symbol']}|{int(float(row['src_entry_ts']))}"


def _log(m, conn, key, side, status, detail, sym=None, px=None) -> None:
    m._log_real_fo_attempt(conn, f"DIR:BFU:{key}", side, status, kotak_trading_symbol=sym, price_est=px, detail=f"{detail}; strategy_tag={key.split('|')[0]}")
    conn.commit()


def contract_for(m, u, rule):
    """The nearest month that is not about to be closed for delivery, and for the long rules the one that outlives the hold."""
    import nse_fo_chain
    days = D.MIN_DAYS_TO_EXPIRY + (math.ceil(rule["hold"] * 7 / 5) if rule["hold"] >= LONG_HOLD and rule["atr_k"] >= 1 else 0)
    return nse_fo_chain.select_nse_future(u, not_before=(m.ist_now().date() + dt.timedelta(days=days)).isoformat())


def _enter(m, conn, row, key) -> None:
    rule, u, tag = W.RULES[row["tag"]], row["symbol"], row["tag"]
    sd = rule.get("side", 1)
    side = "B" if sd > 0 else "S"
    if not m._switch_allows_entries(conn):
        return _log(m, conn, key, side, "skipped_switch_off", "ALL TRADING switch is off")
    if not m._fo_segment_open("nse_fo") or not m.is_nse_trading_day() or m.kotak_real_orders_closing_session():
        return _log(m, conn, key, side, "skipped_market_closing", "no new future now")
    ok, why = m._viability_verdict(tag)
    if not ok:
        return _log(m, conn, key, side, "skipped_strategy_not_viable", why)
    if D.held_symbol(conn, u):
        return _log(m, conn, key, side, "skipped_same_contract_held", f"a future or sold option on {u} is already open")
    c, err = contract_for(m, u, rule)
    px = m._option_ltp(c) if c else None
    if not px or not 0.9 < float(px) / float(row["fut_entry"]) < 1.1:
        return _log(m, conn, key, side, "skipped_no_contract", f"stock future: {err or f'no usable price ({px})'}")
    px, sym = float(px), c["kotak_trading_symbol"]
    low = m._win_rate_lot_block(conn, tag)                                # B-2262
    if low:
        return _log(m, conn, key, side, "skipped_win_rate_size_zero", low, sym, px)
    risk = float(json.loads(row["state"] or "{}").get("risk") or 0)
    if not risk > 0:
        return _log(m, conn, key, side, "skipped_no_stop", "the paper trade has no stop", sym, px)
    stop = px - sd * risk * px / float(row["fut_entry"])
    d = m._registry_entry(tag)
    v = D.decide(m, conn, "future", c, side, px, stop, {"pfnet": d.metrics.pfnet, "trades": d.metrics.n_trades, "viable": ok, "why": why})
    if v["choice"] != "future":
        return _log(m, conn, key, side, "skipped_future_limits", str(v["why"]).replace("as today (shares): ", ""), sym, px)
    got = D.open_leg(m, conn, leg_key=f"DIR:BFU:{sym}", kind="future", side=side, src=SRC, src_key=key, contract=c, price=px, stop=stop, tag=tag,
                     reason=f"B-2369 {row['open_reason']}; {v['why']}"[:400])
    _log(m, conn, key, side, "bookfut_open" if got == "placed" else "failed", f"{sym}: {got}", sym, px)


def tick(m, conn) -> None:
    """One pass inside the F&O tick, after fo_directional's own. Never raises. An open future is followed whatever the switches say."""
    try:
        if not m._fno_fut_table_ready():
            return
        find = f"SELECT * FROM {m._FNO_FUT_TABLE} WHERE tag = ? AND symbol = ? AND CAST(src_entry_ts AS INTEGER) = ? ORDER BY id DESC LIMIT 1"
        for r in D.rows(conn, "src = ?", (SRC,)):
            tag, u, ts = r["src_key"].split("|")
            row = conn.execute(find, (tag, u, int(ts))).fetchone()
            if row is None:
                print(f"[FO BOOKFUT] ALARM {r['src_key']}: its paper row is missing; the stop at Kotak stays, out before delivery")
            elif row["status"] != "open" and r["state"] not in ("closing", "opening"):
                D.close_for(m, conn, SRC, r["src_key"], f"B-2369 paper trade closed: {row['close_reason']}")
        if not m.is_real_fo_trading_enabled():
            return
        q = ",".join("?" * len(TAGS))
        for row in conn.execute(f"SELECT * FROM {m._FNO_FUT_TABLE} WHERE status = 'open' AND tag IN ({q}) AND opened_ts > ? ORDER BY id",
                                (*TAGS, m.time.time() - FRESH_S)).fetchall():
            key = _key(row)
            if not conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? LIMIT 1", (f"DIR:BFU:{key}",)).fetchone():
                _enter(m, conn, row, key)
    except Exception as e:  # noqa: BLE001
        conn.commit()
        print(f"[FO BOOKFUT] pass failed: {type(e).__name__}: {str(e)[:200]}")


def must_close(m, r) -> str | None:
    """fo_directional._must_close: before the physical-delivery days, or once it has been held longer than its rule allows."""
    import nse_fo_chain
    if r["expiry"] and nse_fo_chain.must_force_close_before_expiry(r["underlying"], r["expiry"]):
        return "future closed before its physical-delivery days (no automatic roll)"
    rule = W.RULES.get(r["strategy_tag"])
    if rule is None:
        return "its rule no longer exists"
    held = W.held_days(m, r["day"], m.ist_now().date())
    return f"held {held} sessions, its rule ends after {rule['hold']}" if held > rule["hold"] else None
