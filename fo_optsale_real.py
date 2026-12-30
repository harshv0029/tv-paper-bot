"""B-2258 (user 2026-12-29: "whenever the pfnet is greater than 1, irrespective of capital reqwuired, then build it, wire it for real
money"): the REAL side of View 7's weekly option sales (fno_optsale_paper.py): one lot of one sold option.

Orders, fills, the stop at Kotak and restarts are fo_directional.py's (table real_fo_dir_positions, src "sale"). Limits, none of them a
setting here: the F&O real-money switch and ALL TRADING; the View 1 viability definition in force; the planned loss (2x the premium,
slippage, charges) within 1% of half the free Kotak cash and today's loss room; Kotak's margin plus that loss within half the free cash.
The stop rests at Kotak at 3x the premium from the fill on and comes down with the paper trade's. Overnight there is none between 15:30
and 09:15 IST: a gap past it costs more than planned (worst in the backtest: about 10x the premium)."""
from __future__ import annotations

import json

import fno_optsale_paper as P
import fo_choice
import fo_directional as D
import fo_strangle_real as S

SRC = "sale"
FRESH_S = S.FRESH_S
# Backtest of the same settings with the option's own intraday high, 2021 to 28-Dec-2026 (docs/STRATEGY_LEARNINGS.md 2026-12-29): PFnet,
# trades, average hold in trading hours. Raw numbers only: the verdict is taken from the definition in force at each entry.
STATS = {"nifty_call3": (1.36, 308, 16.6), "sensex_call5": (1.75, 150, 27.2), "nifty_put2": (1.42, 308, 11.5)}
KIND = {v["tag"]: v["kind"] for v in P.variants()}


def decide(m, conn, kind, c) -> dict:
    """{"ok", "why"}: every limit with live numbers; anything unknown is a no."""
    import kotak_real_fo_orders as kf

    def no(why):
        return {"ok": False, "why": why}
    ok, slot = S.viable(m, kind, STATS)
    if not ok:
        return no(f"skipped_strategy_not_viable: {slot}")
    lot, p = int(c["lot_size"]), float(c["premium"])
    if lot <= 0 or not p > 0:
        return no("skipped_no_live_price")
    m._refresh_real_capital_cache()
    cash = fo_choice._num(m._real_capital_cache.get("value"))
    if not cash or cash <= 0:
        return no("skipped_kotak_balance_unread")
    usable = cash / fo_choice.TRANCHES
    cap, slip = usable * fo_choice.RISK_PCT / 100.0, fo_choice.SLIPPAGE_PCT["option"] / 100.0
    loss = lot * p * (P.STOP_X - 1 + (1 + P.STOP_X) * slip) + D.charges(m, "option", p, lot)
    if not loss <= cap:
        return no(f"skipped_risk_over_1pct: planned loss Rs{loss:,.0f} on one lot, limit Rs{cap:,.0f}")
    room = m._real_loss_budget(conn)
    left = fo_choice._num(room.get("left_inr")) if room.get("ok") and room.get("real_pnl_today") is not None else None
    if left is None or loss > left:
        return no("skipped_daily_loss_room: " + ("unknown" if left is None else f"planned loss Rs{loss:,.0f}, left today Rs{left:,.0f}"))
    try:
        r = kf.check_margin_affordable(exchange_segment=c["exchange_segment"], instrument_token=c["instrument_token"], transaction_type="S", quantity=lot)
    except Exception as e:  # noqa: BLE001
        r = {"detail": str(e)}
    need = fo_choice._num(r.get("reqd_margin_inr"))
    if not need or need <= 0:
        return no("skipped_kotak_margin_unread")
    if r.get("ok") is not True or need + loss > usable:
        return no(f"skipped_not_enough_money: margin Rs{need:,.0f} + reserve Rs{loss:,.0f}, half the free cash is Rs{usable:,.0f}")
    return {"ok": True, "why": f"margin Rs{need:,.0f}, planned loss Rs{loss:,.0f} of Rs{cap:,.0f} allowed, {slot}, PFnet {STATS[kind][0]}"}


def _log(m, conn, key, status, detail) -> None:
    m._log_real_fo_attempt(conn, f"DIR:SAL:{key}", "S", status, detail=detail)
    conn.commit()


def _enter(m, conn, row, key) -> None:
    lg = json.loads(row["legs"])[0]
    if not m._fo_segment_open(lg["seg"]) or m.kotak_real_orders_closing_session():
        return _log(m, conn, key, "skipped_market_closing", f"no new sale now; tag={row['tag']}")
    c, err = S._contract(m, row["underlying"], lg)
    if c is None:
        return _log(m, conn, key, "skipped_contract", f"{lg['contract']}: {err}; tag={row['tag']}")
    if D.rows(conn, "kotak_trading_symbol = ?", (c["kotak_trading_symbol"],)):
        return _log(m, conn, key, "skipped_same_contract_held", f"another strategy holds this contract; tag={row['tag']}")
    low = m._win_rate_lot_block(conn, row["tag"])  # B-2262: one lot x win rate, rounded down
    if low:
        return _log(m, conn, key, "skipped_win_rate_size_zero", f"{low}; tag={row['tag']}")
    d = decide(m, conn, KIND[row["tag"]], c)
    if not d["ok"]:
        status, _, rest = d["why"].partition(": ")
        return _log(m, conn, key, status, f"{rest or status}; tag={row['tag']}")
    px = float(c["premium"])
    got = D.open_leg(m, conn, leg_key=f"DIR:SAL:{c['kotak_trading_symbol']}", kind="option", side="S", src=SRC, src_key=key, contract=c, price=px,
                     stop=round(P.STOP_X * px, 2), tag=row["tag"], reason=f"B-2258 {d['why']}"[:400])
    _log(m, conn, key, "sale_open" if got == "placed" else "failed", f"{c['kotak_trading_symbol']}: {got}; {d['why']}")


def _follow(m, conn, row, r) -> None:
    if row["status"] != "open":
        return D.close_for(m, conn, SRC, r["src_key"], f"B-2258 paper trade closed: {row['close_reason']}")
    entry, stop = float(json.loads(row["legs"])[0]["entry"]), float(json.loads(row["entry_meta"] or "{}").get("stop") or 0)
    if entry > 0 and 0 < stop < P.STOP_X * entry:                          # the paper stop came down: the same multiple of the real fill
        new = round(stop / entry * float(r["entry_price"]), 2)
        if new < float(r["stop_price"]):
            conn.execute(f"UPDATE {D.TABLE} SET stop_price = ? WHERE leg_key = ?", (new, r["leg_key"]))
            conn.commit()
            D.sync(m, conn, r["leg_key"], "B-2258 the stop comes down")


def tick(m, conn) -> None:
    """One pass inside the F&O tick, after fo_directional's own. Never raises. An open sale is followed whatever the switches say."""
    try:
        if not m._fno_ml_table_ready():
            return
        for r in D.rows(conn, "src = ? AND state NOT IN ('closing', 'opening')", (SRC,)):
            if not D._in_session(m, r):
                continue
            tag, ts, u = r["src_key"].split("|")
            row = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? AND ABS(opened_ts - ?) < 0.01",
                               (tag, u, float(ts))).fetchone()
            if row is None:
                print(f"[FO SALE] ALARM {r['src_key']}: its paper row is missing; the stop at Kotak stays, out on expiry day")
                continue
            _follow(m, conn, row, r)
        now = m.ist_now()
        if not m.is_real_fo_trading_enabled() or not P.ENTRY_FROM_MIN <= now.hour * 60 + now.minute <= P.ENTRY_TO_MIN + 2:
            return
        for row in conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ? AND opened_ts > ? ORDER BY id",
                                (P.STRUCTURE, m.time.time() - FRESH_S)).fetchall():
            key = S._key(row)
            if row["tag"] in KIND and not conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? LIMIT 1", (f"DIR:SAL:{key}",)).fetchone():
                _enter(m, conn, row, key)
    except Exception as e:  # noqa: BLE001
        conn.commit()
        print(f"[FO SALE] pass failed: {type(e).__name__}: {str(e)[:200]}")


def must_close(m, r) -> str | None:
    """fo_directional._must_close for this leg: held overnight, out from 15:10 IST on expiry day."""
    return S.must_close(m, r)
