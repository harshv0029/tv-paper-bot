"""B-2252 (user 2026-12-29: "if pfnet is more than 1 on weightage average value then wire it for real money execution after risk
factoring", "deploy for real money", "keep it wired for real money"): the REAL side of the sold strangles with the 3x adjustment.

It follows View 7's paper strangles (fno_strangle_paper.py): one lot of the same two contracts when every limit below holds, the same
adjustment, the same exit. Orders, fills, stops at Kotak and restarts are fo_directional.py's, leg by leg (table real_fo_dir_positions,
src "strangle"). Limits, none of them a setting of this file:
  * the F&O real-money switch and ALL TRADING are on;
  * the strategy passes the View 1 viability definition in force, on its own backtest numbers;
  * the planned loss (2x the premium, slippage and charges) fits 1% of half the free Kotak cash, and what is left of today's loss room;
  * Kotak's margin for BOTH legs (added, no hedge benefit assumed) plus that loss fits half the free cash;
  * a stop order rests at Kotak for each leg from the fill on; a leg without a stop is closed at once.
B-2259 (2026-12-30): the same for the stock strangles of fno_stkstrangle_paper.py, out 4 sessions before expiry.
A strangle is never left with one leg: if a leg is refused, stopped or closed, the other one is closed too.
Overnight: held to expiry, so there is no stop at Kotak between 15:30 and 09:15 IST; the stops are placed again at 09:15."""
from __future__ import annotations

import datetime as dt
import json

import fno_stkstrangle_paper as SP
import fno_strangle_paper as P
import fo_choice
import fo_directional as D

SRC = "strangle"
FRESH_S = 12 * 60            # a paper entry older than this is not followed (bot restarted, switch turned on later)
# Backtest of the same settings on daily index option prices, 2021 to Dec-2026 (docs/STRATEGY_LEARNINGS.md 2026-12-29): PFnet, trades,
# average hold in trading hours (6.25 a day). Raw numbers only: the verdict is taken from the definition in force at each entry.
STATS = {"weekly": (1.38, 877, 28.1), "monthly10": (1.90, 230, 60.0), "wcall_mput": (1.41, 586, 28.8), "weekly_monthly": (1.48, 1107, 34.7),
         SP.KIND: (1.59, 3144, 36.0)}  # B-2259: the 60 most traded stocks (docs/backtest_data/stkstrangle_replay_run_20261230.json)
KIND = {v["tag"]: v["kind"] for v in P.variants() + SP.variants()}
STOCK_TAGS = frozenset(v["tag"] for v in SP.variants())
WINDOW = {P.STRUCTURE: (P.ENTRY_FROM_MIN, P.ENTRY_TO_MIN + 2), SP.STRUCTURE: (SP.ENTRY_FROM_MIN, SP.ENTRY_TO_MIN + 2)}


def viable(m, kind, stats=None) -> tuple:
    pf, n, hold = (stats or STATS)[kind]
    from contextlib import closing
    with closing(m.get_db()) as c:
        if not m.is_trading_enabled(c):
            return False, "switch_off"
        row = c.execute("SELECT label, names FROM strategy_viable_stack ORDER BY id DESC LIMIT 1").fetchone()
    for i, s in enumerate(m._stack_slots(row[0], row[1]) if row else [], 1):
        k = s.get("criteria")
        if s.get("enabled") and k and k["pf_min"] <= pf <= k["pf_max"] and n >= k["min_trades"] and (k["max_hold_hrs"] is None or hold <= k["max_hold_hrs"]):
            return True, f"slot {i}"
    return False, "no enabled View 1 slot admits it"


def leg_stop(entry, others_entry, budget) -> float:
    """The price of this leg at which the strangle has lost `budget`, the other leg then being worth nothing."""
    return round(entry + others_entry + budget, 2)


def decide(m, conn, kind, legs, contracts) -> dict:
    """{"ok", "why"}: every limit with live numbers; anything unknown is a no."""
    import kotak_real_fo_orders as kf

    def no(why):
        return {"ok": False, "why": why}
    ok, slot = viable(m, kind)
    if not ok:
        return no(f"skipped_strategy_not_viable: {slot}")
    qty = int(contracts[0]["lot_size"])
    if qty <= 0 or int(contracts[1]["lot_size"]) != qty:
        return no("skipped_lot_sizes_differ")
    px = [float(c["premium"]) for c in contracts]
    credit = sum(px)
    m._refresh_real_capital_cache()
    cash = fo_choice._num(m._real_capital_cache.get("value"))
    if not cash or cash <= 0:
        return no("skipped_kotak_balance_unread")
    usable = cash / fo_choice.TRANCHES
    slip = fo_choice.SLIPPAGE_PCT["option"] / 100.0
    loss = qty * (P.STOP_X_CREDIT * credit + (2 * credit + P.STOP_X_CREDIT * credit) * slip) + sum(D.charges(m, "option", p, qty) for p in px)
    cap = usable * fo_choice.RISK_PCT / 100.0
    if not loss <= cap:
        return no(f"skipped_risk_over_1pct: planned loss Rs{loss:,.0f} on one lot, limit Rs{cap:,.0f}")
    room = m._real_loss_budget(conn)
    left = fo_choice._num(room.get("left_inr")) if room.get("ok") and room.get("real_pnl_today") is not None else None
    if left is None or loss > left:
        return no("skipped_daily_loss_room: " + ("unknown" if left is None else f"planned loss Rs{loss:,.0f}, left today Rs{left:,.0f}"))
    need = 0.0
    for c in contracts:
        try:
            r = kf.check_margin_affordable(exchange_segment=c["exchange_segment"], instrument_token=c["instrument_token"], transaction_type="S", quantity=qty)
        except Exception as e:  # noqa: BLE001
            r = {"detail": str(e)}
        one = fo_choice._num(r.get("reqd_margin_inr"))
        if not one or one <= 0:
            return no("skipped_kotak_margin_unread")
        if r.get("ok") is not True:
            return no(f"skipped_not_enough_money: Kotak refused the margin of Rs{one:,.0f} for one leg")
        need += one
    if need + loss > usable:
        return no(f"skipped_not_enough_money: margin Rs{need:,.0f} + reserve Rs{loss:,.0f}, half the free cash is Rs{usable:,.0f}")
    return {"ok": True, "why": f"margin Rs{need:,.0f}, planned loss Rs{loss:,.0f} of Rs{cap:,.0f} allowed, {slot}, PFnet {STATS[kind][0]}"}


# --------------------------------------------------------------------------------------------------------------- following
def _key(row) -> str:
    return f"{row['tag']}|{float(row['opened_ts']):.3f}|{row['underlying']}"


def _legs(conn, key):
    return D.rows(conn, "src = ? AND src_key = ?", (SRC, key))


def _contract(m, u, lg):
    c, err = m._fno_v6_real_contract(u, lg["option_type"], lg["expiry"], lg["strike"])
    if c is not None and str(c["instrument_token"]) != str(lg["token"]):
        return None, "contract token differs from the paper leg"
    return c, err


def _open(m, conn, key, tag, c, stop, why) -> str:
    return D.open_leg(m, conn, leg_key=f"DIR:STR:{c['kotak_trading_symbol']}", kind="option", side="S", src=SRC, src_key=key, contract=c,
                      price=float(c["premium"]), stop=stop, tag=tag, reason=f"B-2252 {why}"[:400])


def _close_all(m, conn, key, why) -> None:
    D.close_for(m, conn, SRC, key, f"B-2252 {why}")


def _log(m, conn, key, status, detail) -> None:
    m._log_real_fo_attempt(conn, f"DIR:STR:{key}", "S", status, detail=detail)
    conn.commit()


def _enter(m, conn, row, key) -> None:
    legs, kind = P.live_legs(json.loads(row["legs"])), KIND[row["tag"]]
    if len(legs) != 2 or not all(m._fo_segment_open(lg["seg"]) for lg in legs) or m.kotak_real_orders_closing_session():
        return _log(m, conn, key, "skipped_market_closing", f"no new strangle now; tag={row['tag']}")
    cs = []
    for lg in legs:
        c, err = _contract(m, row["underlying"], lg)
        if c is None:
            return _log(m, conn, key, "skipped_contract", f"{lg['contract']}: {err}; tag={row['tag']}")
        cs.append(c)
    if any(D.rows(conn, "kotak_trading_symbol = ?", (c["kotak_trading_symbol"],)) for c in cs):
        return _log(m, conn, key, "skipped_same_contract_held", f"another strangle holds one of these contracts; tag={row['tag']}")
    low = m._win_rate_lot_block(conn, row["tag"])  # B-2262: one lot x win rate, rounded down
    if low:
        return _log(m, conn, key, "skipped_win_rate_size_zero", f"{low}; tag={row['tag']}")
    d = decide(m, conn, kind, legs, cs)
    if not d["ok"]:
        status, _, rest = d["why"].partition(": ")
        return _log(m, conn, key, status, f"{rest or status}; tag={row['tag']}")
    px = [float(c["premium"]) for c in cs]
    budget = P.STOP_X_CREDIT * sum(px)
    for i, c in enumerate(cs):
        got = _open(m, conn, key, row["tag"], c, leg_stop(px[i], px[1 - i], budget), d["why"])
        if got != "placed":
            _log(m, conn, key, "failed", f"leg {i + 1} of 2: {got}; the strangle is not kept; tag={row['tag']}")
            return _close_all(m, conn, key, f"the other leg was not opened ({got})")
    _log(m, conn, key, "strangle_open", f"{cs[0]['kotak_trading_symbol']} and {cs[1]['kotak_trading_symbol']}, one lot; {d['why']}")


def _follow(m, conn, row, key, real) -> None:
    if row["status"] != "open":
        return _close_all(m, conn, key, f"paper strangle closed: {row['close_reason']}")
    if any(r["state"] in ("exit_due", "closing", "opening") for r in real):
        return None                                                       # fo_directional finishes it first
    all_legs = json.loads(row["legs"])
    want = {str(lg["token"]): lg for lg in P.live_legs(all_legs)}
    have = {r["instrument_token"]: r for r in real}
    if len(have) == 1 and set(have) <= set(want):
        return _close_all(m, conn, key, "the other leg is closed at Kotak (its stop filled); one leg is never kept alone")
    gone, new = [r for t, r in have.items() if t not in want], [lg for t, lg in want.items() if t not in have]
    if not gone and not new:
        return None
    if len(gone) != 1 or len(new) != 1 or len(have) != 2:
        return _close_all(m, conn, key, "the legs no longer match the paper strangle")
    old, keep = gone[0], next(r for r in real if r["instrument_token"] != gone[0]["instrument_token"])
    c, err = _contract(m, row["underlying"], new[0])
    if c is None:
        return _close_all(m, conn, key, f"adjustment not possible: {err}")
    ltp = m._option_ltp(old) or float(all_legs[0]["last"])
    if not D.close_leg(m, conn, old, "B-2252 3x adjustment: the cheap leg is booked"):
        return None                                                       # tried again; nothing is sold before it is out
    credit = float(json.loads(row["entry_meta"] or "{}").get("credit") or 0)
    budget = P.STOP_X_CREDIT * credit + (old["entry_price"] - ltp)        # what may still be lost, the booked profit included
    px = float(c["premium"])
    got = _open(m, conn, key, row["tag"], c, leg_stop(px, keep["entry_price"], budget), "3x adjustment: sold at the expensive leg's premium")
    if got != "placed":
        return _close_all(m, conn, key, f"the new leg was not opened ({got})")
    stop = min(keep["stop_price"], leg_stop(keep["entry_price"], px, budget))
    conn.execute(f"UPDATE {D.TABLE} SET stop_price = ? WHERE leg_key = ?", (stop, keep["leg_key"]))
    conn.commit()
    _log(m, conn, key, "strangle_adjusted", f"booked {old['kotak_trading_symbol']}, sold {c['kotak_trading_symbol']}")


def tick(m, conn) -> None:
    """One pass inside the F&O tick, after fo_directional's own. Never raises. Open strangles are followed whatever the switches say."""
    try:
        if not m._fno_ml_table_ready():
            return
        now = m.ist_now()
        now_ts = m.time.time()
        for key in {r["src_key"] for r in D.rows(conn, "src = ?", (SRC,))}:
            tag, ts, u = key.split("|")
            row = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? AND ABS(opened_ts - ?) < 0.01",
                               (tag, u, float(ts))).fetchone()
            real = _legs(conn, key)
            if not D._in_session(m, real[0]):
                continue
            if row is None:
                print(f"[FO STRANGLE] ALARM {key}: its paper row is missing; the stops at Kotak stay, out on expiry day")
                continue
            _follow(m, conn, row, key, real)
        mins = now.hour * 60 + now.minute
        due = [k for k, (a, b) in WINDOW.items() if a <= mins <= b]
        if not due or not m.is_real_fo_trading_enabled():
            return
        for row in conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure IN (?, ?) AND opened_ts > ? ORDER BY id",
                                (due[0], due[-1], now_ts - FRESH_S)).fetchall():
            key = _key(row)
            if row["tag"] in KIND and not conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? LIMIT 1", (f"DIR:STR:{key}",)).fetchone():
                _enter(m, conn, row, key)
    except Exception as e:  # noqa: BLE001
        conn.commit()
        print(f"[FO STRANGLE] pass failed: {type(e).__name__}: {str(e)[:200]}")


def must_close(m, r) -> str | None:
    """fo_directional._must_close for these legs: held overnight, out from 15:10 IST on expiry day (a stock: 4 sessions before it)."""
    now = m.ist_now()
    if not r["expiry"]:
        return "expiry unknown"
    e = dt.date.fromisoformat(str(r["expiry"])[:10])
    if r["strategy_tag"] in STOCK_TAGS:
        return "4 sessions before expiry, ahead of the physical-delivery days" if SP.leave_now(m, now.date(), e, now.hour * 60 + now.minute) else None
    if now.date() > e or (now.date() == e and now.hour * 60 + now.minute >= P.EXIT_MIN):
        return "expiry day 15:10 IST"
    return None
