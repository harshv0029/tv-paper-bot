"""B-2191 / B-2193: Kotak orders for F&O legs that can be SHORT (a sold option, a future either way). kotak_real_fo_orders.py knows
bought options only (SELL = close); here the side is explicit everywhere. side = "B" (long) or "S" (short) is the side of the OPEN leg;
its stop and its exit are the other side. Same rules as that module: never raises, Kotak is read before anything is sent, a rejected
order is confirmed, never assumed. State = positions carried in + today's order book, because positions lag a fill by seconds."""
from __future__ import annotations

import math
import time

import kotak_neo
import kotak_real_fo_orders as _fo
import kotak_real_orders as _kro

LIMIT_GAP_PCT = {"option": 5.0, "future": 1.0}      # the stop is a limit order this far behind its trigger
CONFIRM_TRIES, CONFIRM_SLEEP_S = 4, 1.5


def other(side):
    return "B" if side == "S" else "S"


def tick_round(price, tick, up):
    n = float(price) / float(tick)
    return round(max(math.ceil(n - 1e-9) if up else math.floor(n + 1e-9), 1) * float(tick), 2)


def stop_prices(kind, side, trigger, tick):
    """(trigger, limit) on the tick, the limit on the far side of the trigger. A short's stop buys: limit above."""
    short = side == "S"
    trig = tick_round(trigger, tick, up=not short)                    # rounded toward the price: never a wider stop
    lim = tick_round(trig * (1 + LIMIT_GAP_PCT[kind] / 100.0 * (1 if short else -1)), tick, up=short)
    return trig, lim


def stop_ok(kind, side, trigger, tick, ltp=None):
    try:
        trig, lim = stop_prices(kind, side, trigger, tick)
    except (TypeError, ValueError, ZeroDivisionError):
        return False, f"trigger {trigger!r} unusable"
    if not (trig > 0 and lim > 0 and (lim > trig if side == "S" else lim < trig)):
        return False, f"limit {lim} is not behind trigger {trig}"
    if ltp and (trig <= float(ltp) if side == "S" else trig >= float(ltp)):
        return False, f"trigger {trig} already passed by the price {ltp}"
    return True, ""


def _f(v):
    return _fo._to_float(v) or 0.0


def state(sym, side) -> dict:
    """{"ok", "held" (contracts open on `side`), "seen" (Kotak lists the symbol today), "stops": live stop orders on the closing side,
    "closing": other live orders on the closing side, "in_flight": quantity of an
    exit this process has just sent that the book may not show yet, "opening": live orders on the opening side, "avg": today's fill price}."""
    try:
        pos = _kro._kotak_read("positions")
        prow = _kro.order_rows_from_report(pos)                       # [] for Kotak's "no data" answer, None when unreadable
        rep = _kro._kotak_read("order_report")
        orow = _kro.order_rows_from_report(rep)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"kotak read raised: {e}"}
    if not isinstance(prow, list) or not isinstance(orow, list):
        return {"ok": False, "detail": "positions or order book unreadable"}
    sgn = 1 if side == "B" else -1
    carried, seen = 0.0, False
    for r in prow:
        if isinstance(r, dict) and r.get("trdSym") == sym:
            seen = True
            carried += _f(r.get("cfBuyQty")) - _f(r.get("cfSellQty"))
    done = {"B": 0.0, "S": 0.0}
    val, stops, live = 0.0, [], {"B": [], "S": []}
    for r in orow:
        if not isinstance(r, dict) or r.get("trdSym") != sym or r.get("trnsTp") not in done:
            continue
        seen, t, q = True, r["trnsTp"], _f(r.get("fldQty"))
        done[t] += q
        if t == side:
            val += q * _f(r.get("avgPrc"))
        if str(r.get("ordSt", "")).lower() in _kro._TERMINAL_ORDER_STATUSES or not r.get("nOrdNo"):
            continue
        o = {"order_id": str(r["nOrdNo"]), "qty": int(_f(r.get("qty")) - q), "trigger": _f(r.get("trgPrc")), "status": str(r.get("ordSt", "")).lower()}
        if t != side and str(r.get("prcTp", "")).upper() in ("SL", "SL-M"):
            stops.append(o)
        else:
            live[t].append(o)
    return {"ok": True, "held": int(round(sgn * (carried + done["B"] - done["S"]))), "seen": seen, "stops": stops, "closing": live[other(side)],
            "in_flight": int(_kro._in_flight_close_qty(orow, sym, other(side)) or 0), "opening": live[side], "avg": round(val / done[side], 4) if done[side] > 0 and val > 0 else None}


def _send(sym, segment, qty, txn, order_type, price="0", trigger=None, product="NRML", closing=False) -> dict:
    try:
        client = _kro.close_client() if closing else kotak_neo.login()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"login failed: {e}"}
    kw = dict(exchange_segment=segment, product=product, price=str(price), order_type=order_type, quantity=str(int(qty)), validity="DAY",
              trading_symbol=sym, transaction_type=txn)
    if trigger is not None:
        kw["trigger_price"] = str(trigger)
    try:
        resp = client.place_order(**kw)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"place_order raised: {e}", "maybe_sent": True}
    oid = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not oid:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}
    return {"ok": True, "order_id": str(oid), "raw_response": resp, "qty": int(qty)}


def _confirm(res, good, sleep):
    st = {"status": "unknown", "detail": None}
    for i in range(CONFIRM_TRIES):
        st = _kro._confirm_order_status(res["order_id"])
        if st["status"] == "rejected" or st["status"] in good:
            break
        if i + 1 < CONFIRM_TRIES:
            sleep(CONFIRM_SLEEP_S)
    if st["status"] == "rejected":
        return _kro._rejected_result(res["order_id"], st, res.get("raw_response"))
    return dict(res, status=st["status"], filled_qty=int(st.get("filled_qty") or 0), avg_price=st.get("avg_price"))


@_kro._records_send("fo_entry", "real F&O market entry, sold option or future (B-2191 / B-2193)")
def open_market(sym, segment, qty, side, product="NRML", sleep=time.sleep) -> dict:
    """Market order that opens the leg. ok with filled_qty = what Kotak shows as filled (0 = not seen yet)."""
    res = _send(sym, segment, qty, side, "MKT", product=product)
    return _confirm(res, ("complete",), sleep) if res.get("ok") else res


@_kro._records_send("fo_exit", "real F&O market exit, sold option or future (B-2191 / B-2193)")
def close_market(sym, segment, qty, side, product="NRML") -> dict:
    """Market order that closes `qty` of an open leg of `side`. The caller has just read the held quantity."""
    txn = other(side)
    return _kro._close_with_in_flight_note(sym, txn, qty, lambda: _send(sym, segment, qty, txn, "MKT", product=product, closing=True))


@_kro._records_send("fo_sl", "resting stop on a sold option or future (B-2191 / B-2193)")
def place_stop(sym, segment, qty, kind, side, trigger, tick, product="NRML", sleep=time.sleep) -> dict:
    ok, why = stop_ok(kind, side, trigger, tick)
    if not ok:
        return {"ok": False, "detail": f"precheck failed: {why}"}
    trig, lim = stop_prices(kind, side, trigger, tick)
    res = _send(sym, segment, qty, other(side), "SL", price=lim, trigger=trig, product=product)
    if res.get("ok"):
        res = _confirm(res, ("trigger pending", "open", "complete"), sleep)
    return dict(res, trigger_price=trig, limit_price=lim) if res.get("ok") else res


def ensure_stop(sym, segment, held, kind, side, trigger, tick, stops, product="NRML") -> dict:
    """One live stop for exactly the held quantity, at `trigger` or better. A stop never moves away from the price. An old stop is moved
    in place; only if Kotak refuses that is it cancelled and placed again, and put back at the old level if the new one is refused."""
    with _kro._sl_symbol_lock(sym):
        better = (lambda a, b: a <= b) if side == "S" else (lambda a, b: a >= b)
        trig, lim = stop_prices(kind, side, trigger, tick)
        if stops:
            best = (min if side == "S" else max)((s["trigger"] for s in stops))
            if len(stops) == 1 and stops[0]["qty"] == held and (better(best, trig + (0.005 if side == "S" else -0.005)) or _kro.trail_step_too_small(best, trig)):
                return {"ok": True, "action": "kept", "order_id": stops[0]["order_id"], "trigger_price": best}
            if better(best, trig):
                trig, lim = stop_prices(kind, side, best, tick)
            if len(stops) == 1:
                mod = _kro.modify_resting_stop(sym, stops[0]["order_id"], held, trig, limit_price=lim, cash_session=False)
                if mod.get("ok") or mod.get("terminal"):
                    return dict(mod, action="moved" if mod.get("ok") else "stop_not_live")
            for s in stops:
                _kro.cancel_real_order(s["order_id"])
            now = state(sym, side)
            if not now["ok"] or now["stops"] or now["held"] <= 0:
                return {"ok": False, "action": "wait", "detail": "old stop still live or leg closed while moving the stop; next pass"}
            held = now["held"]
        res = place_stop(sym, segment, held, kind, side, trig, tick, product)
        if res.get("ok") or not stops:
            return dict(res, action="placed")
        back = place_stop(sym, segment, held, kind, side, best, tick, product)
        return dict(back, action="put_back", detail=res.get("detail")) if back.get("ok") else dict(res, action="placed")
