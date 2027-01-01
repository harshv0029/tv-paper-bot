"""B-2367 (user 2027-01-02: "if pfnet greater than 1 then it must be wired for respective category too. with diligent dry run steps"): the REAL side of
View 7's book option structures (fno_book_paper.py), one lot a set, following the paper trade as fo_ratio_real.py does for the ratio spreads.
Orders, fills, stops at Kotak and restarts are fo_directional.py's, leg by leg (table real_fo_dir_positions, src "book").

The real set has a stop the paper one does not always have: its loss never waits for the 15:00 check. The budget is the cell's own stop share of the
base, or the whole base where the book names no stop. levels() finds the index level on each side at which the set has lost it; every sold leg and every
future rests its stop at Kotak at its price there, a bought option at 10 paise (it normally loses its value to time;
a stop nearer to its price would end a quiet, winning set early). On every pass the set's own loss is read too: at the budget on
two passes running all legs go. Replayed so on 2021-2026 (STATS; docs/research/books_17_25/realrep.py): 1.09 to 2.08, every cell above 1.
Limits, none of them a setting here: F&O switch and ALL TRADING on; View 1's definition admits the numbers below; the budget with slippage and charges
fits 1% of half the free Kotak cash and today's loss room; Kotak's margin of every sold leg and future (added, no hedge benefit assumed), the bought
premium and that loss fit half the free cash; the win-rate size rule.
Order: bought options, futures, then what is sold; out the other way round. A set is never kept with a leg missing. Gallacher's future (hedge cells) is
taken and dropped with the paper one and its margin is asked for before the set is opened; if it cannot be taken, the set goes.
Overnight there is no stop at Kotak between 15:30 and 09:15 IST: a gap costs more than the budget."""
from __future__ import annotations

import datetime as dt
import json
import time
from collections import OrderedDict

import fno_book_paper as B
import fno_ratio_paper as P
import fo_choice
import fo_directional as D
import fo_strangle_real as S

SRC = "book"
FRESH_S = S.FRESH_S
LONG_STOP = 0.10             # rupees: a bought option loses at most its premium, and losing it to time is part of the plan, so its stop is the last tick
FUT_STOP_MAX = 0.09          # a future's stop is never further than this: the exchange refuses a trigger outside its 10% band
TWICE_S = 15                 # the loss must still be there this much later
STATS = {   # cell -> PFnet, trades, average hold in trading hours, with the intraday stop (b2367_books_real_20270102.json)
    "putladder30": (1.25, 254, 58.6), "putladder15": (1.43, 272, 41.1), "putladder4": (1.23, 949, 23.8), "put1x2_30": (1.87, 169, 115.6),
    "put1x2_15": (1.09, 316, 50.3), "revironfly15": (1.22, 358, 58.9), "strangle30": (1.15, 178, 60.7), "hedstrangle4": (1.51, 1096, 20.4),
    "hedstrangle30": (1.26, 134, 97.3), "hedstraddle30": (1.1, 211, 109.5), "collar30": (1.46, 372, 53.2), "covcall30": (1.17, 435, 42.3),
    "put15pop": (2.08, 212, 31.2), "put05_15pop": (1.89, 218, 28.6), "put15up": (1.29, 242, 51.0), "put30": (1.21, 257, 58.9),
    "put4dip": (1.71, 258, 16.8), "jade15pop": (2.08, 199, 30.8), "jade30": (1.21, 233, 60.1), "jade4dip": (1.51, 224, 21.2),
    "covcallitm15": (1.65, 255, 50.0), "covcallitm4": (1.91, 213, 21.2), "covcallitm30": (1.62, 174, 110.5), "callspreadput30": (1.24, 285, 58.5),
    "callratioput4": (1.34, 1186, 18.7), "futput30": (1.4, 313, 60.4), "riskrev4": (1.23, 258, 18.1)}
VAR = {v["tag"]: v for v in B.variants()}
KIND = {t: v["kind"] for t, v in VAR.items()}
_OVER = {}                   # set -> when its loss was first seen at the budget

STEP, FAR = 0.001, 0.30      # the index levels are looked for in steps of 0.1%, up to 30% away


def vols(legs, px, spot, t) -> list:
    """Each option's volatility behind its price now (None for a future)."""
    out = []
    for lg, p in zip(legs, px):
        if lg["option_type"] == "FUT":
            out.append(None)
            continue
        lo, hi = 0.02, 3.0
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if P.bs(spot, float(lg["strike"]), t, mid, lg["option_type"]) > p else (mid, hi)
        out.append(hi)
    return out


def leg_at(lg, p, v, spot, t, x) -> float:
    """This leg's price with the index at x now; a future moves with the index."""
    return p * x / spot if v is None else P.bs(x, float(lg["strike"]), t, v, lg["option_type"])


def loss_at(legs, px, vs, spot, t, x) -> float:
    """What the set loses per unit if the index goes to x now, against the prices px."""
    return sum(lg["side"] * (p - leg_at(lg, p, v, spot, t, x)) for lg, p, v in zip(legs, px, vs))


def levels(legs, px, spot, t, budget) -> dict:
    """{"lo", "hi", "worst"}: the nearest index level below and above at which the set loses `budget` a unit (None = not within 30%), and the
    largest loss up to the budget, from a move now or from time: a bought set loses while the index stands still."""
    vs, out, worst = vols(legs, px, spot, t), {}, 0.0
    for name, d in (("lo", -1), ("hi", 1)):
        out[name] = None
        for i in range(1, int(FAR / STEP) + 1):
            x = spot * (1 + d * i * STEP)
            q = loss_at(legs, px, vs, spot, t, x)
            worst = max(worst, min(q, budget))
            if q >= budget:
                out[name] = round(x, 2)
                break
    for i in range(-int(FAR / STEP), int(FAR / STEP) + 1, 2):
        x = spot * (1 + i * STEP)
        end = sum(lg["side"] * (p - (p * x / spot if v is None else max(x - float(lg["strike"]), 0.0) if lg["option_type"] == "CE" else max(float(lg["strike"]) - x, 0.0)))
                  for lg, p, v in zip(legs, px, vs))
        worst = max(worst, min(end, budget))
    return dict(out, worst=worst, vols=vs)


def budget_of(var, meta) -> float:
    return float(var.get("sl") or 1.0) * float(meta["base"])


def leg_stops(legs, px, spot, t, lv) -> list:
    """Where each leg's own stop rests: a sold option and a future at their price with the index at the level that hurts them."""
    out = []
    for lg, p, v in zip(legs, px, lv["vols"]):
        up = lg["side"] > 0
        if lg["option_type"] != "FUT" and up:
            out.append(LONG_STOP)
            continue
        down = up if lg["option_type"] == "FUT" else lg["option_type"] == "PE"  # does a falling index hurt it?
        x = (lv["lo"] or spot * (1 - FAR)) if down else (lv["hi"] or spot * (1 + FAR))
        if lg["option_type"] == "FUT":
            x = max(x, spot * (1 - FUT_STOP_MAX)) if down else min(x, spot * (1 + FUT_STOP_MAX))
            out.append(round(p * x / spot, 2))
        else:
            out.append(round(max(leg_at(lg, p, v, spot, t, x), p * 1.05), 2))
    return out


def _spot(m, u) -> float:
    return P._s._num((m._fno_kotak_spot(u) or (None,))[0])


def _t(m, meta) -> float:
    return P.years_left(m.ist_now(), dt.date.fromisoformat(meta["expiry"]))


def _future(m, u, expiry):
    """The nearest index future that lives at least as long as the set."""
    import nse_fo_chain
    c, err = nse_fo_chain.select_nse_future(u, not_before=expiry)
    if c is None:
        return None, err
    px = m._option_ltp(c)
    return (dict(c, premium=float(px)), None) if px and float(px) > 0 else (None, "no price")


def _margin(c, side, qty):
    """(rupees, None) or (None, why)."""
    import kotak_real_fo_orders as kf
    try:
        r = kf.check_margin_affordable(exchange_segment=c["exchange_segment"], instrument_token=c["instrument_token"], transaction_type=side, quantity=qty)
    except Exception as e:  # noqa: BLE001
        r = {"detail": str(e)}
    need = fo_choice._num(r.get("reqd_margin_inr"))
    if not need or need <= 0:
        return None, "skipped_kotak_margin_unread"
    return (need, None) if r.get("ok") is True else (None, f"skipped_not_enough_money: Kotak refused the margin of Rs{need:,.0f}")


def decide(m, conn, var, legs, contracts, spot, meta, hedge_future=None) -> dict:
    """{"ok", "why", "stops"}: every limit with live numbers; anything unknown is a no."""
    def no(why):
        return {"ok": False, "why": why}
    ok, slot = S.viable(m, var["kind"], STATS)
    if not ok:
        return no(f"skipped_strategy_not_viable: {slot}")
    lot = int(contracts[0]["lot_size"])
    if lot <= 0 or any(int(c["lot_size"]) != lot for c in contracts + ([hedge_future] if hedge_future else [])):
        return no("skipped_lot_sizes_differ")
    px = [float(c["premium"]) for c in contracts]
    if not all(p > 0 for p in px) or not spot > 0:
        return no("skipped_no_live_price")
    t, limit = _t(m, meta), budget_of(var, meta)
    lv = levels(legs, px, spot, t, limit)
    slip = sum(abs(lg["side"]) * 2 * p * fo_choice.SLIPPAGE_PCT["future" if lg["option_type"] == "FUT" else "option"] / 100.0 for lg, p in zip(legs, px))
    loss = lot * (lv["worst"] + slip) + sum(D.charges(m, "future" if lg["option_type"] == "FUT" else "option", p, lot * abs(lg["side"])) for p, lg in zip(px, legs))
    m._refresh_real_capital_cache()
    cash = fo_choice._num(m._real_capital_cache.get("value"))
    if not cash or cash <= 0:
        return no("skipped_kotak_balance_unread")
    usable = cash / fo_choice.TRANCHES
    cap = usable * fo_choice.RISK_PCT / 100.0
    if not 0 < loss <= cap:
        return no(f"skipped_risk_over_1pct: planned loss Rs{loss:,.0f} on one set, limit Rs{cap:,.0f}")
    room = m._real_loss_budget(conn)
    left = fo_choice._num(room.get("left_inr")) if room.get("ok") and room.get("real_pnl_today") is not None else None
    if left is None or loss > left:
        return no("skipped_daily_loss_room: " + ("unknown" if left is None else f"planned loss Rs{loss:,.0f}, left today Rs{left:,.0f}"))
    need = 0.0
    for c, lg, p in zip(contracts, legs, px):
        if lg["side"] > 0 and lg["option_type"] != "FUT":
            need += p * lot * lg["side"]
            continue
        one, why = _margin(c, "B" if lg["side"] > 0 else "S", lot * abs(lg["side"]))
        if one is None:
            return no(why)
        need += one
    if hedge_future:
        one, why = _margin(hedge_future, "B", lot)
        if one is None:
            return no(why)
        need += one
    if need + loss > usable:
        return no(f"skipped_not_enough_money: margin Rs{need:,.0f} + reserve Rs{loss:,.0f}, half the free cash is Rs{usable:,.0f}")
    return {"ok": True, "stops": leg_stops(legs, px, spot, t, lv),
            "why": f"margin Rs{need:,.0f}, planned loss Rs{loss:,.0f} of Rs{cap:,.0f} allowed, {slot}, PFnet {STATS[var['kind']][0]}"}


# --------------------------------------------------------------------------------------------------------------- following
def _legs(conn, key):
    return D.rows(conn, "src = ? AND src_key = ?", (SRC, key))


def _log(m, conn, key, status, detail) -> None:
    m._log_real_fo_attempt(conn, f"DIR:BOOK:{key}", "S", status, detail=detail)
    conn.commit()


def _rank(r) -> int:
    """Out first: sold options, then futures, then bought options (in: the other way round)."""
    return 2 if r["kind"] == "future" else 1 if r["side"] == "S" else 3


def _close_all(m, conn, key, why) -> None:
    for rank in (1, 2, 3):
        for r in [r for r in _legs(conn, key) if _rank(r) == rank]:
            if D._in_session(m, r):
                D.close_leg(m, conn, r, f"B-2367 {why}")
            else:
                conn.execute(f"UPDATE {D.TABLE} SET state = 'exit_due' WHERE leg_key = ?", (r["leg_key"],))
                conn.commit()
        if any(_rank(r) == rank == 1 for r in _legs(conn, key)):
            return                                                        # what protects the sold legs stays until they are out


def _open(m, conn, key, tag, c, lg, stop, why, name="") -> str:
    n, fut = abs(lg["side"]), lg["option_type"] == "FUT"
    return D.open_leg(m, conn, leg_key=f"DIR:BOOK:{c['kotak_trading_symbol']}{name}", kind="future" if fut else "option", side="B" if lg["side"] > 0 else "S", src=SRC,
                      src_key=key, contract=dict(c, lot_size=int(c["lot_size"]) * n), price=float(c["premium"]), stop=stop, tag=tag, reason=f"B-2367 {why}"[:400])


def _enter(m, conn, row, key) -> None:
    legs, var, meta, u = json.loads(row["legs"]), VAR[row["tag"]], json.loads(row["entry_meta"] or "{}"), row["underlying"]
    if not all(m._fo_segment_open(lg.get("seg") or "nse_fo") for lg in legs) or m.kotak_real_orders_closing_session():
        return _log(m, conn, key, "skipped_market_closing", f"no new set now; tag={row['tag']}")
    cs, hedge_future = [], None
    for lg in legs:
        c, err = _future(m, u, meta["expiry"]) if lg["option_type"] == "FUT" else S._contract(m, u, lg)
        if c is None:
            return _log(m, conn, key, "skipped_contract", f"{lg['contract']}: {err}; tag={row['tag']}")
        cs.append(c)
    if var.get("hedge"):
        hedge_future, err = _future(m, u, meta["expiry"])
        if hedge_future is None:
            return _log(m, conn, key, "skipped_contract", f"the future of its defence: {err}; tag={row['tag']}")
    if any(D.rows(conn, "kotak_trading_symbol = ?", (c["kotak_trading_symbol"],)) for c in cs + ([hedge_future] if hedge_future else [])):
        return _log(m, conn, key, "skipped_same_contract_held", f"another strategy holds one of these contracts; tag={row['tag']}")
    low = m._win_rate_lot_block(conn, row["tag"])  # B-2262: one lot x win rate, rounded down
    if low:
        return _log(m, conn, key, "skipped_win_rate_size_zero", f"{low}; tag={row['tag']}")
    d = decide(m, conn, var, legs, cs, _spot(m, u), meta, hedge_future)
    if not d["ok"]:
        status, _, rest = d["why"].partition(": ")
        return _log(m, conn, key, status, f"{rest or status}; tag={row['tag']}")
    order = sorted(range(len(legs)), key=lambda i: -_rank({"kind": "future" if legs[i]["option_type"] == "FUT" else "option", "side": "B" if legs[i]["side"] > 0 else "S"}))
    for n, i in enumerate(order, 1):
        got = _open(m, conn, key, row["tag"], cs[i], legs[i], d["stops"][i], d["why"])
        if got != "placed":
            _log(m, conn, key, "failed", f"leg {n} of {len(legs)}: {got}; the set is not kept; tag={row['tag']}")
            return _close_all(m, conn, key, f"a leg was not opened ({got})")
    _log(m, conn, key, "book_open", "; ".join(f"{'bought' if lg['side'] > 0 else 'sold'} {abs(lg['side'])} {c['kotak_trading_symbol']}" for lg, c in zip(legs, cs))
         + f"; {d['why']}")


def _prices(m, real) -> list | None:
    px = [m._option_ltp(r) for r in real]
    return [float(p) for p in px] if all(p and float(p) > 0 for p in px) else None


def _booked(legs) -> float:
    """Points a unit already booked on futures that were dropped again."""
    return sum(lg["side"] * float(lg["last"]) for lg in legs if lg["option_type"] == "FUT" and lg.get("out"))


def _loss(real, px, lot, legs) -> float:
    return -sum((1 if r["side"] == "B" else -1) * r["qty"] / lot * (p - r["entry_price"]) for r, p in zip(real, px)) - _booked(legs)


def _lot(real) -> int:
    return min(int(r["qty"]) for r in real)


def _restop(m, conn, row, key, legs, meta) -> None:
    """After the defence was taken or dropped: where the set loses what is left of its budget has moved, so the stops move (fo_directional sends them)."""
    real, spot = _legs(conn, key), _spot(m, row["underlying"])
    px = _prices(m, real) if real else None
    if not px or not spot > 0:
        return
    lot, limit = _lot(real), budget_of(VAR[row["tag"]], meta)
    now = [{"option_type": "FUT" if r["kind"] == "future" else ("PE" if str(r["kotak_trading_symbol"]).endswith("PE") else "CE"), "strike": r["strike"] or 0.0,
            "side": (1 if r["side"] == "B" else -1) * r["qty"] / lot} for r in real]
    t = _t(m, meta)
    for r, stop in zip(real, leg_stops(now, px, spot, t, levels(now, px, spot, t, max(limit - _loss(real, px, lot, legs), 0.1 * limit)))):
        conn.execute(f"UPDATE {D.TABLE} SET stop_price = ? WHERE leg_key = ?", (stop, r["leg_key"]))
    conn.commit()


def _follow(m, conn, row, key, real) -> None:
    if any(r["state"] in ("closing", "opening") for r in real):
        return None                                                       # fo_directional finishes it first
    if row["status"] != "open":
        return _close_all(m, conn, key, f"paper trade closed: {row['close_reason']}")
    var, legs, meta = VAR.get(row["tag"]), json.loads(row["legs"]), json.loads(row["entry_meta"] or "{}")
    if var is None:
        return _close_all(m, conn, key, "its rule no longer exists")
    opts = {str(lg["token"]) for lg in legs if lg["option_type"] != "FUT"}
    if opts != {r["instrument_token"] for r in real if r["kind"] == "option"} or any(r["state"] == "exit_due" for r in real):
        return _close_all(m, conn, key, "a leg is closed at Kotak (its stop filled) or leaving; the set is never kept in part")
    n_fut, live = sum(lg["option_type"] == "FUT" for lg in legs), next((lg for lg in legs if lg["option_type"] == "FUT" and not lg.get("out")), None)
    held = next((r for r in real if r["kind"] == "future"), None)
    want = None if live is None else ("B" if live["side"] > 0 else "S")
    if held and held["side"] != want:                                     # the paper defence was dropped (or turned): out first
        if D.close_leg(m, conn, held, "B-2367 the index is back at the entry level: the defence is dropped"):
            _restop(m, conn, row, key, legs, meta)
        return None
    if want and not held:
        name = f"#{n_fut}"
        c, err = _future(m, row["underlying"], meta["expiry"]) if var.get("hedge") else (None, "its stop filled")
        if c is None or conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? AND detail LIKE ? LIMIT 1",
                                     (f"DIR:BOOK:{c['kotak_trading_symbol']}{name}", f"%{key}%")).fetchone():
            return _close_all(m, conn, key, f"its future is not held: {err or 'its stop filled'}")
        one, why = _margin(c, want, int(c["lot_size"]))
        side = 1 if want == "B" else -1
        got = why if one is None else _open(m, conn, key, row["tag"], c, {"option_type": "FUT", "side": side}, round(c["premium"] * (1 - side * FUT_STOP_MAX), 2),
                                            f"defence of {key}", name)
        if got != "placed":
            return _close_all(m, conn, key, f"its defence could not be taken ({got})")
        return _restop(m, conn, row, key, legs, meta)
    px = _prices(m, real)
    if px is None:
        return None                                                       # the stops at Kotak stand
    loss, limit = _loss(real, px, _lot(real), legs), budget_of(var, meta)
    if loss < limit:
        _OVER.pop(key, None)
        return None
    if time.time() - _OVER.setdefault(key, time.time()) >= TWICE_S:
        _OVER.pop(key, None)
        return _close_all(m, conn, key, f"the set has lost {loss:.2f} points a unit, its stop is {limit:.2f}")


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
                print(f"[FO BOOK] ALARM {key}: its paper row is missing; the stops at Kotak stay, out on expiry day")
                if not any(r["kind"] == "option" for r in real):
                    _close_all(m, conn, key, "only its future is left and its paper row is missing")
                continue
            _follow(m, conn, row, key, real)
        now = m.ist_now()
        if not m.is_real_fo_trading_enabled() or not B.ENTRY_FROM_MIN <= now.hour * 60 + now.minute <= B.ENTRY_TO_MIN + 2:
            return
        for row in conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ? AND opened_ts > ? ORDER BY id",
                                (B.STRUCTURE, m.time.time() - FRESH_S)).fetchall():
            key = S._key(row)
            if row["tag"] in KIND and not conn.execute("SELECT 1 FROM real_fo_trades WHERE leg_key = ? LIMIT 1", (f"DIR:BOOK:{key}",)).fetchone():
                _enter(m, conn, row, key)
    except Exception as e:  # noqa: BLE001
        conn.commit()
        print(f"[FO BOOK] pass failed: {type(e).__name__}: {str(e)[:200]}")


def must_close(m, r) -> str | None:
    """fo_directional._must_close for these legs: kept overnight; an option is out from 15:10 IST on its expiry day, a future with its set."""
    return S.must_close(m, r)
