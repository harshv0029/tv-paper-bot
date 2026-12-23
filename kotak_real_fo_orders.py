"""
Kotak Neo REAL F&O order placement.

Explicit user instruction (2026-09-07): "i can update the capital any
time. so build it right now" - real F&O order placement, built
UNCONDITIONALLY on today's account capital (margin_required's own live
checks earlier the same day, on both a NIFTY future and an MCX GOLDM
future, confirmed real capital is currently far short of either one's
required margin - see kotak_neo.margin_required's docstring). This
module works regardless: check_margin_affordable is what makes it
self-limiting (refuses to place anything the account can't afford AT THE
MOMENT of the attempt, via a fresh live check, never a cached/static
guess) - so raising real capital later makes every gate here "just work"
with no code change required.

Scope, explicit user instruction 2026-09-07 ("there are strategies where
put and call are together less than half of total cost too"): OPTIONS
BUYING (long call/put, long straddle - both legs bought, never sold) is
the primary target - premium paid is the entire risk, capped and known
upfront, unlike futures or any short option (undefined/large margin,
unlimited risk on the short side - see docs/STRATEGY_LOG.md's own
caution on row #4, Short Strangle: "Unlimited risk both sides"). This
module never places a SELL to open a new position, only to close one it
already opened (or, generically, place_real_fo_exit for whatever a
caller already tracks) - selling naked is out of scope, not just
unwired.

place/cancel are generic across nse_fo AND mcx_fo (same Kotak place_order
call either way, only trading_symbol/exchange_segment differ) - futures
placement is included here for completeness (see nse_fo_chain.
select_nse_future) but NOT wired to any automatic real entry in main.py -
no backtested outright-futures signal exists, and the margin math above
makes a 1-lot future impractical at any near-term realistic capital
anyway. Building the primitive now means futures needs no NEW real-order
code later, only a wiring decision once both an evidenced signal and
sufficient capital exist.

Same never-raises / nOrdNo-confirms-success discipline as
kotak_real_orders.py (equity) - see that module's place_real_entry
docstring for the full reasoning, unchanged here: every failure path
returns {"ok": False, "detail": ...} instead of raising, so a Kotak-side
hiccup can never propagate into the caller's own scheduler tick.

product="NRML" (carry, not intraday MIS) for every order here - a bought
option's risk is capped at the premium already paid, so it doesn't need
MIS's forced same-day squareoff the way a leveraged/short position
would; this app's own exit logic (EOD squareoff, stop/target on the
combined position) already manages the close explicitly.

CRITICAL EXCEPTION to "premium paid is the entire risk" above, single-
stock underlyings only (nse_fo_chain.STOCK_FO_UNDERLYINGS - 2026-09-16,
confirmed live via RELIANCE's real scrip data): single-stock F&O in
India settles by PHYSICAL DELIVERY of the underlying shares (option OR
future) if left open past expiry, not cash settlement like every index/
commodity underlying this module and nse_fo_chain.py otherwise resolve.
A bought call/put or an open future on one of these 210 names that isn't
closed before expiry can result in a real obligation to buy/sell the
underlying shares - NOT capped at the premium paid. Any caller that
opens a position in a STOCK_FO_UNDERLYINGS name MUST check
nse_fo_chain.must_force_close_before_expiry(underlying, expiry) on every
management tick and call place_real_fo_exit the moment it returns True -
this module itself has no position-tracking/exit-loop of its own to
enforce this (place_real_fo_entry/place_real_fo_exit are primitives, not
a scheduler), so the requirement lives here, in writing, for whichever
caller eventually manages these positions.
"""
import time
import kotak_neo


def _to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_margin_affordable(exchange_segment: str, instrument_token: str, transaction_type: str,
                             quantity: int, order_type: str = "MKT", product: str = "NRML",
                             price: str = "0", trigger_price: str | None = None) -> dict:
    """Live, real margin/fund check against the account's CURRENT
    balance - never a static guess (real capital can change anytime, per
    this module's docstring), so this is checked fresh before every
    single F&O order, not cached. Returns {"ok": bool, "detail": ...,
    "reqd_margin_inr", "avl_margin_inr", "insuf_fund_inr", "raw_response"}.
    "ok" reads Kotak's own rmsVldtd field ("OK"/"NOT_OK" - confirmed real
    values 2026-09-07 from a live NIFTY future AND a live MCX GOLDM
    future, both genuinely insufficient-funds cases) - rmsVldtd IS the
    exchange's own risk-management-system verdict on affordability, not
    a number this code has to interpret itself by comparing avlMrgn/
    reqdMrgn by hand."""
    try:
        resp = kotak_neo.margin_required(
            exchange_segment=exchange_segment, instrument_token=instrument_token,
            transaction_type=transaction_type, quantity=quantity, order_type=order_type,
            product=product, price=price, trigger_price=trigger_price,
        )
    except Exception as e:
        return {"ok": False, "detail": f"margin_required raised: {e}"}
    data = resp.get("data") if isinstance(resp, dict) else None
    if not isinstance(data, dict):
        return {"ok": False, "detail": f"unexpected margin_required response: {resp}", "raw_response": resp}
    ok = data.get("rmsVldtd") == "OK"
    reqd = _to_float(data.get("reqdMrgn"))
    avl = _to_float(data.get("avlMrgn"))
    insuf = _to_float(data.get("insufFund"))
    return {
        "ok": ok, "raw_response": resp,
        "reqd_margin_inr": reqd, "avl_margin_inr": avl, "insuf_fund_inr": insuf,
        "detail": None if ok else f"rmsVldtd={data.get('rmsVldtd')} - short by ~Rs{insuf}" if insuf is not None
        else f"rmsVldtd={data.get('rmsVldtd')}",
    }


from kotak_real_orders import _records_send  # noqa: E402  B-1448: every send logs its outcome + Kotak order id


@_records_send("fo_entry", "real F&O market BUY entry")
def place_real_fo_entry(kotak_trading_symbol: str, exchange_segment: str, qty: int, product: str = "NRML") -> dict:
    """Places a REAL market BUY on nse_fo/mcx_fo. Never raises - see this
    module's docstring."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}
    try:
        resp = client.place_order(
            exchange_segment=exchange_segment, product=product, price="0", order_type="MKT",
            quantity=str(qty), validity="DAY", trading_symbol=kotak_trading_symbol, transaction_type="B",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}
    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}
    return {"ok": True, "order_id": str(order_id), "raw_response": resp, "qty": qty}


@_records_send("fo_entry", "real F&O LIMIT BUY entry at the bid/ask mid (B-1897)")
def _send_fo_limit_buy(kotak_trading_symbol: str, exchange_segment: str, qty: int, limit_price: float,
                       product: str = "NRML") -> dict:
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}
    try:
        resp = client.place_order(
            exchange_segment=exchange_segment, product=product, price=f"{limit_price:.2f}", order_type="L",
            quantity=str(qty), validity="DAY", trading_symbol=kotak_trading_symbol, transaction_type="B",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}
    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}
    return {"ok": True, "order_id": str(order_id), "raw_response": resp, "qty": qty}


def _fo_order_fill(order_id: str):
    """(filled qty, avg price, status) of one order from Kotak's order book, or None when unreadable."""
    try:
        rep = _kro._kotak_read("order_report")  # B-1987: shared read session
        rows = rep.get("data") if isinstance(rep, dict) else None
        if not isinstance(rows, list):
            return None
        for r in rows:
            if str(r.get("nOrdNo")) == str(order_id):
                return (int(_to_float(r.get("fldQty")) or 0), _to_float(r.get("avgPrc")) or 0.0,
                        str(r.get("ordSt", "")).lower())
        return None
    except Exception:  # noqa: BLE001
        return None


def place_real_fo_entry_limit_mid(kotak_trading_symbol: str, exchange_segment: str, qty: int, mid: float,
                                  wait_s: float = 10.0, product: str = "NRML", sleep=time.sleep, clock=time.time) -> dict:
    """B-1897 (e): LIMIT BUY at the bid/ask mid (tick-rounded), polled each second for wait_s; the unfilled rest is
    cancelled. Returns ok=True with filled_qty/avg_price when anything filled, else ok=False with unfilled=True.
    Kotak positions stay the ground truth for the SL qty (the governance pass reads net qty from Kotak)."""
    import kotak_real_orders as _kro
    limit_price = _tick_round(float(mid))
    res = _send_fo_limit_buy(kotak_trading_symbol, exchange_segment, qty, limit_price, product)
    if not res.get("ok"):
        return dict(res, limit_price=limit_price)
    oid = res["order_id"]
    deadline = clock() + float(wait_s)
    fill = None
    while True:
        fill = _fo_order_fill(oid) or fill
        if fill and (fill[0] >= qty or fill[2] in _kro._TERMINAL_ORDER_STATUSES):
            break
        if clock() >= deadline:
            _kro.cancel_real_order(oid)
            for _ in range(3):  # read the final state: a fill can land between the last poll and the cancel
                sleep(1.0)
                fill = _fo_order_fill(oid) or fill
                if fill and fill[2] in _kro._TERMINAL_ORDER_STATUSES:
                    break
            break
        sleep(1.0)
    filled, avg = (fill[0], fill[1]) if fill else (0, 0.0)
    if filled <= 0:
        return {"ok": False, "unfilled": True, "order_id": oid, "limit_price": limit_price,
                "detail": f"status {fill[2] if fill else 'unread'}", "raw_response": res.get("raw_response")}
    return {"ok": True, "order_id": oid, "filled_qty": filled, "avg_price": avg or limit_price, "limit_price": limit_price,
            "raw_response": res.get("raw_response"), "qty": filled}


@_records_send("fo_exit", "real F&O market SELL exit")
def place_real_fo_exit(kotak_trading_symbol: str, exchange_segment: str, qty: int, product: str = "NRML") -> dict:
    """Places a REAL market SELL to close an already-open F&O position.
    Same never-raises discipline. No gate of its own - same reasoning as
    kotak_real_orders.place_real_exit: closing an already-open position
    must never be blocked by any switch, including this module's own
    reason for existing."""
    # B-1663: sent under the symbol's stop lock with the in-flight close note (B-1581), so no stop placement
    # can interleave with it and a stop pass that reads the book before this exit shows still counts it.
    return _kro._close_with_in_flight_note(
        kotak_trading_symbol, "S", qty, lambda: _send_fo_market_sell(kotak_trading_symbol, exchange_segment, qty, product))


def _send_fo_market_sell(kotak_trading_symbol: str, exchange_segment: str, qty: int, product: str) -> dict:
    try:
        client = _kro.close_client()  # B-2088
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}
    try:
        resp = client.place_order(
            exchange_segment=exchange_segment, product=product, price="0", order_type="MKT",
            quantity=str(qty), validity="DAY", trading_symbol=kotak_trading_symbol, transaction_type="S",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}
    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}
    return {"ok": True, "order_id": str(order_id), "raw_response": resp, "qty": qty}


# ---------------------------------------------------------------------------
# Real resting TRAILING stop-loss for long single-strike options (2026-10-08,
# explicit user rule: every single-strike option, call or put, always uses a
# trailing SL; weekly options live at most ~5 days). Mirrors the equity
# scan-then-act discipline (kotak_real_orders.ensure_resting_sl): a fresh
# Kotak order_report every call, never a cached local order id.
# ---------------------------------------------------------------------------
import kotak_real_orders as _kro

OPTION_TICK = 0.05  # NSE/BSE option premiums tick in Rs0.05


def _tick_round(price: float, down: bool = False) -> float:
    import math
    steps = price / OPTION_TICK
    steps = math.floor(steps + 1e-9) if down else round(steps)
    return round(max(steps, 1) * OPTION_TICK, 2)


def option_entry_sl_placeable(premium: float, stop_pct: float, bid=None, ltp=None, lower_band=None):
    """B-1316 (JIOFIN26OCT217.5CE, 21 Oct: bought 2.54, unwound 12 s later, no SL ever rested): before a
    real option BUY, prove the initial SELL SL that place_real_fo_stop_loss will send is placeable, using
    its own rounding (trigger to the nearest 0.05 tick, limit 5% under it rounded down). (False, why) when:
    the trigger is not at least one tick under the entry premium (a sub-tick stop rounds onto the entry),
    the trigger is at/above the market (bid or ltp: a sell SL must trigger below the last price, and one at
    the bid fires on the first print), the limit is not a positive tick strictly under the trigger (premium
    so low it floors at 0.05), or the limit sits under a known lower price band. Pure; no Kotak call."""
    prem = float(premium or 0)
    if prem <= 0:
        return False, f"premium {premium} not positive"
    raw = prem * (1 - float(stop_pct) / 100.0)
    if raw <= 0:
        return False, f"stop {raw:.3f} at or below 0"
    trigger = _tick_round(raw)
    limit_price = _tick_round(trigger * 0.95, down=True)
    if trigger > prem - OPTION_TICK + 1e-9:
        return False, f"trigger {trigger} rounds to within a tick of entry {prem} ({stop_pct}% = {prem - raw:.3f})"
    refs = [float(x) for x in (bid, ltp) if x and float(x) > 0]
    if refs and trigger >= min(refs) - 1e-9:
        return False, f"trigger {trigger} not below market (bid/ltp {min(refs)}); Kotak rejects or it fires at once"
    if trigger * 0.95 < OPTION_TICK or limit_price >= trigger:
        return False, f"limit {limit_price} not a positive tick under trigger {trigger}"
    if lower_band and limit_price < float(lower_band):
        return False, f"limit {limit_price} below lower price band {lower_band}"
    return True, f"SL trigger {trigger} limit {limit_price} placeable"


def option_sl_precheck(trigger_price: float, ltp=None):
    """B-1322: the exact SELL SL place_real_fo_stop_loss would send (trigger tick-rounded, limit 5% under it
    rounded down), checked before any send. (ok, why, trigger, limit). Fails when the trigger is not a positive
    tick, the limit is not a positive tick strictly under the trigger, or a known LTP is at/under the trigger
    (a SELL stop must trigger below the last price; Kotak/NSE refuse one at or above it, often with no order id)."""
    try:
        raw = float(trigger_price)
    except (TypeError, ValueError):
        return False, f"trigger {trigger_price!r} not a number", None, None
    if raw <= 0:
        return False, f"trigger {raw} not positive", None, None
    trigger = _tick_round(raw)
    limit_price = _tick_round(trigger * 0.95, down=True)
    if trigger * 0.95 < OPTION_TICK or limit_price >= trigger:
        return False, f"limit {limit_price} not a positive tick under trigger {trigger}", trigger, limit_price
    try:
        l = float(ltp) if ltp is not None else None
    except (TypeError, ValueError):
        l = None
    if l is not None and l > 0 and trigger >= l - 1e-9:
        return False, f"trigger {trigger} at/above LTP {l} (premium already at/under the stop)", trigger, limit_price
    return True, f"trigger {trigger} limit {limit_price}", trigger, limit_price


@_records_send("fo_sl", "resting SELL trailing stop-loss on an open option position")
def place_real_fo_stop_loss(kotak_trading_symbol: str, exchange_segment: str, qty: int,
                            trigger_price: float, product: str = "NRML") -> dict:
    """Resting SELL SL (limit-behind-trigger) for a long option. Limit sits 5%
    under the trigger (tick-aligned) so a fast premium drop still fills; the
    trigger itself is tick-aligned. Rejections are confirmed, never assumed.
    B-1322: the trigger/limit are pre-checked before login; a refusal returns "precheck failed: ..." (logged as
    sl_precheck_failed by the send recorder) instead of sending an order Kotak would drop without an id."""
    _ok, _why, trigger, limit_price = option_sl_precheck(trigger_price)
    if not _ok:
        return {"ok": False, "detail": f"precheck failed: {_why}"}
    with _kro._sl_symbol_lock(kotak_trading_symbol):
        qty, skip = fo_remaining_long_qty(kotak_trading_symbol, qty)
        if skip is not None:
            return skip
        return _send_fo_sell_sl(kotak_trading_symbol, exchange_segment, qty, trigger, limit_price, product)


def fo_remaining_long_qty(kotak_trading_symbol: str, qty: int):
    """B-1663 (F&O/MCX/currency mirror of B-1581's _position_already_closed): before any NEW SELL SL, read Kotak.
    Returns (qty_to_protect, skip_result). Nothing closed today (complete SELL, working market SELL, or this
    process's in-flight exit) -> (qty, None) with one order-book read. Otherwise remaining = positions() net long
    - closes still working; remaining <= 0 -> a skip result (a stray SELL SL on a closed future/MCX leg would open
    a short when it triggers); 0 < remaining < qty -> protect only the remainder (a partial exit leg). Fails OPEN
    (qty, None) whenever Kotak cannot be read: protecting a held position beats skipping it."""
    try:
        rows = _kro.order_rows_from_report(_kro._kotak_read("order_report"))  # B-1987
    except Exception:  # noqa: BLE001
        return qty, None
    if rows is None:
        return qty, None
    _opened, closed = _kro.today_open_close_qty(rows, kotak_trading_symbol, "S")
    in_flight = _kro._in_flight_close_qty(rows, kotak_trading_symbol, "S")
    if closed + in_flight <= 0:
        return qty, None
    try:
        pos = _kro._kotak_read("positions")  # B-1987
        prow = pos.get("data") if isinstance(pos, dict) else None
        if not isinstance(prow, list):
            return qty, None
    except Exception:  # noqa: BLE001
        return qty, None
    net = 0.0
    for r in prow:
        if isinstance(r, dict) and r.get("trdSym") == kotak_trading_symbol:
            net += _pos_net_qty(r)  # B-1982: carry-forward + today
    working = 0  # market SELLs not yet filled: positions() does not show them
    for r in rows:
        if (isinstance(r, dict) and r.get("trdSym") == kotak_trading_symbol and str(r.get("trnsTp", "")).upper() == "S"
                and str(r.get("prcTp", "")).upper() in ("MKT", "MARKET")
                and str(r.get("ordSt", r.get("stat", ""))).strip().lower() not in _kro._TERMINAL_ORDER_STATUSES):
            try:
                working += max(int(float(r.get("qty") or 0)) - int(float(r.get("fldQty") or 0)), 0)
            except (TypeError, ValueError):
                continue
    remaining = int(net) - working - in_flight
    if remaining <= 0:
        return qty, {"ok": False, "order_id": None, "action": "skipped_position_closed",
                     "detail": (f"B-1663: Kotak shows {kotak_trading_symbol} already sold/exiting today (positions net "
                                f"{int(net)} - working market sells {working} - in-flight exit {in_flight} = "
                                f"{remaining}; asked qty {qty}); no new stop on a closed position"),
                     "raw_response": None}
    return min(int(qty), remaining), None


def _send_fo_sell_sl(kotak_trading_symbol: str, exchange_segment: str, qty: int, trigger: float,
                     limit_price: float, product: str) -> dict:
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}
    try:
        resp = client.place_order(
            exchange_segment=exchange_segment, product=product, price=str(limit_price), order_type="SL",
            quantity=str(qty), validity="DAY", trading_symbol=kotak_trading_symbol,
            transaction_type="S", trigger_price=str(trigger),
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}
    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}
    status = _kro._confirm_order_status(order_id)
    for _ in range(3):
        if status["status"] in ("rejected", "trigger pending", "open", "complete"):
            break
        time.sleep(1.5)
        status = _kro._confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _kro._rejected_result(order_id, status, resp)
    return {"ok": True, "order_id": str(order_id), "trigger_price": trigger, "limit_price": limit_price,
            "raw_response": resp}


def _pos_net_qty(r: dict) -> float:
    """B-1982 (code review 2026-12-14): Kotak positions() net = (cfBuyQty + flBuyQty) - (cfSellQty + flSellQty).
    flBuy/flSell are today's fills only, so an NRML option/future carried overnight read net 0 (row deleted, SL
    skipped). Missing cf fields count as 0, so a row without them nets exactly as before."""
    return ((_to_float(r.get("cfBuyQty")) or 0.0) + (_to_float(r.get("flBuyQty")) or 0.0)
            - (_to_float(r.get("cfSellQty")) or 0.0) - (_to_float(r.get("flSellQty")) or 0.0))


def fetch_kotak_option_state(kotak_trading_symbol: str) -> dict:
    """Governance steps 1-2 for one option: Kotak positions() net qty, then
    order_report() live SELL SL orders. Returns {"ok", "net_qty", "live_sls":
    [{order_id, trigger, qty}], "detail"}. ok=False means Kotak could not be
    read - callers must then take NO destructive action."""
    try:
        pos = _kro._kotak_read("positions")  # B-1987: shared read session
        prow = pos.get("data") if isinstance(pos, dict) else None
        if not isinstance(prow, list):
            return {"ok": False, "detail": f"positions unreadable: {pos}"}
        rep = _kro._kotak_read("order_report")
        orows = rep.get("data") if isinstance(rep, dict) else None
        if not isinstance(orows, list):
            return {"ok": False, "detail": f"order_report unreadable: {rep}"}
    except Exception as e:
        return {"ok": False, "detail": f"kotak read raised: {e}"}
    net = 0.0
    for r in prow:
        if r.get("trdSym") == kotak_trading_symbol:
            net += _pos_net_qty(r)  # B-1982: carry-forward + today
    live = []
    # B-1817: today's order-book view of the same symbol - filled BUY qty minus filled SELL qty minus SELL qty still
    # resting as a plain exit (not an SL). Positions can lag a fill by seconds; the order book does not.
    b_buy = b_sell = b_pend = 0.0
    b_buy_val = 0.0  # B-1880: filled BUY value, so the trail can start from Kotak's own fill price
    for r in orows:
        if r.get("trdSym") != kotak_trading_symbol:
            continue
        _f = _to_float(r.get("fldQty")) or 0.0
        if r.get("trnsTp") == "B":
            b_buy += _f
            _ap = _to_float(r.get("avgPrc")) or 0.0
            if _f > 0 and _ap > 0:
                b_buy_val += _f * _ap
        elif r.get("trnsTp") == "S":
            b_sell += _f
            if (str(r.get("prcTp", "")).upper() not in ("SL", "SL-M")
                    and str(r.get("ordSt", "")).lower() not in _kro._TERMINAL_ORDER_STATUSES):
                b_pend += max((_to_float(r.get("qty")) or 0.0) - _f, 0.0)
    for r in orows:
        if r.get("trdSym") != kotak_trading_symbol or r.get("trnsTp") != "S":
            continue
        if str(r.get("prcTp", "")).upper() not in ("SL", "SL-M"):
            continue
        if str(r.get("ordSt", "")).lower() in _kro._TERMINAL_ORDER_STATUSES or not r.get("nOrdNo"):
            continue
        live.append({"order_id": str(r["nOrdNo"]), "trigger": _to_float(r.get("trgPrc")) or 0.0,
                     "qty": int(_to_float(r.get("qty")) or 0)})
    return {"ok": True, "net_qty": net, "live_sls": live, "book_buy": b_buy,
            "book_net": b_buy - b_sell - b_pend,
            "buy_avg": round(b_buy_val / b_buy, 4) if b_buy > 0 and b_buy_val > 0 else None}


def ensure_option_trailing_sl(kotak_trading_symbol: str, exchange_segment: str, qty: int,
                              desired_trigger: float, live_sls: list, allow_replace: bool = True) -> dict:
    """Given the live SLs just read from Kotak: adopt one already at/above the
    desired trigger and covering qty; otherwise cancel them and place the new
    (higher) trigger, restoring the old one if the new placement fails so the
    position is never left naked. A stop is never lowered here."""
    desired = _tick_round(desired_trigger)
    if live_sls:
        best = max(live_sls, key=lambda o: o["trigger"])
        if best["trigger"] >= desired - 0.005 and sum(o["qty"] for o in live_sls) >= qty:
            return {"ok": True, "action": "adopted_existing", "order_id": best["order_id"],
                    "trigger_price": best["trigger"]}
        if not allow_replace:
            return {"ok": False, "action": "skipped_no_replace", "order_id": best["order_id"],
                    "trigger_price": best["trigger"], "detail": "replace not allowed now"}
        if sum(o["qty"] for o in live_sls) >= qty and _kro.trail_step_too_small(best["trigger"], desired):
            return {"ok": True, "action": "adopted_small_step", "order_id": best["order_id"],
                    "trigger_price": best["trigger"]}  # B-1737
        _ok, _why, _trig, _lim = option_sl_precheck(desired)
        if _ok and len(live_sls) == 1 and best["qty"] == qty:  # B-1737: move the trigger in place, no bare window
            mod = _kro.modify_resting_stop(kotak_trading_symbol, best["order_id"], qty, _trig, limit_price=_lim,
                                           cash_session=False)
            if mod.get("ok"):
                return mod
            if mod.get("terminal"):
                mod["action"] = "modify_order_not_live"
                return mod
            print(f"[REAL FO] B-1737 SL modify failed for {kotak_trading_symbol}: {mod.get('detail')} - cancel+place")
        for o in live_sls:
            _kro.cancel_real_order(o["order_id"])
        res = place_real_fo_stop_loss(kotak_trading_symbol, exchange_segment, qty, desired)
        if res.get("ok"):
            res["action"] = "replaced"
            return res
        if res.get("action") == "skipped_position_closed":
            return res  # B-1663: the leg is closed at Kotak; restoring the old stop would be the same stray order
        restore = place_real_fo_stop_loss(kotak_trading_symbol, exchange_segment, qty, best["trigger"])
        res["action"] = "replace_failed"
        if restore.get("ok"):
            res["restored_order_id"] = restore["order_id"]
            res["restored_trigger"] = restore["trigger_price"]
        return res
    res = place_real_fo_stop_loss(kotak_trading_symbol, exchange_segment, qty, desired)
    res.setdefault("action", "placed")
    return res
