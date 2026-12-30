"""B-2257 (user 2026-12-29: "whenever the pfnet is greater than 1, irrespective of capital reqwuired, then build it, wire it for real
money"): the REAL side of View 7's ratio spreads (fno_ratio_paper.py): buy 1 lot, sell 1 lot, sell 3 lots.

It follows the paper trade when every limit below holds, as fo_strangle_real.py does for the strangles. Orders, fills, stops at Kotak
and restarts are fo_directional.py's, leg by leg (table real_fo_dir_positions, src "ratio"). Limits, none of them a setting here:
  * the F&O real-money switch and ALL TRADING are on; the View 1 viability definition in force admits the backtest numbers;
  * the planned loss (every leg priced with the index at the break-even now, plus slippage and charges) fits 1% of half the free Kotak
    cash and what is left of today's loss room;
  * Kotak's margin of both sold legs (added, no hedge benefit assumed), the bought premium and that loss fit half the free cash.
Order: the bought leg first, so the sold ones are never without it; out in the opposite order. Every leg has a stop at Kotak from the
fill on: the sold ones at their price with the index at the break-even, the bought one at 10% of its price. The index is also read on
every pass: at the break-even all legs go. A set is never kept with a leg missing.
Overnight there is no stop at Kotak between 15:30 and 09:15 IST: a gap past the break-even costs more than the planned loss."""
from __future__ import annotations

import json
from collections import OrderedDict

import fno_ratio_paper as P
import fo_choice
import fo_directional as D
import fo_strangle_real as S

SRC = "ratio"
FRESH_S = S.FRESH_S
LONG_STOP = 0.10
# Backtest of the same settings on daily index option prices to 28-Dec-2026 (docs/STRATEGY_LEARNINGS.md 2026-12-29): PFnet, trades,
# average hold in trading hours. Raw numbers only: the verdict is taken from the definition in force at each entry.
STATS = {"put3": (2.02, 460, 18.5), "call_nifty3": (1.24, 309, 18.1), "call_sensex4": (1.39, 151, 24.5)}
KIND = {v["tag"]: v["kind"] for v in P.variants()}


def plan(m, legs, px, spot, be) -> dict:
    """Each leg's stop price and what one set loses per unit with the index at the break-even now."""
    t = P.years_left(m.ist_now(), P._s._exp(legs[0]))
    at = [P.price_at(be, spot, float(lg["strike"]), t, p, lg["option_type"]) for lg, p in zip(legs, px)]
    slip = fo_choice.SLIPPAGE_PCT["option"] / 100.0
    loss = sum(lg["side"] * (p - a) + abs(lg["side"]) * (p + a) * slip for lg, p, a in zip(legs, px, at))
    stops = [round(max(px[0] * LONG_STOP, 0.1), 2)] + [round(max(a, p * 1.05), 2) for p, a in zip(px[1:], at[1:])]
    return {"stops": stops, "loss": loss}


def decide(m, conn, kind, legs, contracts, spot, be) -> dict:
    """{"ok", "why", "stops"}: every limit with live numbers; anything unknown is a no."""
    import kotak_real_fo_orders as kf

    def no(why):
        return {"ok": False, "why": why}
    ok, slot = S.viable(m, kind, STATS)
    if not ok:
        return no(f"skipped_strategy_not_viable: {slot}")
    lot = int(contracts[0]["lot_size"])
    if lot <= 0 or any(int(c["lot_size"]) != lot for c in contracts):
        return no("skipped_lot_sizes_differ")
    px = [float(c["premium"]) for c in contracts]
    if not all(p > 0 for p in px) or not spot > 0 or P.reached(legs, be, spot):
        return no("skipped_no_live_price")
    pl = plan(m, legs, px, spot, be)
    m._refresh_real_capital_cache()
    cash = fo_choice._num(m._real_capital_cache.get("value"))
    if not cash or cash <= 0:
        return no("skipped_kotak_balance_unread")
    usable, cap = cash / fo_choice.TRANCHES, cash / fo_choice.TRANCHES * fo_choice.RISK_PCT / 100.0
    loss = lot * pl["loss"] + sum(D.charges(m, "option", p, lot * abs(lg["side"])) for p, lg in zip(px, legs))
    if not 0 < loss <= cap:
        return no(f"skipped_risk_over_1pct: planned loss Rs{loss:,.0f} on one set, limit Rs{cap:,.0f}")
    room = m._real_loss_budget(conn)
    left = fo_choice._num(room.get("left_inr")) if room.get("ok") and room.get("real_pnl_today") is not None else None
    if left is None or loss > left:
        return no("skipped_daily_loss_room: " + ("unknown" if left is None else f"planned loss Rs{loss:,.0f}, left today Rs{left:,.0f}"))
    need = px[0] * lot
    for c, lg in list(zip(contracts, legs))[1:]:
        try:
            r = kf.check_margin_affordable(exchange_segment=c["exchange_segment"], instrument_token=c["instrument_token"], transaction_type="S",
                                           quantity=lot * abs(lg["side"]))
        except Exception as e:  # noqa: BLE001
            r = {"detail": str(e)}
        one = fo_choice._num(r.get("reqd_margin_inr"))
        if not one or one <= 0:
            return no("skipped_kotak_margin_unread")
        if r.get("ok") is not True:
            return no(f"skipped_not_enough_money: Kotak refused the margin of Rs{one:,.0f} for {abs(lg['side'])} sold lots")
        need += one
    if need + loss > usable:
        return no(f"skipped_not_enough_money: margin Rs{need:,.0f} + reserve Rs{loss:,.0f}, half the free cash is Rs{usable:,.0f}")
    return {"ok": True, "stops": pl["stops"],
            "why": f"margin Rs{need:,.0f}, planned loss Rs{loss:,.0f} of Rs{cap:,.0f} allowed, {slot}, PFnet {STATS[kind][0]}"}


# --------------------------------------------------------------------------------------------------------------- following
def _legs(conn, key):
    return D.rows(conn, "src = ? AND src_key = ?", (SRC, key))


def _log(m, conn, key, status, detail) -> None:
    m._log_real_fo_attempt(conn, f"DIR:RAT:{key}", "S", status, detail=detail)
    conn.commit()


def _close_all(m, conn, key, why) -> None:
    """The sold legs first; the bought one only once they are out."""
    for side in ("S", "B"):
        for r in [r for r in _legs(conn, key) if r["side"] == side]:
            if D._in_session(m, r):
                D.close_leg(m, conn, r, f"B-2257 {why}")
            else:
                conn.execute(f"UPDATE {D.TABLE} SET state = 'exit_due' WHERE leg_key = ?", (r["leg_key"],))
                conn.commit()
        if any(r["side"] == "S" for r in _legs(conn, key)):
            return


def _spot(m, u) -> float:
    return P._s._num((m._fno_kotak_spot(u) or (None,))[0])


def _enter(m, conn, row, key) -> None:
    legs, kind = json.loads(row["legs"]), KIND[row["tag"]]
    if len(legs) != 3 or not all(m._fo_segment_open(lg["seg"]) for lg in legs) or m.kotak_real_orders_closing_session():
        return _log(m, conn, key, "skipped_market_closing", f"no new ratio spread now; tag={row['tag']}")
    cs = []
    for lg in legs:
        c, err = S._contract(m, row["underlying"], lg)
        if c is None:
            return _log(m, conn, key, "skipped_contract", f"{lg['contract']}: {err}; tag={row['tag']}")
        cs.append(c)
    if any(D.rows(conn, "kotak_trading_symbol = ?", (c["kotak_trading_symbol"],)) for c in cs):
        return _log(m, conn, key, "skipped_same_contract_held", f"another strategy holds one of these contracts; tag={row['tag']}")
    low = m._win_rate_lot_block(conn, row["tag"])  # B-2262: one lot x win rate, rounded down
    if low:
        return _log(m, conn, key, "skipped_win_rate_size_zero", f"{low}; tag={row['tag']}")
    be = json.loads(row["entry_meta"] or "{}").get("breakeven")
    d = decide(m, conn, kind, legs, cs, _spot(m, row["underlying"]), be)
    if not d["ok"]:
        status, _, rest = d["why"].partition(": ")
        return _log(m, conn, key, status, f"{rest or status}; tag={row['tag']}")
    for i, (c, lg, stop) in enumerate(zip(cs, legs, d["stops"])):
        n = abs(lg["side"])
        got = D.open_leg(m, conn, leg_key=f"DIR:RAT:{c['kotak_trading_symbol']}", kind="option", side="B" if lg["side"] > 0 else "S", src=SRC,
                         src_key=key, contract=dict(c, lot_size=int(c["lot_size"]) * n), price=float(c["premium"]), stop=stop, tag=row["tag"],
                         reason=f"B-2257 {d['why']}"[:400])
        if got != "placed":
            _log(m, conn, key, "failed", f"leg {i + 1} of 3: {got}; the set is not kept; tag={row['tag']}")
            return _close_all(m, conn, key, f"a leg was not opened ({got})")
    _log(m, conn, key, "ratio_open", f"bought 1 {cs[0]['kotak_trading_symbol']}, sold 1 {cs[1]['kotak_trading_symbol']} and 3 "
                                     f"{cs[2]['kotak_trading_symbol']}; out if the index reaches {be}; {d['why']}")


def _follow(m, conn, row, key, real) -> None:
    if any(r["state"] in ("closing", "opening") for r in real):
        return None                                                       # fo_directional finishes it first
    if row["status"] != "open":
        return _close_all(m, conn, key, f"paper trade closed: {row['close_reason']}")
    if len(real) != 3 or any(r["state"] == "exit_due" for r in real):
        return _close_all(m, conn, key, "a leg is closed at Kotak (its stop filled) or leaving; the set is never kept in part")
    if P.reached(json.loads(row["legs"]), json.loads(row["entry_meta"] or "{}").get("breakeven"), _spot(m, row["underlying"])):
        return _close_all(m, conn, key, "the index is at the break-even")


def tick(m, conn) -> None:
    """One pass inside the F&O tick, after fo_directional's own. Never raises. Open sets are followed whatever the switches say."""
    try:
        if not m._fno_ml_table_ready():
            return
        for key in OrderedDict.fromkeys(r["src_key"] for r in D.rows(conn, "src = ?", (SRC,))):
            tag, ts, u = key.split("|")
            row = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? AND ABS(opened_ts - ?) < 0.01",
                               (tag, u, float(ts))).fetchone()
            real = _legs(conn, key)
            if not D._in_session(m, real[0]):
                continue
            if row is None:
                print(f"[FO RATIO] ALARM {key}: its paper row is missing; the stops at Kotak stay, out on expiry day")
                continue
            _follow(m, conn, row, key, real)
        now = m.ist_now()
        if not m.is_real_fo_trading_enabled() or not P.ENTRY_FROM_MIN <= now.hour * 60 + now.minute <= P.ENTRY_TO_MIN + 2:
            return
        for row in conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ? AND opened_ts > ? ORDER BY id",
                                (P.STRUCTURE, m.time.time() - FRESH_S)).fetchall():
            key = S._key(row)
            if row["tag"] in KIND and not conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? LIMIT 1", (f"DIR:RAT:{key}",)).fetchone():
                _enter(m, conn, row, key)
    except Exception as e:  # noqa: BLE001
        conn.commit()
        print(f"[FO RATIO] pass failed: {type(e).__name__}: {str(e)[:200]}")


def must_close(m, r) -> str | None:
    """fo_directional._must_close for these legs: held overnight, out from 15:10 IST on expiry day."""
    return S.must_close(m, r)
