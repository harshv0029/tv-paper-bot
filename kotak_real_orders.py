"""
Kotak Neo REAL order placement - Stage 3.

Explicit user instruction (2026-09-04): "Ok go ahead" -> "Build stage 3
(real order placement)", after this session's Phase 1/2/2.5 + live-feed
work (docs/TRADING_CONSTRAINTS.md) was verified complete. Real-money
constraints set explicitly by the user, in this exact conversation, not
assumed:
  - Cap: Rs 500 TOTAL REAL BUY NOTIONAL PER IST CALENDAR DAY (not per
    trade, not a lifetime ceiling - the user's own words: "in stage 3 all
    your experiments will use only upto INR 500 real money... per day").
    Now a live-editable runtime setting (real_daily_cap_inr) - see
    main.py's RUNTIME_SETTINGS_META - not a hardcoded Rs 500 any more.
  - Automation: fully automatic once enabled - no manual per-trade
    confirmation (user's explicit choice over the manual-confirm
    alternative).
  - Scope: low-priced NSE cash equities only (user's explicit choice) -
    MCX/options/indices are OUT of stage 3 v1, since a single MCX lot or
    option contract already exceeds Rs 500 (confirmed from real
    search_scrip data earlier this session), and indices aren't directly
    tradeable.

THIS MODULE PLACES REAL ORDERS WITH REAL MONEY. Every function here is
gated by main.py's is_real_trading_enabled() (TWO independent switches -
an env var AND a DB row, both default OFF - see main.py) before ever
being called; this module itself does not re-check that gate, by design -
it trusts main.py's caller to have already verified it, so there is
exactly ONE place in the codebase that decides "is real trading on".

API surface verified against kotakneoapi==3.0.1's OWN installed source
(neo_api_client/neo_api.py's place_order signature and
req_data_validation.py's real allowed values for exchange_segment/
product/order_type/transaction_type/validity) on 2026-09-04 - not
guessed, not assumed from documentation alone. The one thing that could
NOT be verified from a live account (this account had never placed a
real order before this module existed, so trade_report()/order_report()
had no real rows yet to inspect their field names from) was the exact
success/failure response shape of place_order() itself; for that,
Kotak's own published GitHub docs/samples (Kotak-Neo/kotak-neo-api,
corroborated via two independent search results 2026-09-04) show a real
sample success response containing "nOrdNo" (e.g. "220621000000097")
alongside "stat":"Ok"/"stCode":200. This module recognizes order
ACCEPTANCE ONLY by a non-empty "nOrdNo" in the response - the single
most positively-confirmable signal (an order number was actually
assigned) - and treats everything else (no nOrdNo, an "error"/"Error"
key, a non-dict response, a raised exception) as failed/uncertain. It
NEVER assumes acceptance from absence of an error, only from presence of
a real order id. This is a deliberately conservative reading given the
originally-unverifiable failure-shape: erring toward "did not place" is
the safe direction for real money. As of 2026-09-08 this account DOES
have real rows to inspect (see "Real fill confirmation" below), so
acceptance is no longer the end of the story - see that section.

Because of that same discipline, this module does NOT derive the daily
spend cap from Kotak's own trade_report()/order_report() - main.py
tracks that from its OWN real_trades SQLite table instead, populated at
order-attempt time using verified/confirmed data (see "Real fill
confirmation" below), sidestepping any need to trust an unverified
external response shape for risk-cap enforcement.

CNC (cash, no leverage) is used for both entry and exit - never
MIS/NRML/MTF - so the real cash-equity notional actually spent is
exactly quantity * price with no margin multiplier, keeping the daily
cap meaningful in the currency it was set in (real rupees), not a
margin-inflated exposure.

--- Real fill confirmation (2026-09-08) ---------------------------------------
Explicit user findings, both 2026-09-08: (1) real SL orders were coming
back REJECTED with no reason ever surfaced (see the SL section below) -
this module had NEVER once looked past nOrdNo-acceptance to an order's
actual final status; (2) "the exact buy or sell price vary due to gap in
time of execution... resync data ... to match all decision making based
on execution data" - entry_price (and, before the qty fix below, qty
too) had been the CALLER's pre-trade REQUEST (an estimated pre-fill
LTP), never Kotak's own confirmed fill data, even though order_report()
has always had the real fldQty/avgPrc/ordSt fields to read this from.

_confirm_order_status() is now the ONE place that follow-up-checks a
just-placed order's real status (used by place_real_entry, place_real_exit,
AND place_real_stop_loss below) - a single order_report(order_id) call
right after placement. "rejected" always overrides the earlier nOrdNo
acceptance (surfaced with Kotak's own rejRsn/rejShortDesc text). Anything
else (complete, open, or the report call itself failing) is treated as
accepted-and-trust-the-fill-data-if-present - a market CNC cash-equity
order on this account has, in every real fill observed so far, already
shown a populated avgPrc/fldQty by the time this follow-up call runs; a
still-open order (a genuine possibility this module does not poll or
wait for) falls back to the caller's own pre-trade estimate rather than
blocking - never worse than this module's old, permanent behavior.

--- Real order quantity (2026-09-08) -------------------------------------
place_real_entry no longer hardcodes quantity="1" ("fixed in this first
version" - that was Stage 3 v1's original, deliberately-conservative
starting point, now superseded). Explicit user instruction: "Qty should
be same as you pick in render. No hard coding needed" - the caller
(main.py's _maybe_place_real_entry) now passes the SAME qty the paper
engine's own position-sizing computed for this signal (signal_state.qty),
capped by real affordability (available real capital AND the remaining
real_daily_cap_inr budget) before it ever reaches this module - this
module places whatever qty it is given, unconditionally; it does not
re-derive or re-cap it.

--- Real resting stop-loss orders (2026-09-07) -------------------------------
Explicit user instruction, from the original complaint list ("share stop-
loss/trailing-stop to Kotak", "update stop-loss to Kotak on trigger"),
re-confirmed 2026-09-07 ("Yes, build it") after being asked directly:
until now, this bot's own "stop_loss" only ever lived in signal_state and
was enforced by _auto_signal_core polling price once per scheduler tick -
if Render's process was down or slow between ticks, a real position could
blow through its stop with nothing resting at the broker to catch it.

place_real_stop_loss places a REAL resting sell order at Kotak the
moment a real position opens, so the stop fires at the exchange itself,
independent of this app's own uptime. cancel_real_order lets the caller
(main.py) cancel that resting order before either replacing it at a
trailed-up trigger price or closing the position outright via
place_real_exit - a stale resting SL left behind after the position is
already closed would otherwise sit as a dangling sell order with nothing
left to sell.

order_type="SL" (stop-loss LIMIT), NOT "SL-M" (stop-loss market) -
changed 2026-09-08. BUG found live via the new /kotak-neo/order-report
diagnostic endpoint (explicit user finding: real SL sell orders on
AGI/AGL showing REJECTED in the Kotak app, 0/1 shares filled, no reason
ever surfaced by this codebase): EVERY SL-M order this function ever
placed came back nOrdNo-accepted (so place_real_entry logged it as "SL
resting", and real_positions.sl_order_id got set) but was then silently
RMS-REJECTED moments later with rejRsn "Market order with Algo Id not
allowed" - Kotak's algo/API order tag (algId, assigned to every order
this app places) blocks pure MARKET-priced orders, and SL-M is
fundamentally a market order once triggered. Net effect: real positions
had ZERO working resting stop-loss at the broker this whole time, while
the app's own state believed otherwise. "SL" (a LIMIT order that only
activates once trigger_price is touched) is not a bare market order and
is not subject to that same block - order_type "SL" and
req_data_validation.price_required_order_types (both confirmed from the
SDK's own settings.py source, 2026-09-08) show "SL" is one of the two
order types that REQUIRE a positive `price` in addition to trigger_price
(unlike "SL-M", which needs only trigger_price).

price (the limit) is set 1% below trigger_price for this SELL order -
once triggered, the sell only fills at that price or better (higher);
too tight a gap risks a no-fill in a fast-moving/gapping market (the
classic SL-vs-SL-M tradeoff), but a working limit stop that might
occasionally miss a fast gap is a large improvement over the SL-M this
replaces, which was rejected outright, every time, with NO stop resting
at all. Tick-size alignment is NOT verified (this function has no
tick-size input) - a rejection for that specific reason would show up
distinctly in _confirm_order_status's result and is a known, documented
gap, not a silent one.

--- Real resting target (profit-booking) orders (2026-09-08) -----------------
Explicit user instruction: "place the target you have planned for each
trade so that it can be booked once reached" - mirrors the resting-SL
reasoning above for the OTHER side of the trade: until now, the paper
engine's own target price only ever lived in signal_state and was
enforced by the same once-per-tick poll (last_close >= row["target"] in
main.py's _auto_signal_core) - a favorable move that happened and
reversed between two ticks (or while Render's process was down/slow)
could be missed entirely, same exposure the resting SL was built to
close on the loss side.

place_real_target places a REAL resting LIMIT sell (order_type "L", no
trigger_price - this is a plain limit order, not a stop) at the paper
engine's target price, the moment a real position opens (see main.py's
_maybe_place_real_entry, right after the SL leg). A bare "L" limit sell
was never implicated in the algo-tag MARKET-order block that broke SL-M
(see place_real_stop_loss's own docstring) - every bot-placed real SELL
observed on this account with order_type "L" has gone through cleanly,
so no analogous rejection is expected here.

Unlike the SL leg, the target price does NOT trail/change over the
trade's life (the paper engine's own "target" is fixed at entry - only
"stop_loss" ratchets), so there is no per-tick replace logic for this
order the way _maybe_sync_real_stop_loss replaces the SL. Whichever leg
fires first (SL or target) closing the real position, the OTHER resting
order must be cancelled so it doesn't sit orphaned - see main.py's
_maybe_place_real_exit, which now cancels both sl_order_id and
target_order_id before selling.

Deliberately NOT retried on a later tick if placement fails (unlike the
SL leg's own per-tick replace in main.py's _maybe_sync_real_stop_loss) -
a failed placement is logged and left for a human/reconcile pass to
notice, same discipline as every other known-and-documented gap in this
module.

cancel_existing_resting_target (2026-09-21, explicit user instruction:
"before placing next order when one entered position there and one same
next order of same asset in order book then first check which order
there... cancel that from order book and then validate and then place
new order") - the target-side mirror of cancel_existing_resting_sl below,
for the exact same lost-tracking gap (a restart landing between "a
target got placed" and the next journal-sync snapshot capturing its
target_order_id restores the position with target_order_id back to NULL
even though a real resting order still exists at Kotak). A blind sweep-
and-cancel of every resting "L" limit sell for a symbol WOULD risk
catching a genuine MANUAL limit order the user placed directly at Kotak
(this account trades manually too) - the exact reason this function
didn't exist for a long time. What makes it safe now: every order this
app itself places carries Kotak's own algo-order tag (ordSrc
"ADMINCPPAPI_NEOTRADEAPI", algId not "NA"/blank - confirmed live,
distinct from a manual/mobile order's ordSrc "ADMINCPPAPI_MOB"/algId
"NA", same tag main.py's own reconcile-adopt logic already trusts), so
this sweep filters on that tag too, not just symbol+side+order-type -
only ever cancels an order THIS app itself placed, never a manual one.
"""
import threading
import time

import kotak_neo
import instance_lease  # noqa: E402  B-1648

# Shared by cancel_existing_resting_sl/cancel_existing_resting_target - an
# order in any of these statuses is already done (filled/dead), nothing to
# cancel.
_TERMINAL_ORDER_STATUSES = {"complete", "rejected", "cancelled", "cancelled by user", "cancelledbyuser", "expired"}


def is_triggered_stop_row(row, side) -> bool:
    """B-1556: a stop that has TRIGGERED at Kotak stays in the order book as a working order but no longer carries prcTp
    SL/SL-M (COCHINSHIP 2026-11-11). It keeps its trigger price, which a plain target limit does not. Such an order is an
    exit already in progress: it protects the position and must never draw a second exit order on top of it."""
    if str(row.get("trnsTp", "")).upper() != side or str(row.get("prcTp", "")).upper() in ("SL", "SL-M"):
        return False
    if str(row.get("ordSt", row.get("stat", ""))).strip().lower() in _TERMINAL_ORDER_STATUSES or not row.get("nOrdNo"):
        return False
    try:
        return float(row.get("trgPrc") or 0) > 0
    except (TypeError, ValueError):
        return False


# B-1448 (2026-11-02): 155 Kotak orders had no app log row, mostly rejected SL retries: the callers log a failed
# SL with order_id=None (a rejected result carries `rejected_order_id`, not `order_id`), so the reconcile's
# order-id match never found them. Every send this module makes (place, cancel) now reports its outcome, with the
# Kotak order id and a reason, to a sink main.py registers (it writes real_order_events). The sink is called, never
# the database directly, so this module stays DB-free. Which orders are sent is unchanged.
_SEND_SINK = None
_REPEAT_WINDOW_S = 300.0
_LAST_REJECTION: dict = {}  # (trdSym, leg, short reject text) -> (first_ts, count)


def _prune_last_rejection(now: float) -> None:
    """B-1998: drop entries whose repeat window has passed. An expired entry behaves exactly like a missing one
    (both start a fresh (now, 1) window), so this changes no report; it only stops the dict growing all day."""
    for k in [k for k, v in _LAST_REJECTION.items() if now - v[0] > _REPEAT_WINDOW_S]:
        _LAST_REJECTION.pop(k, None)


def set_order_send_sink(fn) -> None:
    global _SEND_SINK
    _SEND_SINK = fn


def _symbol_from_trdsym(trdsym):
    if not trdsym:
        return None
    t = str(trdsym)
    return t.rsplit("-", 1)[0] + ".NS" if t.endswith(("-EQ", "-BE", "-BZ", "-SM", "-ST")) else t


def _report_send(leg: str, purpose: str, trdsym, res, order_id_hint=None) -> None:
    """Hand one send outcome to the sink: placed / rejected (with Kotak's reason) / error. A login failure is
    not a send (nothing reached Kotak), so it is not reported. A rejection repeating for the same symbol, leg and
    reason within _REPEAT_WINDOW_S is still reported (each one is a real Kotak order) with a compact detail."""
    try:
        if not isinstance(res, dict):
            return
        detail = str(res.get("detail") or "")
        rej_oid = res.get("rejected_order_id")
        if not res.get("ok") and (detail.startswith("login failed") or detail.startswith("precheck failed")):
            # B-1322: nothing reached Kotak (no token / a pre-send check refused the order), so there is no Kotak
            # row either; without this the attempt left no trace at all (JIOFIN 21 Oct). One row per symbol, leg
            # and cause per _REPEAT_WINDOW_S, so a token outage does not flood the log.
            not_sent = "login" if detail.startswith("login failed") else "precheck"
            key = (str(trdsym), leg, not_sent + detail[:60])
            now = time.time()
            first, cnt = _LAST_REJECTION.get(key, (0.0, 0))
            if cnt and now - first <= _REPEAT_WINDOW_S:
                _LAST_REJECTION[key] = (first, cnt + 1)
                return
            _prune_last_rejection(now)
            _LAST_REJECTION[key] = (now, 1)
            sink = _SEND_SINK
            if sink is not None:
                sink({"symbol": _symbol_from_trdsym(trdsym), "kotak_trading_symbol": trdsym, "leg": leg,
                      "event": "kotak_login_failed" if not_sent == "login" else "sl_precheck_failed",
                      "order_id": None, "new_state": "not sent", "detail": detail[:200],
                      "reason": f"{purpose}; NOT sent to Kotak ({'Kotak login failed' if not_sent == 'login' else 'pre-send check refused it'})",
                      "immediate": True, "ts": now})
            return
        if res.get("ok"):
            oid = res.get("order_id") or order_id_hint
            event, state = ("kotak_cancelled", "cancel accepted") if leg == "cancel" else ("kotak_placed", "accepted")
            reason = f"{purpose}; Kotak accepted it"
            extra = [f"{k}={res.get(k)}" for k in ("trigger_price", "target_price", "limit_price", "band_clamped_from")
                     if res.get(k) is not None]
            if res.get("adopted_after_lost_ack"):
                extra.append("ack lost; adopted the live order from Kotak's order book")
            info = " ".join(extra) or None
            immediate = False
        elif res.get("waiting_at_circuit") and res.get("order_id"):  # B-2329
            oid, event, state, immediate = str(res["order_id"]), "kotak_placed", "accepted, waiting at the circuit", False
            reason, info = f"{purpose}; the market order was refused, a limit at the circuit waits at Kotak", f"limit_price={res['waiting_at_circuit']}"
        elif rej_oid:
            oid, event, state = str(rej_oid), "kotak_rejected", "rejected"
            rej = detail.split("rejected:", 1)[-1].strip() if "rejected:" in detail else detail
            key = (str(trdsym), leg, rej[:60])
            now = time.time()
            first, cnt = _LAST_REJECTION.get(key, (0.0, 0))
            if cnt and now - first <= _REPEAT_WINDOW_S:
                cnt += 1
                _LAST_REJECTION[key] = (first, cnt)
                info = f"repeat #{cnt} within {int(_REPEAT_WINDOW_S)}s: {rej[:60]}"
            else:
                _prune_last_rejection(now)
                _LAST_REJECTION[key] = (now, 1)
                info = f"Kotak rejRsn: {rej[:200]}"
            reason = f"{purpose}; Kotak rejected it"
            immediate = True
        else:
            oid = order_id_hint
            if leg == "cancel":
                event, reason = "kotak_cancel_failed", f"{purpose}; Kotak did not accept the cancel"
            else:
                event, reason = "kotak_send_error", f"{purpose}; the send failed before Kotak returned an order id"
            state = "failed"
            info = detail[:200] or None
            immediate = True
        if oid:
            _order_reason_put(str(oid), reason, overwrite=False)  # B-1998: capped + day-pruned like _note_rejected
        sink = _SEND_SINK
        if sink is not None:
            sink({"symbol": _symbol_from_trdsym(trdsym), "kotak_trading_symbol": trdsym, "leg": leg,
                  "event": event, "order_id": str(oid) if oid else None, "new_state": state,
                  "detail": info, "reason": reason, "immediate": immediate, "ts": time.time()})
    except Exception as e:  # noqa: BLE001 - logging must never break an order path
        print(f"[order_log] B-1448 send report failed (non-fatal): {e}")


# B-1557 (2026-11-10 live: Kotak "ADAPTER is down" on every order 09:15-15:15 IST; ~5,600 SL retries, ~every 30 s per
# symbol, tripped Kotak's login throttle "too many request received"). A broker-wide outage = the outage marker on
# sends for >= BROKER_OUTAGE_MIN_SYMBOLS distinct symbols within BROKER_OUTAGE_WINDOW_S with no successful send since.
# While it lasts, a stop-loss send for a symbol that itself hit the marker < BROKER_OUTAGE_SL_BACKOFF_S ago is not sent
# (60 s, well inside the 5-min protection guarantee). Every symbol's first attempt is always sent, and the first
# accepted send of any kind clears the outage at once (normal cadence resumes).
BROKER_OUTAGE_MARKERS = ("adapter is down", "too many request")
BROKER_OUTAGE_MIN_SYMBOLS = 2
BROKER_OUTAGE_WINDOW_S = 300.0
BROKER_OUTAGE_SL_BACKOFF_S = 60.0
_SL_LEGS = ("sl", "short_sl", "fo_sl")
_OUTAGE_FAILS: dict = {}   # trdSym -> ts of its latest outage-marker failure
_OUTAGE_STATE: dict = {"since": None, "skipped": 0, "last_detail": None}


def _is_outage_detail(res) -> bool:
    if not isinstance(res, dict) or res.get("ok"):
        return False
    d = str(res.get("detail") or "").lower()
    return any(m in d for m in BROKER_OUTAGE_MARKERS)


def broker_outage_active(now=None) -> bool:
    now = time.time() if now is None else now
    return sum(1 for t in _OUTAGE_FAILS.values() if now - t <= BROKER_OUTAGE_WINDOW_S) >= BROKER_OUTAGE_MIN_SYMBOLS


def broker_outage_status() -> dict:
    """Read-only state for /real-protection-status and the dashboard banner."""
    active = broker_outage_active()
    return {"active": active, "since_ts": _OUTAGE_STATE["since"] if active else None,
            "symbols": sorted(_OUTAGE_FAILS) if active else [], "sl_sends_backed_off": _OUTAGE_STATE["skipped"],
            "last_detail": _OUTAGE_STATE["last_detail"] if active else None,
            "sl_retry_backoff_s": BROKER_OUTAGE_SL_BACKOFF_S}


def _outage_note(trdsym, res) -> None:
    if not isinstance(res, dict):
        return
    if res.get("ok"):
        if _OUTAGE_FAILS or _OUTAGE_STATE["since"]:
            if _OUTAGE_STATE["since"]:
                print(f"[REAL] B-1557 broker outage CLEARED: {trdsym} send accepted; SL retries back to normal cadence")
            _OUTAGE_FAILS.clear()
            _OUTAGE_STATE.update(since=None, skipped=0, last_detail=None)
        return
    if not _is_outage_detail(res):
        return
    was = broker_outage_active()
    _OUTAGE_FAILS[str(trdsym)] = time.time()
    _OUTAGE_STATE["last_detail"] = str(res.get("detail") or "")[:200]
    if not was and broker_outage_active():
        _OUTAGE_STATE["since"] = time.time()
        msg = (f"BROKER-WIDE OUTAGE: Kotak refused sends for {len(_OUTAGE_FAILS)} symbols "
               f"({_OUTAGE_STATE['last_detail'][:80]}); SL retries per symbol backed off to {int(BROKER_OUTAGE_SL_BACKOFF_S)}s")
        print(f"[REAL] B-1557 {msg}")
        sink = _SEND_SINK
        if sink is not None:
            try:
                sink({"symbol": None, "kotak_trading_symbol": None, "leg": "broker", "event": "broker_outage_detected",
                      "order_id": None, "new_state": "outage", "detail": _OUTAGE_STATE["last_detail"],
                      "reason": msg, "immediate": True, "ts": time.time()})
            except Exception as e:  # noqa: BLE001
                print(f"[order_log] B-1557 outage report failed (non-fatal): {e}")


def _outage_backoff_result(leg: str, trdsym):
    """A not-sent result for an SL send during a broker-wide outage, or None to send normally."""
    if leg not in _SL_LEGS or not trdsym:
        return None
    last = _OUTAGE_FAILS.get(str(trdsym))
    if last is None or not broker_outage_active():
        return None
    wait = BROKER_OUTAGE_SL_BACKOFF_S - (time.time() - last)
    if wait <= 0:
        return None
    _OUTAGE_STATE["skipped"] += 1
    return {"ok": False, "order_id": None, "action": "skipped_broker_outage_backoff",
            "detail": f"B-1557: broker-wide outage ({_OUTAGE_STATE['last_detail'] or 'adapter down'}); "
                      f"SL retry for {trdsym} backed off {int(wait)}s more (not sent)", "raw_response": None}


def _records_send(leg: str, purpose: str):
    """Decorator for every function that sends one order to Kotak (first positional arg = the trading symbol,
    or the order id for a cancel). Reports the returned outcome; never changes the result or what is sent
    (B-1557 exception: during a broker-wide outage an SL resend for a symbol that just hit it waits 60 s)."""
    import functools

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            first = args[0] if args else (kwargs.get("kotak_trading_symbol") or kwargs.get("order_id"))
            try:  # B-1648: only the lease-holding instance sends (deploy overlap ran two senders)
                block = instance_lease.order_block_reason()
            except Exception as e:  # noqa: BLE001 - fail-open, as before B-1648
                block = None
                print(f"[REAL] B-1648 lease check failed (non-fatal, sending): {e}")
            if block:
                print(f"[REAL] {leg} {first}: {block}")
                return {"ok": False, "detail": block, "standby_instance": True}
            skip = _outage_backoff_result(leg, first)
            if skip is not None:
                return skip
            res = fn(*args, **kwargs)
            try:
                _outage_note(first if leg != "cancel" else "cancel", res)
            except Exception as e:  # noqa: BLE001 - never break an order path
                print(f"[REAL] B-1557 outage tracking failed (non-fatal): {e}")
            if leg == "cancel":
                _report_send(leg, purpose, None, res, order_id_hint=str(first) if first else None)
            else:
                _report_send(leg, purpose, first, res)
            return res
        return wrapper
    return deco


# B-1987 (2026-12-14 code review): every order-path READ (order_report/positions/holdings) did a full TOTP login of
# its own (login() is fresh unless the 09:15 pin is armed), ~2-3 s each and throttled by Kotak at the open. Reads now
# use kotak_neo.shared_login() (the 10-min shared session the read-only wrappers already use). On a session/auth
# error (reply or exception text), the session is dropped and the read is retried ONCE on a fresh login() - the old
# behaviour, kept as the fallback; any other exception propagates to the caller's existing handling. Order-placing/modify/cancel calls keep login() unchanged.
_SESSION_ERR_MARKERS = ("session", "token", "unauthor", "authenticat", "not logged", "login", "expired", "jwt",
                        "401", "403", "forbidden")


def _is_session_error(resp) -> bool:
    """True when a read reply is an error with no data list and its text names a session/auth problem."""
    if not isinstance(resp, dict) or isinstance(resp.get("data"), list):
        return False
    if not (resp.get("error") or resp.get("Error") or resp.get("errMsg") or resp.get("emsg")
            or str(resp.get("stat", "ok")).lower() not in ("ok", "success")):
        return False
    s = str(resp).lower()
    return any(m in s for m in _SESSION_ERR_MARKERS)


def _kotak_read(method: str, *args, **kwargs):
    """B-1987: one READ-ONLY Kotak call (order_report/positions/holdings) on the shared session, falling back to one
    fresh login() on a session/auth error. Raises what the shared call raised for a non-session exception, or what
    the fresh-login fallback raises."""
    try:
        resp = getattr(kotak_neo.shared_login(), method)(*args, **kwargs)
        if not _is_session_error(resp):
            return resp
        why = f"session error reply: {str(resp)[:120]}"
    except Exception as e:  # noqa: BLE001
        if not any(m in str(e).lower() for m in _SESSION_ERR_MARKERS):
            raise  # a timeout / network error is not a session problem: the caller's own retry/fail-safe handles it
        why = f"shared session raised: {type(e).__name__}: {str(e)[:120]}"
    try:
        kotak_neo.invalidate_session()
    except Exception:  # noqa: BLE001
        pass
    print(f"[REAL] B-1987 {method}: {why}; retrying once on a fresh login")
    return getattr(kotak_neo.login(), method)(*args, **kwargs)


def _confirm_order_status(order_id: str) -> dict:
    """One order_report(order_id) call, right after placement - the only
    way to see whether an accepted order (a valid nOrdNo) was later
    REJECTED, and the only source of the REAL average fill price/filled
    quantity (as opposed to the pre-trade request). See this module's own
    top docstring, "Real fill confirmation", for why this exists.

    Returns {"status": "rejected"|"complete"|<other Kotak ordSt>|"unknown",
    "detail": str|None, "avg_price": float|None, "filled_qty": float|None,
    "row": dict|None}. Never raises - a failure to even reach Kotak here
    returns status "unknown" (not "rejected") so a transient report-API
    hiccup can never be mistaken for an actual rejection."""
    try:
        report = _kotak_read("order_report", order_id=str(order_id))  # B-1987: shared read session
        rows = report.get("data") if isinstance(report, dict) else None
        row = next((r for r in (rows or []) if str(r.get("nOrdNo")) == str(order_id)), None)
    except Exception as e:
        return {"status": "unknown", "detail": f"order_report raised: {e}",
                "avg_price": None, "filled_qty": None, "row": None}

    if not row:
        return {"status": "unknown", "detail": "order id not found in order book",
                "avg_price": None, "filled_qty": None, "row": None}

    ord_st = str(row.get("ordSt", "")).lower()
    avg_price = None
    try:
        avg_price = float(row.get("avgPrc")) if row.get("avgPrc") not in (None, "", "0.00") else None
    except (TypeError, ValueError):
        pass
    filled_qty = None
    try:
        filled_qty = float(row.get("fldQty")) if row.get("fldQty") not in (None, "") else None
    except (TypeError, ValueError):
        pass

    if ord_st == "rejected":
        reason = row.get("rejRsn") or row.get("rejShortDesc") or "rejected (no reason returned)"
        return {"status": "rejected", "detail": reason, "avg_price": avg_price,
                "filled_qty": filled_qty, "row": row}
    return {"status": ord_st or "unknown", "detail": None, "avg_price": avg_price,
            "filled_qty": filled_qty, "row": row}


def _long_product(product) -> str:
    """B-1578 (BDL 2026-11-12: target SELL rejected 'No Holdings Present' because the intraday
    buy was CNC). Long-side legs carry the product of the position they belong to: MIS for an
    intraday buy-engine row, CNC for swing/delivery. Anything else falls back to CNC, the
    pre-B-1578 behaviour, so a bad value can never send an order Kotak would not expect."""
    p = str(product or "CNC").upper()
    return p if p in ("CNC", "MIS") else "CNC"


def _product_kw(product) -> dict:
    """B-1578: kwargs to forward a long-side product. Empty for CNC, so every swing/delivery call stays exactly the
    pre-B-1578 call; {"product": "MIS"} only for an intraday buy-engine row."""
    p = _long_product(product)
    return {} if p == "CNC" else {"product": p}


def prod_class(value):
    """B-2026: Kotak product class of a row (dict with `prod`) or a product string: "MIS" for intraday (MIS,
    INTRADAY), "CNC" for anything else (CNC, NRML, MTF), None when the row carries no product at all."""
    p = value.get("prod") if isinstance(value, dict) else value
    p = str(p or "").strip().upper()
    if not p:
        return None
    return "MIS" if p in ("MIS", "INTRADAY") else "CNC"


def prod_match(row, product) -> bool:
    """B-2026 (one stock may be held as CNC and MIS at once): True when `product` is None (the pre-B-2026
    whole-symbol behaviour), when the row has no product field (unknown: never excluded), or when the row's
    product class equals `product`'s. CNC against CNC, MIS against MIS."""
    if not product:
        return True
    rp = prod_class(row)
    return rp is None or rp == prod_class(product)


def close_client():
    """B-2088 (22-Dec 09:27:39 IST, LAURUSLABS): the session for an order that CLOSES a position. A fresh login() first, as
    always; when Kotak refuses that login ("too many request received") the shared read session (at most 10 min old) is used
    instead of giving the exit up. Raises the login error when there is no usable shared session either."""
    try:
        return kotak_neo.login()
    except Exception as e:  # noqa: BLE001
        try:
            client = kotak_neo.shared_login()
        except Exception:  # noqa: BLE001
            raise e from None
        print(f"[REAL] B-2088 login refused for a closing order ({str(e)[:120]}); sending on the shared session")
        return client


@_records_send("entry", "real market BUY entry")
def place_real_entry(kotak_trading_symbol: str, qty: int, ltp: float, product: str = "CNC") -> dict:
    """Places a REAL market BUY for `qty` shares via Kotak Neo, CNC, on
    nse_cm. Never raises - every failure path (login failure, an
    exception from place_order itself, an unrecognized response) returns
    {"ok": False, "detail": ...} instead, so a Kotak-side hiccup can
    never propagate out of this module and disturb the caller's own
    scheduler tick (paper trading included).

    kotak_trading_symbol must be Kotak's own real trading-symbol string
    (e.g. "RELIANCE-EQ") - sourced from kotak_live_feed's already-
    resolved, already-verified real instrument tokens, never guessed or
    derived from the Yahoo ticker. `qty` is the caller's already-decided,
    already-affordability-capped share count (see this module's top
    docstring, "Real order quantity") - this function does not second-
    guess it.

    On success, makes one follow-up _confirm_order_status call (see "Real
    fill confirmation" above): a confirmed "rejected" overrides the
    earlier acceptance and returns ok=False with Kotak's own reason;
    otherwise returns the REAL avg_price/filled_qty when Kotak has them
    yet (fill_price_confirmed=True), falling back to the caller's `ltp`/
    `qty` estimate when it doesn't (fill_price_confirmed=False) rather
    than blocking on an order that simply hasn't finished reporting."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=_long_product(product),  # B-1578
            price="0",
            order_type="MKT",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="B",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)

    fill_confirmed = status["avg_price"] is not None and status["filled_qty"] is not None
    return {
        "ok": True, "order_id": str(order_id), "raw_response": resp,
        "qty": status["filled_qty"] if fill_confirmed else qty,
        "fill_price": status["avg_price"] if fill_confirmed else ltp,
        "fill_price_confirmed": fill_confirmed,
        "requested_qty": qty, "est_price": ltp,
    }


@_records_send("short_entry", "real market SELL-to-open short entry")
def place_real_short_entry(kotak_trading_symbol: str, qty: int, ltp: float, product: str = "MIS") -> dict:
    """Places a REAL market SELL-TO-OPEN for `qty` shares via Kotak Neo -
    the short mirror of place_real_entry (2026-09-29, explicit user
    instruction to implement short selling). Same never-raises /
    rejection-confirmed discipline; only two things differ from
    place_real_entry: transaction_type="S" (sell to open, not buy) and
    product="MIS" instead of "CNC" - a naked equity short cannot be held
    overnight (no shares to deliver at T+1 settlement without a
    borrow this codebase has no mechanism for), so MIS's own broker-
    enforced mandatory same-day square-off is the correct, and only
    sound, product type here - it is not an arbitrary choice.

    No short-sell-eligibility pre-check is performed here (explicit user
    decision 2026-09-29, given the tradeoff: NSE Trade-to-Trade series
    stocks cannot legally be sold short intraday and this codebase has no
    T2T membership data source) - an ineligible symbol is expected to be
    rejected by Kotak's own RMS, surfaced via the same _confirm_order_status
    rejection path place_real_entry already uses, not silently placed.
    """
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=product,
            price="0",
            order_type="MKT",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="S",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)

    fill_confirmed = status["avg_price"] is not None and status["filled_qty"] is not None
    return {
        "ok": True, "order_id": str(order_id), "raw_response": resp,
        "qty": status["filled_qty"] if fill_confirmed else qty,
        "fill_price": status["avg_price"] if fill_confirmed else ltp,
        "fill_price_confirmed": fill_confirmed,
        "requested_qty": qty, "est_price": ltp,
    }


def _place_day_limit(kotak_trading_symbol: str, qty: int, limit_price: float, side: str, product: str, closing: bool = False) -> dict:
    """B-1949: one DAY LIMIT order at `limit_price` (tick-rounded here, at the Kotak boundary). Same never-raises /
    rejection-confirmed discipline as place_real_entry. Returns ok, order_id, limit_price and the first status read;
    a resting (unfilled) order is ok=True - the caller's poller reads the fresh order report for the fill."""
    try:
        client = close_client() if closing else kotak_neo.login()  # B-2329: a closing order survives a refused login (B-2088)
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}
    limit = _round_to_tick(float(limit_price), _tick_size_for(kotak_trading_symbol))
    if limit <= 0:
        return {"ok": False, "detail": f"precheck failed: limit price {limit_price!r} is not positive"}
    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=product,
            price=str(limit),
            order_type="L",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type=side,
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}
    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}
    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)
    return {"ok": True, "order_id": str(order_id), "raw_response": resp, "limit_price": limit,
            "status": status["status"], "filled_qty": status["filled_qty"], "avg_price": status["avg_price"],
            "requested_qty": qty}


@_records_send("entry", "real DAY LIMIT BUY entry resting at the signal price (B-1949)")
def place_real_limit_entry(kotak_trading_symbol: str, qty: int, limit_price: float, product: str = "CNC") -> dict:
    """B-1949: the swing long's DAY LIMIT BUY at the signal entry price, used when the live price ran away > the
    entry tolerance the adverse way. Same product rule as place_real_entry (B-1578). Never raises."""
    return _place_day_limit(kotak_trading_symbol, qty, limit_price, "B", _long_product(product))


@_records_send("short_entry", "real DAY LIMIT SELL-to-open short entry resting at the signal price (B-1949)")
def place_real_short_limit_entry(kotak_trading_symbol: str, qty: int, limit_price: float, product: str = "MIS") -> dict:
    """B-1949: the short mirror of place_real_limit_entry (SELL to open, caller's product as place_real_short_entry)."""
    return _place_day_limit(kotak_trading_symbol, qty, limit_price, "S", product)


def limit_order_status(order_id: str) -> dict:
    """B-1949: a FRESH order-report read for a resting limit (never a cached field); see _confirm_order_status."""
    return _confirm_order_status(order_id)


def cancel_limit_entry(order_id: str) -> dict:
    """B-1949: cancel a resting limit entry by order id. Goes through cancel_real_order, so the send is recorded
    (B-1557 sink) exactly once. Never raises."""
    return cancel_real_order(order_id)


def round_limit_price(kotak_trading_symbol: str, price: float) -> float:
    """B-1949: the signal entry price rounded to the symbol's tick, so sizing uses the price the order rests at."""
    return _round_to_tick(float(price), _tick_size_for(kotak_trading_symbol))


# B-2329 (CUPID 1-Jan-2027 09:47-10:07 IST): Kotak sends a market order as a limit 1% past the last price. Near a circuit that
# price is outside the day's range, so every close was refused and the short stood with no stop (none can rest past the circuit
# either). The refusal names the range: the close is sent again at once as a DAY limit at the circuit itself, the best price a
# close can offer today, and stays in the queue. Until Kotak shows it filled the close is NOT confirmed (ok=False): the callers
# keep their row, and the next pass leaves the waiting order alone (_waiting_circuit_close) so it keeps its place.
CIRCUIT_CLOSE_CONFIRM_TRIES = 3
CIRCUIT_CLOSE_CONFIRM_SLEEP_S = 1.0
CIRCUIT_CLOSE_NO_PRICE_S = 300.0  # no live price for this long: cancel and send afresh rather than trust an old limit
_CIRCUIT_CLOSES: dict = {}  # (trdSym, close side) -> {"order_id", "price", "qty", "product", "ts", "day"}


def _close_at_circuit(kotak_trading_symbol: str, qty: int, side: str, product: str, refused: dict) -> dict:
    """`refused` = the market close Kotak just rejected. Anything but a refusal that names the price range comes back as it is."""
    import math
    if not refused.get("rejected_order_id") or not _KOTAK_BAND_RE.search(str(refused.get("detail") or "")):
        return refused
    band = _kotak_band(kotak_trading_symbol, refused["detail"])
    if not band:
        return refused
    tick = _tick_size_for(kotak_trading_symbol) or 0.05
    price = round((math.floor(band[1] / tick + 1e-6) if side == "B" else math.ceil(band[0] / tick - 1e-6)) * tick, 2)
    _note_rejected(refused, f"market close refused outside the day's range Rs{band[0]:.2f}-{band[1]:.2f}; sent again as a limit at Rs{price:.2f} (B-2329)")
    res = _place_day_limit(kotak_trading_symbol, qty, price, side, product, closing=True)
    if not res.get("ok"):
        return dict(res, detail=f"{refused['detail']} | limit at the circuit Rs{price:.2f} (B-2329) also failed: {res.get('detail')}")
    oid, st = res["order_id"], {"status": res.get("status"), "filled_qty": res.get("filled_qty"), "avg_price": res.get("avg_price"), "detail": None}
    for _ in range(CIRCUIT_CLOSE_CONFIRM_TRIES - 1):
        if st["status"] in _TERMINAL_ORDER_STATUSES:
            break
        time.sleep(CIRCUIT_CLOSE_CONFIRM_SLEEP_S)
        st = _confirm_order_status(oid)
    filled = int(st.get("filled_qty") or 0)
    if st["status"] == "rejected":
        return _rejected_result(oid, st, res.get("raw_response"))
    if st["status"] == "complete" and filled >= int(qty):
        return {"ok": True, "order_id": oid, "raw_response": res.get("raw_response"), "qty": st["filled_qty"], "fill_price": st["avg_price"],
                "fill_price_confirmed": st["avg_price"] is not None, "requested_qty": qty, "limit_price": price}
    _CIRCUIT_CLOSES[(kotak_trading_symbol, side)] = {"order_id": oid, "price": price, "qty": int(qty), "product": product, "ts": time.time(), "day": _ist_day()}
    _order_reason_put(oid, f"close waiting as a limit at the circuit Rs{price:.2f} after the market order was refused (B-2329)")
    return {"ok": False, "order_id": oid, "waiting_at_circuit": price, "filled_qty": filled, "raw_response": res.get("raw_response"),
            "detail": f"market close refused outside the day's range; limit order {oid} for {qty} at the circuit Rs{price:.2f} is with Kotak, "
                      f"{filled} filled so far (B-2329)"}


def _is_circuit_close_row(row) -> bool:
    """This order-book row is a close of ours that waits at the circuit (_close_at_circuit)."""
    e = _CIRCUIT_CLOSES.get((row.get("trdSym"), str(row.get("trnsTp", "")).upper()))
    return bool(e) and e["day"] == _ist_day() and str(row.get("nOrdNo")) == e["order_id"]


def _waiting_circuit_close(kotak_trading_symbol: str, side: str, exit_qty: int):
    """B-2329: called before a new close cancels the open orders. A "not ok" answer (the caller then sends nothing) while our own
    limit at the circuit still waits for at least this quantity and can still fill; else None. Once the price has passed the limit
    (the exchange widened the circuit) the order is out of reach: None, so it is cancelled and a new close is sent."""
    e = _CIRCUIT_CLOSES.get((kotak_trading_symbol, side))
    if not e:
        return None
    if e["day"] == _ist_day() and e["qty"] >= int(exit_qty):
        ltp = _fresh_ltp(kotak_trading_symbol)
        reach = (time.time() - e["ts"] < CIRCUIT_CLOSE_NO_PRICE_S if ltp is None
                 else ltp <= e["price"] + 1e-6 if side == "B" else ltp >= e["price"] - 1e-6)
        if reach:
            try:
                rows = order_rows_from_report(_kotak_read("order_report"))
            except Exception:  # noqa: BLE001
                rows = None
            if rows is None:
                return {"ok": False, "cancelled": [], "remaining": None, "detail": "could not read order book while a close waits at the circuit (B-2329)"}
            if any(isinstance(r, dict) and _is_circuit_close_row(r) and r.get("trdSym") == kotak_trading_symbol
                   and str(r.get("ordSt", "")).strip().lower() not in _TERMINAL_ORDER_STATUSES for r in rows):
                return {"ok": False, "cancelled": [], "remaining": [e["order_id"]], "waiting_at_circuit": e["price"],
                        "detail": f"the close already waits at Kotak as a limit at the circuit Rs{e['price']:.2f}; left in the queue (B-2329)"}
    _CIRCUIT_CLOSES.pop((kotak_trading_symbol, side), None)
    return None


def _close_with_in_flight_note(kotak_trading_symbol: str, close_side: str, qty: int, send) -> dict:
    """B-1581: a market close is sent under the symbol's stop lock with the in-flight note set first, so no stop
    placement can interleave with it; the note keeps the order id on success and is dropped on any failure."""
    with _sl_symbol_lock(kotak_trading_symbol):
        note_exit_in_flight(kotak_trading_symbol, close_side, qty)
        try:
            res = send()
        except Exception:
            clear_exit_in_flight(kotak_trading_symbol, close_side)
            raise
        if res.get("ok") and res.get("order_id"):
            note_exit_in_flight(kotak_trading_symbol, close_side, qty, res["order_id"])
        else:
            clear_exit_in_flight(kotak_trading_symbol, close_side)
        return res


def _marks_close_in_flight(close_side: str):
    """Decorator form of _close_with_in_flight_note (keeps the order body, and its source, in the public function)."""
    import functools

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(kotak_trading_symbol, qty, *a, **k):
            return _close_with_in_flight_note(kotak_trading_symbol, close_side, qty,
                                              lambda: fn(kotak_trading_symbol, qty, *a, **k))
        return wrapper
    return deco


@_records_send("short_cover", "real market BUY-to-cover short exit")
@_marks_close_in_flight("B")
def place_real_short_cover(kotak_trading_symbol: str, qty: int, product: str = "MIS") -> dict:
    """Places a REAL market BUY-TO-COVER to close a real short position,
    MIS, on nse_cm - the short mirror of place_real_exit. Same never-
    raises / rejection-confirmed discipline, and deliberately has NO gate
    of its own for the exact same reason place_real_exit doesn't: closing
    an already-open real short must never be blocked by the entry kill
    switch - an unmanaged open short is more dangerous than covering it,
    doubly so given a short's open-ended loss potential."""
    try:
        client = close_client()  # B-2088
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=product,
            price="0",
            order_type="MKT",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="B",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _close_at_circuit(kotak_trading_symbol, qty, "B", product, _rejected_result(order_id, status, resp))  # B-2329

    fill_confirmed = status["avg_price"] is not None and status["filled_qty"] is not None
    return {
        "ok": True, "order_id": str(order_id), "raw_response": resp,
        "qty": status["filled_qty"] if fill_confirmed else qty,
        "fill_price": status["avg_price"] if fill_confirmed else None,
        "fill_price_confirmed": fill_confirmed,
        "requested_qty": qty,
    }


@_records_send("exit", "real market SELL exit")
@_marks_close_in_flight("S")
def place_real_exit(kotak_trading_symbol: str, qty: int, product: str = "CNC") -> dict:
    """Places a REAL market SELL to close a real position, CNC, on
    nse_cm. Same never-raises / rejection-confirmed discipline as
    place_real_entry - see its docstring, including the follow-up
    _confirm_order_status call and its fill_price/fill_price_confirmed
    fields.

    Deliberately has NO gate of its own (no is_real_trading_enabled
    check) - closing an already-open real position must never be
    blocked by the same switch that gates new entries; leaving a real
    position unmanaged is more dangerous than closing it. The caller
    (main.py's _maybe_place_real_exit) only calls this when a real
    position genuinely exists to close.
    """
    try:
        client = close_client()  # B-2088
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=_long_product(product),  # B-1578
            price="0",
            order_type="MKT",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="S",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _close_at_circuit(kotak_trading_symbol, qty, "S", _long_product(product), _rejected_result(order_id, status, resp))  # B-2329

    fill_confirmed = status["avg_price"] is not None and status["filled_qty"] is not None
    return {
        "ok": True, "order_id": str(order_id), "raw_response": resp,
        "qty": status["filled_qty"] if fill_confirmed else qty,
        "fill_price": status["avg_price"] if fill_confirmed else None,
        "fill_price_confirmed": fill_confirmed,
        "requested_qty": qty,
    }


def cancel_existing_resting_sl(kotak_trading_symbol: str, product: str = None) -> dict:
    """Safety net for a stale/lost sl_order_id in main.py's own
    real_positions tracking - found live 2026-09-08, explicit user
    finding (screenshot): TWO live resting SL sell orders for the same
    1-share AGL position, same trigger/limit price, 11 minutes apart.
    Root cause: real_positions is SQLite, wiped on every Render restart
    like every other table here, and is only as fresh as the last
    journal-sync snapshot (state/real_positions.json) - a restart landing
    between "an SL got placed" and "the next snapshot captured its
    sl_order_id" restores the position with sl_order_id back to NULL even
    though a real resting order still exists at Kotak. The next tick's
    retry-when-no-SL-is-resting path (main.py's _maybe_sync_real_stop_loss)
    then had nothing to cancel (its only cancel trigger is a KNOWN
    sl_order_id) and placed a second one - orphaning the first, live, at
    the broker, with nothing in this app's state pointing at it any more.

    Call this BEFORE placing any "no known SL to replace" resting SL
    (i.e. exactly the case main.py's own known-id cancel-then-replace
    logic can't cover) - queries Kotak's OWN order book (ground truth,
    not this app's possibly-stale DB state) for any non-terminal SELL/SL
    order on this symbol and cancels every one found, so a duplicate can
    never accumulate again regardless of why this app's own tracking went
    stale. Never raises; a failure to even fetch the order book is
    reported but treated as "nothing found to cancel" - fails open, since
    the caller places its own fresh SL regardless of this call's outcome,
    so a real position is never left unprotected over this check
    failing."""
    try:
        client = kotak_neo.login()
        report = client.order_report()
        rows = report.get("data") if isinstance(report, dict) else None
    except Exception as e:
        return {"cancelled": [], "detail": f"could not fetch order book: {e}"}

    cancelled = []
    for row in (rows or []):
        if row.get("trdSym") != kotak_trading_symbol or not prod_match(row, product):  # B-2026
            continue
        if row.get("trnsTp") != "S":
            continue
        if str(row.get("prcTp", "")).upper() not in ("SL", "SL-M") and not is_triggered_stop_row(row, "S"):
            continue  # B-1556: a triggered stop (working, no longer prcTp SL) is cancelled too
        if str(row.get("ordSt", "")).lower() in _TERMINAL_ORDER_STATUSES:
            continue
        order_id = row.get("nOrdNo")
        if not order_id:
            continue
        cancel_real_order(str(order_id))
        cancelled.append(str(order_id))
    return {"cancelled": cancelled, "detail": None}


def mis_book_net(kotak_trading_symbol: str, entry_side: str = "B") -> int | None:
    """B-1820 (equity mirror of B-1817): today's filled BUY qty minus filled SELL qty of one symbol's MIS orders, from
    Kotak's order book. An MIS position starts flat every day, so this IS the open qty (short < 0). None when the book is
    unreadable, or holds no filled `entry_side` order (then it does not explain the position, so it proves nothing): the
    caller keeps its old behaviour. positions() can lag a fill by seconds
    (a stop that just filled, or an entry just made); the order book does not."""
    try:
        rows = order_rows_from_report(_kotak_read("order_report"))
        if rows is None:
            return None
        filled = {"B": 0.0, "S": 0.0}
        for r in rows:
            if r.get("trdSym") != kotak_trading_symbol or prod_class(r) != "MIS" or r.get("trnsTp") not in ("B", "S"):
                continue
            filled[r["trnsTp"]] += float(r.get("fldQty") or 0)
        return int(round(filled["B"] - filled["S"])) if filled[entry_side] > 0 else None
    except Exception as e:  # noqa: BLE001
        print(f"[REAL] B-1820 book net unreadable for {kotak_trading_symbol}: {e}")
        return None


def short_book_open(kotak_trading_symbol: str, product: str, qty: int, entered_today: bool) -> int | None:
    """B-2181 (swing-short twin of mis_book_net): shares of a carried or same-day short still open per today's order
    book, counting only rows of exactly this product (NRML and CNC share a class, so the class is not enough: a delivery
    BUY of the same stock is not a cover). Entered today = filled SELLs - filled BUYs; carried in = qty - filled BUYs.
    None when the book is unreadable, a filled row of the stock carries no product, or a same-day entry is not in it: the
    caller then keeps its old behaviour."""
    try:
        rows = order_rows_from_report(_kotak_read("order_report"))
        if rows is None:
            return None
        filled = {"B": 0.0, "S": 0.0}
        for r in rows:
            got = float(r.get("fldQty") or 0)
            if r.get("trdSym") != kotak_trading_symbol or r.get("trnsTp") not in ("B", "S") or not got:
                continue
            if not r.get("prod"):
                return None
            if str(r["prod"]).upper() == str(product).upper():
                filled[r["trnsTp"]] += got
        if entered_today:
            return int(round(filled["S"] - filled["B"])) if filled["S"] > 0 else None
        return int(round(int(qty) - filled["B"]))
    except Exception as e:  # noqa: BLE001
        print(f"[REAL] B-2181 book read failed for {kotak_trading_symbol}: {e}")
        return None


def cancel_all_open_sells(kotak_trading_symbol: str, exit_qty: int = 0, product: str = None) -> dict:
    """B-1581: with exit_qty (the market close the caller sends next), runs under the symbol's stop lock and marks
    the close in flight first, so a concurrent protect pass cannot re-place a stop between this cancel and the
    close; the mark is dropped when the cancel fails (the caller then defers the close)."""
    if not exit_qty:
        return _cancel_all_open_sells(kotak_trading_symbol, product) if product else _cancel_all_open_sells(kotak_trading_symbol)
    with _sl_symbol_lock(kotak_trading_symbol):
        waiting = _waiting_circuit_close(kotak_trading_symbol, "S", exit_qty)  # B-2329
        if waiting is not None:
            return waiting
        note_exit_in_flight(kotak_trading_symbol, "S", exit_qty, cancel_mark=True)  # B-1782
        res = (_cancel_all_open_sells(kotak_trading_symbol, product) if product
               else _cancel_all_open_sells(kotak_trading_symbol))
        if not res.get("ok"):
            clear_exit_in_flight(kotak_trading_symbol, "S")
        return res


def cancel_all_open_buys(kotak_trading_symbol: str, exit_qty: int = 0, product: str = None) -> dict:
    """B-1977: short-side mirror of cancel_all_open_sells. A short's stop/target is a resting BUY; before the market
    cover every open BUY on the symbol is cancelled and the book re-read, under the symbol lock with the cover marked
    in flight. ok=True only when no open BUY remains; otherwise the caller defers the cover (no double cover)."""
    if not exit_qty:
        return _cancel_all_open_orders(kotak_trading_symbol, "B", product)
    with _sl_symbol_lock(kotak_trading_symbol):
        waiting = _waiting_circuit_close(kotak_trading_symbol, "B", exit_qty)  # B-2329
        if waiting is not None:
            return waiting
        note_exit_in_flight(kotak_trading_symbol, "B", exit_qty, cancel_mark=True)
        res = _cancel_all_open_orders(kotak_trading_symbol, "B", product)
        if not res.get("ok"):
            clear_exit_in_flight(kotak_trading_symbol, "B")
        return res


def _cancel_all_open_sells(kotak_trading_symbol: str, product: str = None) -> dict:
    return _cancel_all_open_orders(kotak_trading_symbol, "S", product)


def _cancel_all_open_orders(kotak_trading_symbol: str, side: str = "S", product: str = None) -> dict:
    """B-1369 (2026-10-26, owner: "read whole book which is active on Kotak, then cancel current SL for that symbol,
    then place market order to close"): step 1 + 2 of a stop-breach close. Reads Kotak's live order book, cancels
    EVERY non-terminal SELL on the symbol (SL, SL-M and plain limit: a converted stop or target also reserves the
    shares, so a market sell would be rejected or double-sell), then re-reads the book to confirm none is still live.
    ok=True only when the book was read and nothing open remains; the caller sends the market sell only then.
    Never raises."""
    def _open_sells():
        report = _kotak_read("order_report")  # B-1987
        rows = order_rows_from_report(report)
        if rows is None:
            raise ValueError(f"order_report returned no data list: {str(report)[:160]}")
        # B-1977: with product, an intraday (MIS) exit never cancels a swing (CNC) holding's stop on the same stock;
        # a row with no prod field is still cancelled (fail-safe against a double sell)
        return [r for r in rows if r.get("trdSym") == kotak_trading_symbol and r.get("trnsTp") == side
                and (not product or not r.get("prod") or str(r.get("prod")).upper() == str(product).upper())
                and str(r.get("ordSt", "")).strip().lower() not in _TERMINAL_ORDER_STATUSES and r.get("nOrdNo")]
    try:
        found = _open_sells()
    except Exception as e:
        return {"ok": False, "cancelled": [], "remaining": None, "detail": f"could not read order book: {e}"}
    cancelled, failed = [], []
    for r in found:
        res = cancel_real_order(str(r["nOrdNo"]))
        (cancelled if res.get("ok") else failed).append(str(r["nOrdNo"]))
    try:
        remaining = [str(r["nOrdNo"]) for r in _open_sells()] if found else []
    except Exception as e:
        return {"ok": False, "cancelled": cancelled, "remaining": None, "detail": f"could not re-read order book: {e}"}
    return {"ok": not remaining, "cancelled": cancelled, "failed": failed, "remaining": remaining,
            "detail": None if not remaining else
            f"open {'sell' if side == 'S' else 'buy'} order(s) still live after cancel"}


def cancel_existing_resting_sl_short(kotak_trading_symbol: str, product: str = None) -> dict:
    """Short mirror of cancel_existing_resting_sl (2026-09-30, explicit
    user instruction to bring short positions' per-tick SL sync to full
    parity with the long side) - a short's OWN protective stop is a
    resting BUY (transaction_type "B"), the opposite side from a long's
    resting SELL, so the long version's `trnsTp != "S"` filter would never
    match a short's real SL order at all. Same restart-race this app's
    real_positions_short tracking is equally exposed to (SQLite, wiped on
    every restart) - queries Kotak's OWN order book for any non-terminal
    BUY/SL order on this symbol and cancels every one found before a
    fresh one is placed. Same fail-open contract as the long version: a
    failure to even fetch the order book is treated as "nothing found to
    cancel," never as a reason to skip placing the caller's own fresh
    SL."""
    try:
        client = kotak_neo.login()
        report = client.order_report()
        rows = report.get("data") if isinstance(report, dict) else None
    except Exception as e:
        return {"cancelled": [], "detail": f"could not fetch order book: {e}"}

    cancelled = []
    for row in (rows or []):
        if row.get("trdSym") != kotak_trading_symbol or not prod_match(row, product):  # B-2026
            continue
        if row.get("trnsTp") != "B":
            continue
        if str(row.get("prcTp", "")).upper() not in ("SL", "SL-M") and not is_triggered_stop_row(row, "B"):
            continue  # B-1556: a triggered stop (working, no longer prcTp SL) is cancelled too
        if str(row.get("ordSt", "")).lower() in _TERMINAL_ORDER_STATUSES:
            continue
        order_id = row.get("nOrdNo")
        if not order_id:
            continue
        cancel_real_order(str(order_id))
        cancelled.append(str(order_id))
    return {"cancelled": cancelled, "detail": None}


def cancel_existing_resting_target(kotak_trading_symbol: str, product: str = None) -> dict:
    """Target-side mirror of cancel_existing_resting_sl above - see this
    module's own top docstring ("Real resting target" section,
    cancel_existing_resting_target paragraph) for the full reasoning,
    including why the bot-order-tag filter below is what makes this safe
    to sweep-and-cancel (unlike a bare symbol+side+order-type match, which
    would risk catching a genuine manual limit order on this same
    account).

    Call this BEFORE placing a fresh target when target_order_id is
    unknown (main.py's own known-id cancel-then-replace logic already
    covers the case where it IS known) - queries Kotak's OWN order book
    (ground truth, not this app's possibly-stale DB state) for any non-
    terminal, THIS-APP-PLACED limit SELL on this symbol and cancels every
    one found. Never raises; a failure to even fetch the order book is
    reported but treated as "nothing found to cancel" - fails open, since
    the caller places its own fresh target regardless of this call's
    outcome, same fail-open contract as cancel_existing_resting_sl."""
    try:
        client = kotak_neo.login()
        report = client.order_report()
        rows = report.get("data") if isinstance(report, dict) else None
    except Exception as e:
        return {"cancelled": [], "detail": f"could not fetch order book: {e}"}

    cancelled = []
    for row in (rows or []):
        if row.get("trdSym") != kotak_trading_symbol or not prod_match(row, product):  # B-2026
            continue
        if row.get("trnsTp") != "S":
            continue
        if str(row.get("prcTp", "")).upper() != "L":
            continue
        if str(row.get("ordSt", "")).lower() in _TERMINAL_ORDER_STATUSES:
            continue
        # The bot-order tag (confirmed live, see main.py's own reconcile-
        # adopt logic for the same check) - this is what makes it safe to
        # cancel a plain limit sell without risking a manual one.
        if row.get("ordSrc") != "ADMINCPPAPI_NEOTRADEAPI" or row.get("algId") in (None, "NA", ""):
            continue
        order_id = row.get("nOrdNo")
        if not order_id:
            continue
        cancel_real_order(str(order_id))
        cancelled.append(str(order_id))
    return {"cancelled": cancelled, "detail": None}


def is_cas_transition_rejection(detail: str) -> bool:
    """True if a rejection's detail text names NSE's Closing-Auction-
    Session (CAS) transition - confirmed live 2026-09-22 (WAAREEENER.NS/
    NATIONALUM.NS): a narrow order-freeze window in the last few minutes
    before market close, distinct from the T1-holdings rule and the tick-
    size rejection this module already handles separately. Rejection text
    seen live: "OMS: Trading session is in Transition to CAS session".

    Explicit user instruction: on this specific rejection, stop retrying
    the resting LIMIT/SL-LIMIT order and place a market order instead.
    The freeze itself briefly rejects EVERY order type, market included
    (a manual MARKET sell placed mid-transition got the identical
    rejection live, seconds before a repeat of the same manual MARKET
    order succeeded once the freeze cleared) - so a single market retry
    is not guaranteed to land on the first try, but it is the right thing
    to keep retrying: unlike a resting LIMIT, a MARKET order doesn't go
    stale against a price that moved while it waited, and the existing
    tick-by-tick retry loop already re-attempts it every cycle until the
    freeze clears. See main.py's _maybe_sync_real_stop_loss for the
    caller that escalates straight to a market exit on this."""
    return "transition to cas session" in (detail or "").lower()


def _round_to_tick(price: float, tick: float = 0.05) -> float:
    """Rounds `price` to the nearest multiple of `tick`. Default 0.05 is
    NSE's standard cash-equity tick size (scrips priced under ~Rs 15 use
    0.01, but every multiple of 0.05 is ALSO a valid multiple of 0.01, so
    0.05 is a safe fallback covering both). NOT correct for every symbol
    though - some (surveillance/ASM-linked ones confirmed live, see
    _tick_size_for's own docstring for the ENRIN.NS incident this closes)
    trade with a wider mandated tick. Both real callers below pass
    _tick_size_for(kotak_trading_symbol) explicitly rather than relying on
    this default - the default here only matters for a caller that can't
    look one up.

    BUG found live 2026-09-08: place_real_stop_loss's own prior fix set
    price = trigger_price with no rounding at all, reasoning that
    trigger_price came from the paper engine's own real-candle-derived
    stop level and was therefore already tick-aligned - true for the
    ATR/swing-based stops that reasoning was written for, but NOT true
    for main.py's reconcile-endpoint governance-backfill path, which
    computes stop_loss/target synthetically as
    round(entry_price * pct_math, 2) - plain 2-decimal rounding, with no
    guarantee of tick alignment. AARTIIND-EQ's backfilled stop of 497.28
    was rejected outright ("Order price is not a multiple of tick size"),
    leaving a real position with NO resting stop. Rounding to the nearest
    tick at the Kotak-order boundary (here, not at every computation
    site) fixes every caller uniformly."""
    return round(round(price / tick) * tick, 2)


_TICK_SIZE_CACHE_TTL_SECONDS = 24 * 60 * 60  # 24h - a scrip's tick size only
# ever changes on a rare NSE/SEBI surveillance reclassification, never
# intraday, so this doesn't need a short TTL like the live-price caches.
_tick_size_cache: dict = {}


def _tick_size_for(kotak_trading_symbol: str) -> float:
    """Live per-symbol tick size from Kotak's own scrip master, falling
    back to the previous blanket 0.05 default (still correct for most NSE
    cash equities) on any lookup failure or miss - never blocks an SL/
    target placement just because this lookup itself failed.

    Root cause found live 2026-09-22 (ENRIN.NS/ENRIN-EQ, "SIEMENS ENERGY
    INDIA LTD"): _round_to_tick's own 0.05-covers-everything assumption
    (see its docstring) is FALSE for this symbol - a real GET
    /kotak-neo/search-scrip?symbol=ENRIN&exchange_segment=nse_cm call
    returned dTickSize=10 with lPrecision=2, i.e. a REAL tick of Rs 0.10,
    not 0.05 (confirmed against this same payload's dHighPriceRange/
    dLowPriceRange fields, which are 100x-scaled and match the human-
    readable pCreditRating "2571.80-3857.60" range exactly - same
    lPrecision=2 scaling convention). Every SL placement attempt for this
    symbol was rejected ("16283: Order price is not a multiple of tick
    size"), leaving the position naked until the 60s protection-degraded
    timeout force-closed it (see main.py's _maybe_sync_real_stop_loss).
    ENRIN's own surveillanceMessage ("PE greater than 50 for previous 4
    trailing quarters") suggests this is an ASM/surveillance-linked wider
    tick, not a one-off data error - i.e. other watchlist symbols could
    hit the exact same rejection.

    Cached _TICK_SIZE_CACHE_TTL_SECONDS per kotak_trading_symbol - this is
    called on every real SL/target placement, so an uncached lookup on
    every one of those would mean an extra live Kotak call in a path that
    already needs to move fast to avoid a naked window."""
    cached = _tick_size_cache.get(kotak_trading_symbol)
    if cached is not None and time.time() - cached["fetched_at"] < _TICK_SIZE_CACHE_TTL_SECONDS:
        return cached["value"]
    try:
        bare_symbol = kotak_trading_symbol.split("-")[0]
        matches = kotak_neo.search_scrip(exchange_segment="nse_cm", symbol=bare_symbol)
        if not isinstance(matches, list):
            return 0.05
        row = next((r for r in matches if r.get("pTrdSymbol") == kotak_trading_symbol), None)
        if row is None:
            return 0.05
        precision = int(row.get("lPrecision") or 2)
        tick = float(row["dTickSize"]) / (10 ** precision)
        if tick <= 0:
            return 0.05
    except Exception:
        return 0.05
    _tick_size_cache[kotak_trading_symbol] = {"value": tick, "fetched_at": time.time()}
    return tick


@_records_send("sl", "resting SELL stop-loss to protect an open long/swing position")
def _place_real_stop_loss_once(kotak_trading_symbol: str, qty: int, trigger_price: float, product: str = "CNC") -> dict:
    """Places a REAL resting stop-loss sell order at Kotak for an already-
    open real position, so the stop fires at the exchange even if this app
    or Render's process is down between scheduler ticks. See this
    module's top docstring ("Real resting stop-loss orders" and "Real
    fill confirmation") for the order-type and rejection-confirmation
    reasoning - order_type="SL" (a limit order gated behind trigger_price),
    and a follow-up _confirm_order_status call so a rejection is never
    mistaken for a working resting stop.

    BUG found live 2026-09-08, within 30 minutes of the SL-M->SL fix
    shipping: `price` (the limit) was originally set 1% below
    trigger_price, rounded to 2 decimals - fine for AGL (tick size 0.01,
    where any 2-decimal value is automatically tick-aligned) but AGI
    (tick size 0.05) then had EVERY SL attempt rejected with "Order price
    is not a multiple of tick size" (e.g. round(753.80*0.99, 2) = 746.26,
    not a multiple of 0.05) - 14+ rejections over 25 minutes, zero real
    stop-loss protection the whole time. This function has no tick-size
    input to round against correctly. Fixed the only way that's safe
    without one: `price = trigger_price` exactly, no discount - every
    trigger_price value tried on this account so far (both AGI and AGL,
    20+ attempts) has passed Kotak's tick validation without ever being
    rejected for it, since it's the SAME price the paper engine's own
    stop_loss level already computed from real candle closes. The
    tradeoff: a limit order with zero buffer below trigger can miss a
    fast/gapping decline (the classic SL-vs-SL-M risk) - but that risk is
    strictly better than this account's ONLY compliant order type
    (SL-M is blocked outright by the algo-tag rule - see the module's own
    top docstring) being rejected on tick-size and leaving the position
    with NO resting stop at all, which is what every AGI attempt has
    actually been doing since the 1%-discount version shipped."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    trigger_price = _round_to_tick(trigger_price, _tick_size_for(kotak_trading_symbol))
    limit_price = trigger_price
    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=_long_product(product),  # B-1578
            price=str(limit_price),
            order_type="SL",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="S",
            trigger_price=str(trigger_price),
        )
    except Exception as e:
        found = _adopt_sl_after_lost_ack(kotak_trading_symbol, trigger_price)
        if found:
            found["detail"] = f"place_order raised: {e}; adopted the SL Kotak placed anyway"
            return found
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        found = _adopt_sl_after_lost_ack(kotak_trading_symbol, trigger_price)
        if found:
            found["raw_response"] = resp
            return found
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    # B-302 (2026-10-07): Kotak's RMS can reject an acked SL a moment AFTER the
    # first order_report (live: RVNL/DRREDDY at 4:30 AM IST were logged "sl placed"
    # while Kotak showed them rejected). Re-read until the order is in a known
    # resting/final state; an unknown/transient state is never treated as resting.
    for _ in range(3):
        if status["status"] in ("rejected", "trigger pending", "open", "complete") or \
                status["status"] in _TERMINAL_ORDER_STATUSES:
            break
        time.sleep(1.5)
        status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)
    if status["status"] in _TERMINAL_ORDER_STATUSES and status["status"] != "complete":
        # B-1984: a stop cancelled/expired right after placing (exchange purge, RMS cancel) is not resting; never
        # report it ok, so the caller logs a failure and the heal/alarm path re-places it.
        detail = f"order {order_id} {status['status']} right after placing (stop not resting): {status.get('detail')}"
        print(f"[ALARM] B-1984 {kotak_trading_symbol}: {detail}")
        return {"ok": False, "detail": detail, "rejection_kind": "cancelled_after_place", "rejected_order_id": str(order_id),
                "raw_response": resp, "status_check": status.get("row")}

    return {"ok": True, "order_id": str(order_id), "raw_response": resp,
            "trigger_price": trigger_price, "limit_price": limit_price,
            "status_confirmed": status["status"] in ("trigger pending", "open", "complete")}



_LOST_ACK_RECHECKS = (2.0, 5.0, 10.0)


def _adopt_sl_after_lost_ack(kotak_trading_symbol: str, trigger_price: float):
    """B-1338 (WIPRO 2026-10-22 09:16 IST, live): place_order timed out after 30 s, the
    app logged "sl failed", yet Kotak had placed the SL (trigger pending). A lost ack is
    not a failed order. Re-read the order book a few times and, if a live SELL SL rests
    on this symbol at this trigger, return it as placed, so no caller re-sends a
    duplicate stop. Returns None when no such order shows up."""
    for wait in _LOST_ACK_RECHECKS:
        time.sleep(wait)
        try:
            rows = _kotak_read("order_report").get("data") or []  # B-1987
        except Exception:
            continue
        for row in rows:
            if row.get("trdSym") != kotak_trading_symbol or row.get("trnsTp") != "S":
                continue
            if str(row.get("prcTp", "")).upper() not in ("SL", "SL-M"):
                continue
            if str(row.get("ordSt", "")).lower() in _TERMINAL_ORDER_STATUSES:
                continue
            try:
                trg = float(row.get("trgPrc") or 0)
            except (TypeError, ValueError):
                continue
            if row.get("nOrdNo") and abs(trg - float(trigger_price)) <= 0.05:
                return {"ok": True, "order_id": str(row["nOrdNo"]), "raw_response": None,
                        "trigger_price": trg, "limit_price": trg, "status_confirmed": True,
                        "adopted_after_lost_ack": True}
    return None

_PRICE_BAND_PCTS = (0.10, 0.05, 0.02)


def _rejected_result(order_id, status, resp) -> dict:
    """B-1305: every Kotak-rejected order comes back with its reason classified, and an
    unrecognised reason is alarmed in the log rather than passing silently."""
    detail = f"order {order_id} rejected: {status['detail']}"
    kind = classify_rejection(detail)
    if kind == "unknown":
        print(f"[ALARM] Kotak rejected order {order_id} for an unrecognised reason: {status['detail']}")
    return {"ok": False, "detail": detail, "rejection_kind": kind, "rejected_order_id": str(order_id),
            "raw_response": resp, "status_check": status["row"]}


def classify_rejection(detail) -> str:
    """B-1305 (read the rejection reason, then change the next order): map a failed
    order's detail to what the next request may do. "transient" = Kotak never rejected
    it (login, network, no order id), so an identical resend is fine; "price_band" = move
    the price inside the band; "t1" / "cas" = the existing T1 and CAS paths; "margin" =
    do not resend, protect another way; "unknown" = alarm, never resend unchanged."""
    d = str(detail or "")
    low = d.lower()
    if " rejected" not in low:
        return "transient"
    if _is_price_range_rejection(d):
        return "price_band"
    if "T1 holdings" in d or "Trade-to-Trade" in d:
        return "t1"
    if is_cas_transition_rejection(d):
        return "cas"
    if "margin" in low or "insufficient" in low or "fund" in low:
        return "margin"
    return "unknown"


# B-1411: why a Kotak order this module sent ended up rejected/replaced, keyed by order id, so the reconcile's
# "order not in app log" pass logs the real reason instead of UNLOGGED. In-process only (a restart loses it,
# and the reconcile then falls back to the plain UNLOGGED row, which still carries Kotak's own rejRsn).
_ORDER_REASONS: dict = {}
_ORDER_REASONS_MAX = 2000  # B-1447: insertion-ordered cap (oldest dropped); the reconcile reads today's book only


def order_reason(order_id) -> "str | None":
    return _ORDER_REASONS.get(str(order_id)) if order_id else None


_ORDER_REASONS_DAY = {"day": None}  # B-1998: IST day the stored reasons belong to


def _ist_day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 19800))


def _order_reason_put(oid: str, reason: str, overwrite: bool = True) -> None:
    """B-1998: the one writer of _ORDER_REASONS. At the IST day rollover the earlier day's reasons are dropped
    (Kotak's order book, which the reconcile reads, is today's only), then the B-1447 insertion-ordered cap applies
    to every write (_report_send's setdefault used to bypass it)."""
    day = _ist_day()
    if _ORDER_REASONS_DAY["day"] != day:
        if _ORDER_REASONS_DAY["day"] is not None:
            _ORDER_REASONS.clear()
        _ORDER_REASONS_DAY["day"] = day
    if overwrite:
        _ORDER_REASONS[oid] = reason
    else:
        _ORDER_REASONS.setdefault(oid, reason)
    while len(_ORDER_REASONS) > _ORDER_REASONS_MAX:
        _ORDER_REASONS.pop(next(iter(_ORDER_REASONS)), None)


def _note_rejected(res: dict, reason: str) -> None:
    oid = res.get("rejected_order_id")
    if oid:
        _order_reason_put(str(oid), reason)


_BAND_REF_CACHE: dict = {}  # trdSym -> (ts, prev_close, last)
_BAND_REF_TTL_S = 60.0


def _band_reference(kotak_trading_symbol: str):
    """(prev close, last) for the pre-send band check, cached 60 s per symbol so a burst of SL placements (09:15
    open) costs one lookup each. (None, None) when unknown: the stop is then sent unchanged, as before."""
    hit = _BAND_REF_CACHE.get(kotak_trading_symbol)
    if hit and time.time() - hit[0] < _BAND_REF_TTL_S:
        return hit[1], hit[2]
    prev, last = _reference_prices(kotak_trading_symbol)
    if prev and last:
        _BAND_REF_CACHE[kotak_trading_symbol] = (time.time(), prev, last)
    return prev, last


# B-1554 (live 2026-11-10 IST, UNIONBANK/BANKINDIA/BIOCON: ~800 identical SL sends each, all rejected "Circuit breach,
# Order Price :168.80, Low Price Range:177.30 High Price Range:216.70"): the B-1304/B-1411 band floor needs yfinance's
# prev close, and when that lookup failed on Render the same doomed price was resent every tick all day. Kotak's own
# rejection names the band, so (Kotak-first rule) parse it, cache it for the IST day, and rest the stop just inside it.
# Same "only ever tighten toward the market, stay 0.5% clear of LTP" rule as B-1304; unknown LTP -> unchanged.
import re as _re
_KOTAK_BAND_RE = _re.compile(r"Low Price Range\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*,?\s*High Price Range\s*:\s*([0-9]+(?:\.[0-9]+)?)", _re.I)
_KOTAK_BAND_CACHE: dict = {}  # trdSym -> (ist_date, low, high)


def _ist_date_str() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")


def _kotak_band(kotak_trading_symbol: str, detail=None):
    """(low, high) of today's price band from Kotak's own rejection text (cached for the IST day), or None."""
    m = _KOTAK_BAND_RE.search(str(detail or ""))
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if 0 < lo < hi:
            _KOTAK_BAND_CACHE[kotak_trading_symbol] = (_ist_date_str(), lo, hi)
            return lo, hi
    hit = _KOTAK_BAND_CACHE.get(kotak_trading_symbol)
    if hit and hit[0] == _ist_date_str():
        return hit[1], hit[2]
    return None


def _kotak_band_stop(kotak_trading_symbol: str, trigger_price: float, side: str, detail=None):
    """A stop inside Kotak's band that is still clear of the market, or None. Long: ceil-tick(low x 1.003), only if
    above the requested trigger and below 0.995 x LTP. Short: floor-tick(high x 0.997), only if below the requested
    trigger and above 1.005 x LTP."""
    import math
    band = _kotak_band(kotak_trading_symbol, detail)
    if not band:
        return None
    ltp = _fresh_ltp(kotak_trading_symbol)
    if ltp is None:
        return None
    lo, hi = band
    tick = _tick_size_for(kotak_trading_symbol) or 0.05
    req = float(trigger_price)
    if side == "long":
        cand = round(math.ceil(lo * 1.003 / tick - 1e-6) * tick, 2)
        return cand if req < cand < ltp * 0.995 else None
    cand = round(math.floor(hi * 0.997 / tick + 1e-6) * tick, 2)
    return cand if ltp * 1.005 < cand < req else None


def _preclamp_long_stop(kotak_trading_symbol: str, trigger_price: float):
    """B-1411 (live 2026-10-29 09:15 IST: BANKINDIA 115.72 and SUZLON 28.91 were sent, rejected as 'Circuit
    breach', and only then retried at the band floor): a SELL stop below the widest (10%) band floor is raised to
    that floor BEFORE the first send, so no doomed order reaches Kotak. Same floor and same 'stay under the market'
    rule as the B-1304 retry, which still handles the narrower 5%/2% bands. Returns (trigger, clamped_from|None)."""
    kb = _kotak_band_stop(kotak_trading_symbol, trigger_price, "long")  # B-1554: Kotak's band from an earlier rejection today
    if kb is not None:
        return kb, float(trigger_price)
    prev, last = _band_reference(kotak_trading_symbol)
    if not prev or not last:
        return trigger_price, None
    cand = _round_to_tick(prev * (1 - _PRICE_BAND_PCTS[0]) * 1.003, _tick_size_for(kotak_trading_symbol))
    if float(trigger_price) < cand < last * 0.995:
        return cand, float(trigger_price)
    return trigger_price, None


def _preclamp_short_stop(kotak_trading_symbol: str, trigger_price: float):
    """B-1411 short mirror: a BUY stop above the 10% upper band ceiling is lowered to it before the first send."""
    kb = _kotak_band_stop(kotak_trading_symbol, trigger_price, "short")  # B-1554
    if kb is not None:
        return kb, float(trigger_price)
    prev, last = _band_reference(kotak_trading_symbol)
    if not prev or not last:
        return trigger_price, None
    cand = _round_to_tick(prev * (1 + _PRICE_BAND_PCTS[0]) * 0.997, _tick_size_for(kotak_trading_symbol))
    if float(trigger_price) > cand > last * 1.005:
        return cand, float(trigger_price)
    return trigger_price, None


def _is_price_range_rejection(detail) -> bool:
    d = str(detail or "").lower()
    return "valid price range" in d or "circuit breach" in d


def _reference_prices(kotak_trading_symbol: str):
    """(previous close, last price) from yfinance, or (None, None). Only used after a
    price-band rejection, never on the normal path."""
    try:
        import yfinance as yf
        sym = kotak_trading_symbol.rsplit("-", 1)[0] + ".NS"
        fi = yf.Ticker(sym).fast_info
        return float(fi["previous_close"]), float(fi["last_price"])
    except Exception:
        return None, None


def stop_placeable_for_entry(kotak_trading_symbol: str, stop: float, ltp: float):
    """B-1308 (no trade without SL): before a real buy, confirm a stop can rest inside the
    day's price band. The stop rests as-is when it is within 10% of the previous close;
    otherwise place_real_stop_loss's B-1304 retry raises it to a band floor, which only
    works if that floor is still under the market (< 0.995 x ltp). When neither holds,
    (False, why) and the caller skips the entry. Unknown reference close -> (True, ...):
    the B-1304 retry and the 5-min backcheck still apply, and a yfinance hiccup must not
    block every entry."""
    prev, last = _reference_prices(kotak_trading_symbol)
    px = float(ltp or last or 0)
    if not prev or px <= 0:
        return True, "no reference close; band retry applies"
    stop = float(stop)
    if stop >= prev * (1 - _PRICE_BAND_PCTS[0]) * 1.003:
        return True, "stop inside the price band"
    tick = _tick_size_for(kotak_trading_symbol)
    for band in _PRICE_BAND_PCTS:
        cand = _round_to_tick(prev * (1 - band) * 1.003, tick)
        if stop < cand < px * 0.995:
            return True, f"stop {stop:.2f} will be raised to band floor {cand:.2f}"
    return False, (f"stop {stop:.2f} is below the price band (prev close {prev:.2f}) and no band "
                   f"floor fits under ltp {px:.2f}; Kotak would reject every SL")


# B-1440 (WIPRO 2026-11-02 09:15 IST: the 09:15 re-place after the exchange's 15:15 cancel rested at Rs179.01 - the
# stale stored stop Rs175.12 raised to the band floor - although View 4's entry-day SL was Rs185.35). Every real stop
# that leaves this module is floored here, at the last chokepoint, so no caller can rest a long stop below (or a short
# stop above) the position's entry-day stop. main.py registers the provider; fn(kotak_trading_symbol, side) -> float or
# None. Never loosens a stop: it only raises a long trigger / lowers a short one.
_STOP_FLOOR_PROVIDER = None
_CLOSED_CHECKED = threading.local()  # B-1581: set while ensure_resting_sl has run the closed-position check
_FLOOR_BYPASS = threading.local()  # B-1367: set only around ensure_resting_sl's restore of a just-cancelled stop


def set_stop_floor_provider(fn) -> None:
    global _STOP_FLOOR_PROVIDER
    _STOP_FLOOR_PROVIDER = fn


def _entry_day_floor(kotak_trading_symbol: str, side: str):
    fn = _STOP_FLOOR_PROVIDER
    if fn is None:
        return None
    try:
        v = fn(kotak_trading_symbol, side)
        return float(v) if v and float(v) > 0 else None
    except Exception as e:  # noqa: BLE001 - a floor lookup must never block a protective order
        print(f"[REAL SL FLOOR] lookup failed for {kotak_trading_symbol} ({side}), stop sent as requested: {e}")
        return None


def apply_entry_day_floor(kotak_trading_symbol: str, trigger_price: float, side: str = "long"):
    """(trigger, info). Long: max(trigger, entry-day stop); short: min(trigger, entry-day stop). If the floor is
    already through the market (long floor >= 0.995 x last, short ceiling <= 1.005 x last) a resting stop there
    would fire or be refused, so protection is kept at the tightest still-placeable level between the requested
    trigger and the floor, and info['entry_floor_breached'] says so (the owner rule then closes the position:
    _swing_stop_breached_exit). info keys: entry_floor, entry_floor_raised_from, entry_floor_breached."""
    info: dict = {}
    floor = _entry_day_floor(kotak_trading_symbol, side)
    if floor is None:
        return trigger_price, info
    tick = _tick_size_for(kotak_trading_symbol)
    import math
    steps = floor / tick
    # tick-align TOWARD protection (long up, short down) so rounding never puts the stop under the floor
    floor = round((math.ceil(steps - 1e-6) if side == "long" else math.floor(steps + 1e-6)) * tick, 2)
    req = float(trigger_price)
    if (side == "long" and floor <= req + 1e-9) or (side == "short" and floor >= req - 1e-9):
        return trigger_price, info
    info["entry_floor"] = floor
    _prev, last = _band_reference(kotak_trading_symbol)
    if last and side == "long" and floor >= last * 0.995:
        best = max(req, _round_to_tick(last * 0.995, tick))
        best = best if best < last else req
        info["entry_floor_breached"] = floor
        print(f"[REAL SL FLOOR] LOUD: {kotak_trading_symbol} entry-day stop Rs{floor:.2f} is at/above the market "
              f"Rs{float(last):.2f}; resting at Rs{best:.2f} to keep protection (requested Rs{req:.2f})")
        if best > req:
            info["entry_floor_raised_from"] = req
        return best, info
    if last and side == "short" and floor <= last * 1.005:
        best = min(req, _round_to_tick(last * 1.005, tick))
        best = best if best > last else req
        info["entry_floor_breached"] = floor
        print(f"[REAL SL FLOOR] LOUD: {kotak_trading_symbol} entry-day buy-stop Rs{floor:.2f} is at/below the market "
              f"Rs{float(last):.2f}; resting at Rs{best:.2f} to keep protection (requested Rs{req:.2f})")
        if best < req:
            info["entry_floor_raised_from"] = req
        return best, info
    info["entry_floor_raised_from"] = req
    print(f"[REAL SL FLOOR] {kotak_trading_symbol} ({side}) stop Rs{req:.2f} is "
          f"{'below' if side == 'long' else 'above'} the entry-day stop; sent at Rs{floor:.2f}")
    return floor, info


# B-1520 (IOC 2026-11-09: no resting SL from the 09:15 IST open until 09:26:19 IST): a SELL stop must sit below the
# market (a BUY stop above it) or Kotak refuses it, often with no order id, so a trailed stop the open had already gone
# through was re-sent and refused for 11 minutes while nothing rested. Every stop is therefore checked against a FRESH
# live price (main.py registers the provider: today's tick, seconds old; None = unknown -> previous behaviour). A stop
# at/through the market rests at the tightest placeable level (long 0.995 x LTP, short 1.005 x LTP, the same margin
# apply_entry_day_floor uses) so the holding is never naked, and result['stop_through_market'] tells the caller the
# strategy stop is already hit (the swing callers then exit at market, as the replay fills at the open).
_LTP_PROVIDER = None


def set_ltp_provider(fn) -> None:
    global _LTP_PROVIDER
    _LTP_PROVIDER = fn


def _fresh_ltp(kotak_trading_symbol: str):
    fn = _LTP_PROVIDER
    if fn is None:
        return None
    try:
        v = fn(kotak_trading_symbol)
        return float(v) if v and float(v) > 0 else None
    except Exception:  # noqa: BLE001 - a price lookup must never block a protective order
        return None


def clamp_stop_to_market(kotak_trading_symbol: str, trigger_price: float, side: str = "long"):
    """(trigger, info). Long: a trigger at/above LTP - 1 tick rests at the tick below 0.995 x LTP; short: a trigger
    at/below LTP + 1 tick rests at the tick above 1.005 x LTP. info: stop_through_market (the requested trigger),
    ltp. Unknown LTP -> unchanged. Never moves a stop that is already placeable."""
    info: dict = {}
    ltp = _fresh_ltp(kotak_trading_symbol)
    if ltp is None:
        return trigger_price, info
    tick = _tick_size_for(kotak_trading_symbol) or 0.05
    import math
    req = float(trigger_price)
    if side == "long":
        if req < ltp - tick + 1e-9:
            return trigger_price, info
        best = round(math.floor(min(ltp * 0.995, ltp - tick) / tick + 1e-6) * tick, 2)
        if best <= 0:
            return trigger_price, info
    else:
        if req > ltp + tick - 1e-9:
            return trigger_price, info
        best = round(math.ceil(max(ltp * 1.005, ltp + tick) / tick - 1e-6) * tick, 2)
    info.update(stop_through_market=req, ltp=ltp)
    print(f"[REAL SL MARKET] LOUD: {kotak_trading_symbol} ({side}) stop Rs{req:.2f} is through the market "
          f"(LTP Rs{ltp:.2f}); resting at Rs{best:.2f} so the position is protected - caller exits at market")
    return best, info


_SL_SYMBOL_LOCKS: dict = {}
_SL_SYMBOL_LOCKS_GUARD = threading.Lock()
_RECENT_SL_PLACED: dict = {}  # trdSym -> {"order_id", "trigger", "qty", "ts"}
_RECENT_SL_WINDOW_S = 20.0


def _sl_symbol_lock(kotak_trading_symbol: str) -> "threading.RLock":
    """B-1379 (live 2026-10-27 09:15 IST): two protect paths placed a SELL SL for the same holding within 1 s (WIPRO
    14237/14353, COALINDIA, GSEC5IETF), each having scanned an order book that did not yet show the other's order, so
    Kotak RMS rejected the extras ("T1 holdings ... Used:4, Available:2"). One lock per symbol makes scan-then-act
    atomic inside this process."""
    with _SL_SYMBOL_LOCKS_GUARD:
        return _SL_SYMBOL_LOCKS.setdefault(kotak_trading_symbol, threading.RLock())


EXIT_IN_FLIGHT_WINDOW_S = 120.0  # B-1581: covers Kotak's order-book lag after this process sends an exit
_EXIT_IN_FLIGHT: dict = {}  # (trdSym, close_side) -> {"qty", "order_id", "ts"}
_EXIT_IN_FLIGHT_GUARD = threading.Lock()


def note_exit_in_flight(kotak_trading_symbol: str, close_side: str, qty: int, order_id=None,
                        cancel_mark: bool = False) -> None:
    """B-1581 (UPL 18-Nov 09:15, CANBK 19-Nov 11:16 IST, live): an exit sweep cancelled the stop and sent a market
    close while another protect pass, holding an order book read before that exit existed, sent a fresh stop seconds
    later; Kotak rejected it "Check T1 holdings". This process records its own close the moment one starts, so
    _position_already_closed counts it even before Kotak's order book shows it."""
    with _EXIT_IN_FLIGHT_GUARD:
        # B-1782: cancel_mark=True = set by cancel_all_open_sells BEFORE the caller's own market close is sent. It
        # still blocks a concurrent stop re-placement (_in_flight_close_qty), but is not a sent SELL, so the caller's
        # exit itself must not treat it as a duplicate (it did since B-1736: the close never went out).
        _EXIT_IN_FLIGHT[(kotak_trading_symbol, close_side)] = {
            "qty": int(qty or 0), "order_id": str(order_id) if order_id else None, "ts": time.time(),
            "cancel_mark": bool(cancel_mark)}


def clear_exit_in_flight(kotak_trading_symbol: str, close_side: str) -> None:
    """The close did not go out (cancel failed, send failed or rejected): protection resumes at once."""
    with _EXIT_IN_FLIGHT_GUARD:
        _EXIT_IN_FLIGHT.pop((kotak_trading_symbol, close_side), None)


def _exit_in_flight(kotak_trading_symbol: str, close_side: str):
    with _EXIT_IN_FLIGHT_GUARD:
        e = _EXIT_IN_FLIGHT.get((kotak_trading_symbol, close_side))
        if e and time.time() - e["ts"] > EXIT_IN_FLIGHT_WINDOW_S:
            _EXIT_IN_FLIGHT.pop((kotak_trading_symbol, close_side), None)
            return None
        return dict(e) if e else None


def _in_flight_close_qty(rows, kotak_trading_symbol: str, close_side: str) -> int:
    """Qty of this process's own close not yet visible in `rows` (no order id yet, or its id absent from the book)."""
    e = _exit_in_flight(kotak_trading_symbol, close_side)
    if not e:
        return 0
    if e["order_id"] and any(isinstance(r, dict) and str(r.get("nOrdNo")) == e["order_id"] for r in rows or []):
        return 0  # the book already shows it; today_open_close_qty counted it
    return e["qty"]


def _before_equity_open() -> bool:
    """B-1380: before 09:15 IST NSE cash takes no SL order (pre-open is limit-only), so Kotak rejects every one with
    '16387: Security is not allowed to trade in this market' (17 rejects 07:37-08:55 IST on 2026-10-27)."""
    import datetime as _dt
    n = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=5, minutes=30)))
    return n.hour * 60 + n.minute < 9 * 60 + 15


def today_open_close_qty(rows, kotak_trading_symbol: str, close_side: str = "S", product: str = None) -> tuple:
    """B-1581: (opened, closed) quantities on `kotak_trading_symbol` in today's Kotak order book (it only holds today's
    orders). opened = filled qty of COMPLETE orders on the opening side ("B" for a long); closed = filled qty of
    COMPLETE orders on `close_side` (any price type: a triggered SL fills as L) plus still-working MARKET closes (an
    exit in flight)."""
    open_side = "B" if close_side == "S" else "S"
    opened = closed = 0
    for r in rows or []:
        if not isinstance(r, dict) or r.get("trdSym") != kotak_trading_symbol or not prod_match(r, product):  # B-2026
            continue
        st = str(r.get("ordSt", r.get("stat", ""))).strip().lower()
        side = str(r.get("trnsTp", "")).upper()
        try:
            q = int(float(r.get("qty") or 0))
            filled = int(float(r.get("fldQty") or 0)) or (q if st == "complete" else 0)
        except (TypeError, ValueError):
            continue
        if st == "complete":
            if side == open_side:
                opened += filled
            elif side == close_side:
                closed += filled
        elif (side == close_side and st not in _TERMINAL_ORDER_STATUSES
              and (str(r.get("prcTp", "")).upper() in ("MKT", "MARKET") or _is_circuit_close_row(r))):  # B-2329: a stop on top could fill twice
            closed += max(q, filled)
    return opened, closed


def _holdings_gross_qty(kotak_trading_symbol: str):
    """Delivery qty Kotak's holdings() lists for the symbol, NOT netted: holdings() keeps a share sold today until
    T+1 (B-303), so this is the start-of-day holding. None when holdings() cannot be read."""
    try:
        resp = kotak_neo.holdings()
        hrows = resp.get("data") if isinstance(resp, dict) else None
        if not isinstance(hrows, list):
            return None
    except Exception:  # noqa: BLE001
        return None
    total = 0
    for h in hrows:
        try:
            if (isinstance(h, dict) and h.get("exchangeSegment") == "nse_cm"
                    and f"{h.get('symbol')}-{h.get('series') or 'EQ'}" == kotak_trading_symbol):
                total += int(float(h.get("quantity") or 0))
        except (TypeError, ValueError):
            continue
    return total


def _position_already_closed(kotak_trading_symbol: str, qty: int, close_side: str, rows=None, product: str = None):
    """B-1581 (NMDC 13-Nov-2026: the swing rule-exit SELL was confirmed 09:18:57 IST, then the 5-min swing backfill
    sent a fresh SELL SL at 09:19:05 that Kotak rejected "Check T1 holdings ... Used:12, Available:6"; the local row
    still existed because the exit was in flight, and holdings() lists sold shares until T+1). Guard run before any
    NEW stop order, from Kotak's own data: remaining = start-of-day delivery holding (longs only) + today's opening
    fills - today's closes (complete, or a market exit still working). Returns a skip result when remaining <= 0,
    else None. Fails OPEN (None) whenever a Kotak read fails: protecting a held position beats skipping it."""
    if rows is None:
        try:
            rows = order_rows_from_report(kotak_neo.login().order_report())
        except Exception:  # noqa: BLE001
            return None
        if rows is None:
            return None
    opened, closed = today_open_close_qty(rows, kotak_trading_symbol, close_side, product)
    closed += _in_flight_close_qty(rows, kotak_trading_symbol, close_side)
    if closed <= 0:
        return None  # nothing closed today: the common case, no extra Kotak call
    start = 0
    if close_side == "S" and prod_class(product) != "MIS":  # B-2026: a demat holding is never MIS qty
        start = _holdings_gross_qty(kotak_trading_symbol)
        if start is None:
            return None
    remaining = start + opened - closed
    if remaining > 0:
        return None  # e.g. a staged/partial exit: the rest is still held and must stay protected
    return {"ok": False, "order_id": None, "action": "skipped_position_closed",
            "detail": (f"B-1581: Kotak shows {kotak_trading_symbol} already "
                       f"{'sold' if close_side == 'S' else 'bought back'}/exiting today (start-of-day holding "
                       f"{start} + opened {opened} - closed {closed} = {remaining}; asked qty {qty}); no new stop "
                       "on a closed position"),
            "raw_response": None}


def place_real_stop_loss(kotak_trading_symbol: str, qty: int, trigger_price: float, product: str = "CNC") -> dict:
    if _before_equity_open():
        # Same failure shape as a Kotak reject, so callers behave exactly as before, minus the doomed order.
        return {"ok": False, "order_id": None, "trigger_price": trigger_price, "action": "skipped_pre_open",
                "detail": "B-1380: no SL before 09:15 IST (exchange rejects it)", "raw_response": None}
    with _sl_symbol_lock(kotak_trading_symbol):
        if not getattr(_CLOSED_CHECKED, "on", False) or _exit_in_flight(kotak_trading_symbol, "S"):
            # ensure_resting_sl already checked this same book - unless a close started since (B-1581)
            skip = _position_already_closed(kotak_trading_symbol, qty, "S", **_product_kw(product))  # B-2026: MIS only
            if skip is not None:
                skip["trigger_price"] = trigger_price
                return skip
        res = _place_real_stop_loss_unlocked(kotak_trading_symbol, qty, trigger_price, **_product_kw(product))
        if res.get("ok") and res.get("order_id"):
            _RECENT_SL_PLACED[kotak_trading_symbol] = {"order_id": str(res["order_id"]), "qty": int(qty),
                                                       "trigger": float(res.get("trigger_price") or trigger_price),
                                                       "ts": time.time(), "product": _long_product(product)}
        return res


_T1_AVAIL_RE = _re.compile(r"Check T1 holdings.*?Available\s*:\s*(\d+(?:\.\d+)?)", _re.I | _re.S)
_T1_HOLDINGS_RE = _re.compile(r"T1 holdings", _re.I)  # B-1983: any Kotak RMS T1 rejection, with or without a count


def _t1_available_qty(detail):
    """Sellable qty from a Kotak RMS "Check T1 holdings ... Available:N" rejection, else None (B-1767)."""
    m = _T1_AVAIL_RE.search(str(detail or ""))
    if not m:
        return None
    try:
        return int(float(m.group(1)))
    except ValueError:
        return None


def _place_real_stop_loss_unlocked(kotak_trading_symbol: str, qty: int, trigger_price: float, product: str = "CNC") -> dict:
    """B-1304 (UNIONBANK 2026-10-21 09:16 IST, live): an SL whose trigger sat below the
    day's lower price band (159.67 vs a ~162.6 floor after a gap up) was rejected with
    "Order price is outside the valid price range" and the position stayed naked. On that
    rejection only, retry at the tightest-band floor that is still below the market
    (prev close x (1 - band) x 1.003, bands 10/5/2%), so a stop rests instead of nothing.
    The stop is only ever raised toward the market, never above 0.5% under last price."""
    if getattr(_FLOOR_BYPASS, "on", False):  # B-1367: ensure_resting_sl's restore of the just-cancelled stop only
        floor_info = {}
    else:
        trigger_price, floor_info = apply_entry_day_floor(kotak_trading_symbol, trigger_price, "long")  # B-1440
    trigger_price, clamped_from = _preclamp_long_stop(kotak_trading_symbol, trigger_price)  # only ever raises
    trigger_price, market_info = clamp_stop_to_market(kotak_trading_symbol, trigger_price, "long")  # B-1520
    floor_info = {**floor_info, **market_info}
    res = _place_real_stop_loss_once(kotak_trading_symbol, qty, trigger_price, **_product_kw(product))
    avail = _t1_available_qty(res.get("detail")) if not res.get("ok") else None
    if avail is not None and 0 < avail < int(qty or 0):
        # B-1767 (TECHM 30-Nov-2026, bonus ex-date): RMS "Check T1 holdings ... Used:4, Available:2" - only `avail`
        # shares are sellable now (the rest are in T1/corporate-action credit). Protect what can be protected
        # instead of leaving the whole holding bare; the 5-min pass tops it up once Kotak frees the rest.
        _note_rejected(res, f"only {avail} of {qty} sellable per Kotak RMS; retried the stop for {avail} (B-1767)")
        r2 = _place_real_stop_loss_once(kotak_trading_symbol, avail, trigger_price, **_product_kw(product))
        if r2.get("ok"):
            note_t1_sellable_cap(kotak_trading_symbol, avail)  # B-1983: the shortfall is T1, not an alarm, for a while
            r2.update(floor_info)
            r2["partial_qty"] = avail
            r2["requested_qty"] = int(qty)
            return r2
    res.update(floor_info)
    if clamped_from is not None:
        res["band_clamped_from"] = clamped_from
    if res.get("ok") or not _is_price_range_rejection(res.get("detail")):
        return res
    _note_rejected(res, f"stop Rs{float(trigger_price):.2f} was outside the day's price band; retried at the next band floor (B-1304)")
    kb = _kotak_band_stop(kotak_trading_symbol, trigger_price, "long", res.get("detail"))  # B-1554
    if kb is not None:
        r2 = _place_real_stop_loss_once(kotak_trading_symbol, qty, kb, **_product_kw(product))
        if r2.get("ok"):
            r2["band_clamped_from"] = clamped_from if clamped_from is not None else trigger_price
            r2["band_source"] = "kotak_rejection"
            return r2
        _note_rejected(r2, f"stop Rs{kb:.2f} inside Kotak's stated band was still rejected (B-1554)")
        res = r2
        if not _is_price_range_rejection(r2.get("detail")):
            return res
    prev, last = _reference_prices(kotak_trading_symbol)
    if not prev or not last:
        return res
    tick = _tick_size_for(kotak_trading_symbol)
    tried = {round(float(trigger_price), 2)}
    for band in _PRICE_BAND_PCTS:
        cand = _round_to_tick(prev * (1 - band) * 1.003, tick)
        if cand <= trigger_price or cand in tried or cand >= last * 0.995:
            continue
        tried.add(cand)
        r2 = _place_real_stop_loss_once(kotak_trading_symbol, qty, cand, **_product_kw(product))
        if r2.get("ok"):
            r2["band_clamped_from"] = clamped_from if clamped_from is not None else trigger_price
            return r2
        _note_rejected(r2, f"band-floor stop Rs{cand:.2f} was still outside the day's price band; tried the next band")
        res = r2
        if not _is_price_range_rejection(r2.get("detail")):
            break
    return res


# B-1862 (user 2026-12-03 "CAS system is changing from 7th Dec 2026"): NSE's revised Closing Auction Session.
# Until 06-Dec-2026 continuous cash trading ends 15:15 IST and CAS runs 15:15-15:35 (the exchange cancels resting
# SL/SL-M at 15:15 and rejects new ones). From 07-Dec-2026 continuous trading runs to 15:30, CAS 15:30-15:40
# (15:30-15:31 transition, 15:31-15:36 market+limit, 15:36-15:40 limit only, random close in the last 2 min),
# post-close 15:50-16:00; SL/SL-M still not allowed in CAS, so the purge moves to 15:30. F&O trades to 15:45.
NSE_CAS_V2_FROM = (2026, 12, 7)


def nse_cas_start_min(d=None) -> int:
    """Minute of day (IST) at which the cash Closing Auction Session starts on date `d` (default today IST):
    15:15 before 07-Dec-2026, 15:30 from then (B-1862). Resting SL/SL-M are cancelled and new ones rejected from it."""
    import datetime as _dt
    if d is None:
        d = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=5, minutes=30))).date()
    elif isinstance(d, _dt.datetime):
        d = d.date()
    return 15 * 60 + 30 if (d.year, d.month, d.day) >= NSE_CAS_V2_FROM else 15 * 60 + 15


def _in_closing_session(now_ist=None) -> bool:
    import datetime as _dt
    n = now_ist or _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=5, minutes=30)))
    return n.hour * 60 + n.minute >= nse_cas_start_min(n.date())  # B-1862: 15:15 until 06-Dec-2026, 15:30 from 07-Dec


def cancel_converted_stop_orders(kotak_trading_symbol: str, stale_trigger: float) -> list:
    """DABUR 2026-10-08: an SL whose trigger sits at/above the market is converted by
    Kotak into a plain resting LIMIT SELL (order book prcTp "L"), which then looks like
    a target and, because it reserves the shares, makes RMS reject the real SL. Cancel
    only live SELL orders on this symbol that are NOT SL/SL-M and are priced at the stale
    stop level (+-0.05), so a manual order at any other price is never touched. Fresh
    order_report each call; returns the cancelled order ids."""
    done = []
    try:
        rows = kotak_neo.login().order_report().get("data") or []
    except Exception:
        return done
    for row in rows:
        if row.get("trdSym") != kotak_trading_symbol or row.get("trnsTp") != "S":
            continue
        if str(row.get("prcTp", "")).upper() in ("SL", "SL-M"):
            continue
        if str(row.get("ordSt", "")).lower() in _TERMINAL_ORDER_STATUSES:
            continue
        try:
            if abs(float(row.get("prc") or 0) - float(stale_trigger)) > 0.05:
                continue
        except (TypeError, ValueError):
            continue
        oid = row.get("nOrdNo")
        if oid and cancel_real_order(str(oid)).get("ok"):
            done.append(str(oid))
    return done


def ensure_resting_sl(kotak_trading_symbol: str, qty: int, trigger_price: float, allow_unchecked: bool = True,
                      product: str = "CNC") -> dict:
    """B-2026: this is the swing / delivery-holding (CNC) stop path: it places CNC stops, so it scans, adopts and
    replaces only CNC stops (a row with no product field still counts). An MIS position's stop on the same stock is
    never taken as this holding's cover, nor cancelled to re-place it. product=None = every stop (pre-B-2026)."""
    with _sl_symbol_lock(kotak_trading_symbol):
        return _ensure_resting_sl_unlocked(kotak_trading_symbol, qty, trigger_price, allow_unchecked, product)


ORDER_BOOK_READ_RETRY_DELAYS_S = (0.5, 1.5)  # B-1462: a failed order-book read is retried before any fallback


_EMPTY_BOOK_MARKERS = ("no data", "no order", "no record", "not found", "no trade")


def order_rows_from_report(report):
    """B-1481 (live 2026-11-05 09:15-09:17 IST: every overnight holding stayed without an SL for ~2 min because the
    first read of the day returned no `data` list - Kotak's reply for a day with no orders yet - and B-1462 treated
    that as 'unreadable, place nothing'). Returns the row list, [] for Kotak's empty-book reply (no `data` key plus
    a 'no data'-style message or stCode 5203), or None when the reply is genuinely unreadable."""
    if not isinstance(report, dict):
        return None
    rows = report.get("data")
    if isinstance(rows, list):
        return rows
    if rows is None:
        msg = " ".join(str(report.get(k) or "") for k in ("errMsg", "emsg", "message", "msg", "stat", "error")).lower()
        if str(report.get("stCode")) == "5203" or any(m in msg for m in _EMPTY_BOOK_MARKERS):
            return []
    return None


def _read_order_rows_with_retry(sleep=None):
    import time as _t
    sleep = sleep or _t.sleep
    last = None
    for delay in (0.0,) + ORDER_BOOK_READ_RETRY_DELAYS_S:
        if delay:
            sleep(delay)
        try:
            report = _kotak_read("order_report")  # B-1987
            rows = order_rows_from_report(report)
            if isinstance(rows, list):
                return rows, None
            last = ValueError(f"order_report returned no data list: {str(report)[:160]}")
        except Exception as e:  # noqa: BLE001
            last = e
    return None, last


def _ensure_resting_sl_unlocked(kotak_trading_symbol: str, qty: int, trigger_price: float,
                                allow_unchecked: bool = True, product: str = None) -> dict:
    """Scan-then-act SL placement for LONG (swing) positions (2026-10-07, explicit
    user instruction after live rejects: "before placing any new order request you
    need to scan existing order list, then either place new, or cancel current plus
    place new"). Kotak's RMS rejects a second SELL SL for shares already reserved by
    a resting SL ("T1 holdings ... Used:2, Available:1" on a 1-share position), so a
    blind place-new-then-cancel-old can never ratchet, and a blind retry duplicates.
    Fresh Kotak order_report every call (never a cached local id):
      * a live SELL SL covering `qty` at a trigger >= the requested one -> ADOPT it,
        place nothing (a stop is never lowered here);
      * a live SL below the requested trigger (ratchet up) or covering too few shares ->
        cancel every live SL on the symbol, then place the new one; if that placement
        fails, immediately re-place the old trigger so the position is not left naked;
      * none live -> place fresh.
    If the order book itself cannot be read, falls back to a plain place (the old
    behaviour; a duplicate is rejected harmlessly by RMS). Returns place_real_stop_loss's
    shape plus `action` in {adopted_existing, replaced, placed, placed_unchecked,
    replace_failed}; on replace_failed `restored_order_id`/`restored_trigger` describe
    the re-placed old stop when that worked."""
    rows, e = _read_order_rows_with_retry()
    if rows is None:
        if not allow_unchecked:  # B-1462: a periodic re-check never places blind over a possibly-live SL
            return {"ok": False, "order_id": None, "action": "skipped_unreadable_book",
                    "detail": f"Kotak order book unreadable after retries ({e}); nothing placed, next pass retries",
                    "raw_response": None}
        if _in_closing_session():  # B-1444: Kotak rejects SL/SL-M in the CAS session
            return {"ok": False, "order_id": None, "action": "skipped_closing_session",
                    "detail": "no SL placement after 15:15 IST", "raw_response": None}
        res = place_real_stop_loss(kotak_trading_symbol, qty, trigger_price)
        res["action"] = "placed_unchecked"
        res["scan_error"] = str(e)
        return res

    # B-1556: a stop that already triggered is an exit in progress - never place or modify a stop on top of it.
    for row in rows:
        if row.get("trdSym") == kotak_trading_symbol and prod_match(row, product) and is_triggered_stop_row(row, "S"):
            return {"ok": True, "order_id": str(row.get("nOrdNo")), "trigger_price": float(row.get("trgPrc") or 0),
                    "action": "stop_triggered_exit_working", "raw_response": None}
    # B-1581: shares already sold (or a market exit working) today -> the position is gone, never re-protect it.
    skip = _position_already_closed(kotak_trading_symbol, qty, "S", rows, product=product)
    if skip is not None:
        skip["trigger_price"] = trigger_price
        return skip
    live = []
    for row in rows:
        if row.get("trdSym") != kotak_trading_symbol or row.get("trnsTp") != "S" or not prod_match(row, product):
            continue
        if str(row.get("prcTp", "")).upper() not in ("SL", "SL-M"):
            continue
        if str(row.get("ordSt", "")).lower() in _TERMINAL_ORDER_STATUSES:
            continue
        oid = row.get("nOrdNo")
        if not oid:
            continue
        try:
            trg = float(row.get("trgPrc") or 0)
            q = int(float(row.get("qty") or 0))
        except (TypeError, ValueError):
            continue
        live.append({"order_id": str(oid), "trigger": trg, "qty": q})

    # B-1379: an SL this process placed seconds ago may not be in the order book yet; count it as live so a second
    # caller adopts or replaces it instead of placing a duplicate that RMS rejects.
    recent = _RECENT_SL_PLACED.get(kotak_trading_symbol)
    if (recent and time.time() - recent["ts"] < _RECENT_SL_WINDOW_S
            and prod_match({"prod": recent.get("product")}, product)  # B-2026
            and not any(str(r.get("nOrdNo")) == recent["order_id"] for r in rows)):
        live.append({"order_id": recent["order_id"], "trigger": recent["trigger"], "qty": recent["qty"]})

    # B-1440: compare live SLs against the FLOORED stop, so a live SL under the entry-day stop is ratcheted up, never
    # adopted as-is.
    trigger_price, _floor_info = apply_entry_day_floor(kotak_trading_symbol, trigger_price, "long")
    # B-1520: compare against the level that can actually rest (a stop through the market rests just under it), so a
    # live SL already at that level is adopted instead of being cancelled and re-placed every pass.
    trigger_price, _mk_info = clamp_stop_to_market(kotak_trading_symbol, trigger_price, "long")
    desired = _round_to_tick(trigger_price, _tick_size_for(kotak_trading_symbol))
    _CLOSED_CHECKED.on = True
    try:
        res = _ensure_resting_sl_decide(kotak_trading_symbol, qty, trigger_price, desired, live)
    finally:
        _CLOSED_CHECKED.on = False
    if _mk_info:
        res.update(_mk_info)
    return res


# B-1737 (live 25-26 Nov IST: ZYDUSLIFE 10 trail ratchets ~112 s with no resting stop, gaps 7-14 s; APLAPOLLO short
# 17.1 s): a trail raise used to cancel the live SL and then place a new one, so the position was bare between the
# cancel and the new order's confirmation. The trigger is now moved IN PLACE with Kotak's modify-order (the same
# order keeps resting the whole time); only if Kotak refuses the modify does the old cancel-then-place run.
# A raise smaller than TRAIL_MIN_STEP_PCT of the price (e.g. Rs1135.10 -> Rs1136.00) is skipped: it adds a Kotak
# call for no real protection (the stop is never lowered by this; a later bigger raise still moves it).
TRAIL_MIN_STEP_PCT = 0.10
_MODIFY_DONE_STATES = ("complete", "traded", "cancelled", "canceled", "rejected")
_MODIFY_LIVE_STATES = ("trigger pending", "open", "pending", "put order req received", "validation pending",
                       "modify pending", "modify validation pending", "after market order req received")
MODIFY_RECHECK_S = 1.0  # B-1993: one re-read of the order book after a modify whose first read still shows the old trigger


def trail_step_too_small(current_trigger: float, desired: float) -> bool:
    """B-1737: True when a ratchet from current_trigger to desired is under TRAIL_MIN_STEP_PCT of the price."""
    try:
        cur, new = float(current_trigger), float(desired)
        return cur > 0 and abs(new - cur) < cur * TRAIL_MIN_STEP_PCT / 100.0
    except (TypeError, ValueError):
        return False


@_records_send("sl", "real SL trigger modify in place (trail ratchet, B-1737)")
def modify_resting_stop(kotak_trading_symbol: str, order_id: str, qty: int, new_trigger: float,
                        limit_price: float = None, cash_session: bool = True) -> dict:
    """Moves a resting SL order's trigger (and its limit, = trigger, same as _place_real_stop_loss_once) in place.
    Returns {"ok", "order_id", "trigger_price", "action": "modified"} or ok False with `detail`; `terminal`=True
    when the order is no longer live (it triggered, filled or was cancelled) so the caller must NOT place a new
    stop on top of it. Never raises."""
    if _before_equity_open() or (cash_session and _in_closing_session()):
        return {"ok": False, "order_id": order_id, "detail": "no SL modify outside the session"}
    trig = (float(new_trigger) if limit_price is not None
            else _round_to_tick(new_trigger, _tick_size_for(kotak_trading_symbol)))
    price = trig if limit_price is None else float(limit_price)  # options: the precheck's limit under the trigger
    try:
        client = kotak_neo.login()
        resp = client.modify_order(order_id=str(order_id), price=str(price), order_type="SL", quantity=str(int(qty)),
                                   validity="DAY", trigger_price=str(trig))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "order_id": order_id, "detail": f"modify_order raised: {e}"}
    bad = (not isinstance(resp, dict) or resp.get("Error") or resp.get("error")
           or str(resp.get("stat", "ok")).lower() not in ("ok", "success"))
    if bad:
        return {"ok": False, "order_id": order_id, "detail": f"modify refused: {str(resp)[:200]}", "raw_response": resp}
    status = _confirm_order_status(order_id)
    st = str(status.get("status") or "").lower()
    if st in _MODIFY_DONE_STATES:
        return {"ok": False, "order_id": order_id, "terminal": True, "detail": f"order is {st} after modify",
                "raw_response": resp}
    row = status.get("row") or {}
    try:
        seen = float(row.get("trgPrc") or 0)
    except (TypeError, ValueError):
        seen = 0.0
    if seen and abs(seen - trig) > 0.005:
        # B-1993 (2026-12-14 code review): Kotak accepted the modify but its order book can lag a second behind. A
        # single stale read used to return ok=False and the callers then cancelled + re-placed (a bare window) on
        # lag alone. Re-read once after MODIFY_RECHECK_S; a still-live order showing the old trigger is "pending",
        # not failed (the accepted modify is in flight); the next pass re-reads the book and acts on what it shows.
        time.sleep(MODIFY_RECHECK_S)
        status = _confirm_order_status(order_id)
        st = str(status.get("status") or "").lower()
        if st in _MODIFY_DONE_STATES:
            return {"ok": False, "order_id": order_id, "terminal": True, "detail": f"order is {st} after modify",
                    "raw_response": resp}
        row = status.get("row") or {}
        try:
            seen = float(row.get("trgPrc") or 0)
        except (TypeError, ValueError):
            seen = 0.0
        if seen and abs(seen - trig) > 0.005:
            if st in _MODIFY_LIVE_STATES:
                return {"ok": True, "order_id": str(order_id), "trigger_price": trig, "action": "modified",
                        "pending": True, "status_confirmed": False, "raw_response": resp,
                        "detail": f"modify accepted; order book still shows trigger {seen} (wanted {trig}) after "
                                  f"a {MODIFY_RECHECK_S:g}s re-read - Kotak lag, order still {st} (B-1993)"}
            return {"ok": False, "order_id": order_id, "detail": f"order book shows trigger {seen}, wanted {trig}",
                    "raw_response": resp}
    return {"ok": True, "order_id": str(order_id), "trigger_price": trig, "action": "modified", "raw_response": resp,
            "status_confirmed": bool(seen)}


# B-1983 (2026-12-14 code review): protection was "any live SL on the symbol", whatever its qty, so a B-1767 partial
# stop (2 of 4), a fill that added qty, or bonus shares credited later left the rest bare with no alarm. Cover is now
# the SUM of live stop qty per symbol; a shortfall is healed by TOPPING UP (one extra stop for only the uncovered qty
# at the existing stop's trigger, no cancel, so no bare window). A B-1767 T1 partial (Kotak RMS says only N shares are
# sellable now) records a sellable cap for T1_CAP_TTL_S; while the live cover reaches that cap the shortfall is not
# an alarm, and after the TTL the next 5-min pass tries the top-up again (Kotak frees the rest at T+1 / credit).
T1_CAP_TTL_S = 30 * 60
_T1_SELLABLE_CAP: dict = {}  # trdSym -> {"qty": int, "ts": float}
_RECENT_TOPUP: dict = {}  # trdSym -> [{"order_id", "qty", "ts"}]: a top-up the order book may not show yet


def note_t1_sellable_cap(kotak_trading_symbol: str, qty) -> None:
    try:
        q = max(0, int(qty))
    except (TypeError, ValueError):
        return
    _T1_SELLABLE_CAP[kotak_trading_symbol] = {"qty": q, "ts": time.time()}


def t1_sellable_cap(kotak_trading_symbol: str):
    """Sellable qty Kotak RMS last stated for the symbol (B-1767), or None when unknown or older than T1_CAP_TTL_S."""
    e = _T1_SELLABLE_CAP.get(kotak_trading_symbol)
    if not e:
        return None
    if time.time() - e["ts"] > T1_CAP_TTL_S:
        _T1_SELLABLE_CAP.pop(kotak_trading_symbol, None)
        return None
    return e["qty"]


def _stop_row_open_qty(row):
    """Unfilled qty of a live stop row, or None when Kotak gave no readable qty."""
    try:
        q = int(float(row.get("qty")))
    except (TypeError, ValueError):
        return None
    try:
        filled = int(float(row.get("fldQty") or 0))
    except (TypeError, ValueError):
        filled = 0
    return max(0, q - filled)


def live_stop_cover(rows, kotak_trading_symbol: str, is_short: bool = False, product: str = None) -> dict:
    """B-1983: live protective stops on the symbol from Kotak's order book. Returns {"qty": summed unfilled qty of
    live SL/SL-M orders on the protective side (SELL for a long, BUY for a short) plus any top-up this process sent
    that the book does not show yet, "orders": [{order_id, trigger, qty, product}], "triggered": a triggered stop is
    working (B-1556: an exit in progress counts as fully covered), "unknown_qty": a live stop row had no readable qty
    (counted as fully covering, the pre-B-1983 behaviour, so a Kotak field change never starts an alarm loop)}."""
    side = "B" if is_short else "S"
    out = {"qty": 0, "orders": [], "triggered": False, "unknown_qty": False}
    seen_ids = set()
    for row in rows or []:
        if not isinstance(row, dict) or row.get("trdSym") != kotak_trading_symbol:
            continue
        seen_ids.add(str(row.get("nOrdNo")))
        if not prod_match(row, product):
            continue  # B-2026: an MIS stop never covers a CNC holding (or the reverse)
        if is_triggered_stop_row(row, side):
            out["triggered"] = True
            continue
        if row.get("trnsTp") != side or str(row.get("prcTp", "")).upper() not in ("SL", "SL-M"):
            continue
        if str(row.get("ordSt", row.get("stat", ""))).strip().lower() in _TERMINAL_ORDER_STATUSES:
            continue
        q = _stop_row_open_qty(row)
        if q is None:
            out["unknown_qty"] = True
            continue
        try:
            trg = float(row.get("trgPrc") or 0)
        except (TypeError, ValueError):
            trg = 0.0
        out["qty"] += q
        out["orders"].append({"order_id": str(row.get("nOrdNo")), "trigger": trg, "qty": q,
                              "product": row.get("prod")})
    now = time.time()
    for t in _RECENT_TOPUP.get(kotak_trading_symbol, []):
        if (now - t["ts"] < _RECENT_SL_WINDOW_S and t["order_id"] not in seen_ids and t.get("is_short") == is_short
                and prod_match({"prod": t.get("product") or ("MIS" if is_short else "CNC")}, product)):  # B-2026
            out["qty"] += t["qty"]
            out["orders"].append({"order_id": t["order_id"], "trigger": t["trigger"], "qty": t["qty"],
                                  "product": t.get("product")})
    return out


def protection_shortfall(rows, kotak_trading_symbol: str, held_qty, is_short: bool = False, product: str = None) -> dict:
    """B-1983: {"covered_qty", "uncovered_qty", "t1_capped"} for one open position. uncovered_qty 0 = protected
    (full cover, a triggered stop working, an unreadable stop qty, or a B-1767 T1 cap the live cover already meets)."""
    held = int(held_qty or 0)
    cov = live_stop_cover(rows, kotak_trading_symbol, is_short, product)
    if cov["triggered"] or cov["unknown_qty"]:
        return {"covered_qty": held, "uncovered_qty": 0, "t1_capped": False}
    covered = cov["qty"]
    if covered >= held:
        return {"covered_qty": covered, "uncovered_qty": 0, "t1_capped": False}
    cap = None if is_short else t1_sellable_cap(kotak_trading_symbol)
    if covered > 0 and cap is not None and covered >= cap:
        return {"covered_qty": covered, "uncovered_qty": 0, "t1_capped": True}
    return {"covered_qty": covered, "uncovered_qty": held - covered, "t1_capped": False}


def _send_top_up(kotak_trading_symbol: str, uncovered: int, trigger: float, product, is_short: bool,
                 covered: int) -> dict:
    """Places ONE extra stop for `uncovered` shares at `trigger` (the live stop's own level; no floor/clamp, no cancel).
    A long top-up Kotak rejects as T1 ("Available:N") retries once for N when 0 < N < uncovered, else records the cap
    so the shortfall is not an alarm loop (B-1767)."""
    if is_short:
        res = _place_real_short_stop_loss_once(kotak_trading_symbol, uncovered, trigger, str(product or "MIS").upper())
    else:
        res = _place_real_stop_loss_once(kotak_trading_symbol, uncovered, trigger, **_product_kw(product))
        avail = _t1_available_qty(res.get("detail")) if not res.get("ok") else None
        if avail is not None and 0 < avail < uncovered:
            _note_rejected(res, f"top-up: only {avail} of {uncovered} more sellable per Kotak RMS; retried for {avail} "
                                "(B-1767/B-1983)")
            r2 = _place_real_stop_loss_once(kotak_trading_symbol, avail, trigger, **_product_kw(product))
            if r2.get("ok"):
                r2["partial_qty"] = avail
                uncovered, res = avail, r2
            else:
                res = r2
                avail = _t1_available_qty(r2.get("detail"))
        if not res.get("ok") and (avail is not None or _T1_HOLDINGS_RE.search(str(res.get("detail") or ""))):
            note_t1_sellable_cap(kotak_trading_symbol, covered)
            res["t1_capped"] = True
    if res.get("ok") and res.get("order_id"):
        _RECENT_TOPUP.setdefault(kotak_trading_symbol, []).append(
            {"order_id": str(res["order_id"]), "qty": int(uncovered), "trigger": float(res.get("trigger_price") or trigger),
             "product": product, "is_short": is_short, "ts": time.time()})
        _RECENT_TOPUP[kotak_trading_symbol] = [t for t in _RECENT_TOPUP[kotak_trading_symbol]
                                               if time.time() - t["ts"] < _RECENT_SL_WINDOW_S]
    res["topup_qty"] = int(uncovered)
    res["covered_before"] = int(covered)
    return res


def top_up_resting_sl(kotak_trading_symbol: str, held_qty: int, rows, is_short: bool = False, product: str = None) -> dict:
    """B-1983 heal for a position whose live stops cover fewer shares than it holds: one EXTRA stop for only the
    uncovered qty at the existing stop's trigger (the tightest live one), same product. Never cancels the live stop.
    `rows` = a fresh Kotak order book. Returns {"ok", "action", ...}: action "covered" (nothing missing),
    "t1_capped" (Kotak RMS says the rest is not sellable yet), "no_live_stop" (nothing to top up: the caller's
    normal place path owns a fully bare position), "topped_up" (order_id = the new stop) or "topup_failed"."""
    if _before_equity_open() or _in_closing_session():
        return {"ok": False, "order_id": None, "action": "skipped_closing_session",
                "detail": "B-1983: no SL top-up outside 09:15 IST - CAS start (exchange rejects it)"}
    with _sl_symbol_lock(kotak_trading_symbol):
        sf = protection_shortfall(rows, kotak_trading_symbol, held_qty, is_short, product)
        if sf["uncovered_qty"] <= 0:
            return {"ok": True, "order_id": None, "action": "t1_capped" if sf["t1_capped"] else "covered",
                    "covered_qty": sf["covered_qty"]}
        cov = live_stop_cover(rows, kotak_trading_symbol, is_short, product)
        if not cov["orders"]:
            return {"ok": False, "order_id": None, "action": "no_live_stop", "detail": "no live stop to top up"}
        best = (min if is_short else max)(cov["orders"], key=lambda o: o["trigger"])
        if best["trigger"] <= 0:
            return {"ok": False, "order_id": None, "action": "topup_failed", "detail": "live stop has no trigger"}
        res = _send_top_up(kotak_trading_symbol, sf["uncovered_qty"], best["trigger"], best.get("product") or product, is_short,
                           sf["covered_qty"])
        res["action"] = "topped_up" if res.get("ok") else ("t1_capped" if res.get("t1_capped") else "topup_failed")
        res["existing_order_id"] = best["order_id"]
        res.setdefault("trigger_price", best["trigger"])
        return res


def _ensure_resting_sl_decide(kotak_trading_symbol: str, qty: int, trigger_price: float, desired: float,
                              live: list) -> dict:
    if live:
        best = max(live, key=lambda o: o["trigger"])
        if best["trigger"] >= desired - 0.005 and sum(o["qty"] for o in live) >= qty:
            return {"ok": True, "order_id": best["order_id"], "trigger_price": best["trigger"],
                    "action": "adopted_existing", "raw_response": None}
        covered = sum(o["qty"] for o in live)
        if best["trigger"] >= desired - 0.005 and covered < qty and not _in_closing_session():
            # B-1983: the level is right but the live stops cover too few shares (a B-1767 T1 partial, a fill that
            # added qty, bonus shares credited). Top up the missing qty; never cancel the resting stop (bare window).
            cap = t1_sellable_cap(kotak_trading_symbol)
            base = {"ok": True, "order_id": best["order_id"], "trigger_price": best["trigger"], "raw_response": None,
                    "covered_qty": covered}
            if covered > 0 and cap is not None and covered >= cap:
                return dict(base, action="adopted_t1_partial",
                            detail=f"{covered} of {qty} covered; Kotak RMS says only {cap} sellable now (B-1767)")
            top = _send_top_up(kotak_trading_symbol, qty - covered, best["trigger"], "CNC", False, covered)
            if top.get("ok"):
                return dict(base, action="topped_up", topup_order_id=top.get("order_id"), topup_qty=top["topup_qty"])
            # The resting stop still protects `covered` shares at the right level; the 5-min check keeps the
            # shortfall loud (or quiet while T1-capped) and retries the top-up. Never cancel+place for a shortfall.
            return dict(base, action="adopted_t1_partial" if top.get("t1_capped") else "topup_failed",
                        partial=True, detail=f"top-up of {qty - covered} failed: {top.get('detail')}")
        if _in_closing_session():
            # 15:15 IST+: Kotak/NSE reject new cash SLs, so cancelling the live one here
            # would leave the position naked (B-308). Keep what rests; retry next session.
            return {"ok": False, "order_id": best["order_id"], "trigger_price": best["trigger"],
                    "action": "skipped_closing_session", "detail": "no SL replace after 15:15 IST",
                    "raw_response": None}
        if sum(o["qty"] for o in live) >= qty and trail_step_too_small(best["trigger"], desired):
            return {"ok": True, "order_id": best["order_id"], "trigger_price": best["trigger"],
                    "action": "adopted_small_step", "raw_response": None,
                    "detail": f"raise {best['trigger']} -> {desired} under {TRAIL_MIN_STEP_PCT}% (B-1737)"}
        if len(live) == 1 and best["qty"] == qty:
            mod = modify_resting_stop(kotak_trading_symbol, best["order_id"], qty, desired)
            if mod.get("ok"):
                _RECENT_SL_PLACED[kotak_trading_symbol] = {"order_id": str(mod["order_id"]), "qty": int(qty),
                                                           "trigger": float(mod["trigger_price"]), "ts": time.time()}
                return mod
            if mod.get("terminal"):
                mod["action"] = "modify_order_not_live"
                return mod  # the stop triggered/filled meanwhile: an exit is in progress, never stack a new SL
            print(f"[REAL] B-1737 SL modify failed for {kotak_trading_symbol}: {mod.get('detail')} - cancel+place")
        for o in live:
            cancel_real_order(o["order_id"])
        res = place_real_stop_loss(kotak_trading_symbol, qty, desired)
        if res.get("ok"):
            res["action"] = "replaced"
            res["cancelled"] = [o["order_id"] for o in live]
            return res
        # B-1367: the restore re-places the EXACT stop that was just cancelled (a lower stop beats no stop). Flooring
        # it to the very level Kotak just refused would leave the position naked, so the floor is bypassed here only.
        _FLOOR_BYPASS.on = True
        try:
            restore = place_real_stop_loss(kotak_trading_symbol, qty, best["trigger"])
        finally:
            _FLOOR_BYPASS.on = False
        res["action"] = "replace_failed"
        if restore.get("ok"):
            res["restored_order_id"] = restore["order_id"]
            res["restored_trigger"] = restore["trigger_price"]
        return res

    if _in_closing_session():
        # B-1444 (IOC 2 Nov 2026, 6 rejects 15:22-15:31 IST "SL AND SL-M ORDERS NOT ALLOWED IN CAS SESSION"): after the
        # exchange's 15:15 cancel a fresh SL is rejected too; the 09:15 IST protect pass re-places it.
        return {"ok": False, "order_id": None, "action": "skipped_closing_session",
                "detail": "no SL placement after 15:15 IST", "raw_response": None}
    res = place_real_stop_loss(kotak_trading_symbol, qty, trigger_price)
    res["action"] = "placed"
    return res


def place_real_short_stop_loss(kotak_trading_symbol: str, qty: int, trigger_price: float, product: str = "MIS") -> dict:
    """B-1305: short mirror of B-1304's band retry. A buy-stop above the day's upper
    price band is rejected ("outside the valid price range" / "circuit breach") and the
    short stays naked. On that rejection only, retry at the tightest upper-band ceiling
    still above the market (prev close x (1 + band) x 0.997, bands 10/5/2%). The stop is
    only ever lowered toward the market, never below 0.5% over last price."""
    if _before_equity_open():
        # B-1380 short coverage (nse_cm only): pre-open rejects every BUY SL with 16387 / 'Adapter is Logged Off'
        # (00:58 IST 28-Oct). Same failure shape as a Kotak reject, so callers behave exactly as before.
        return {"ok": False, "order_id": None, "trigger_price": trigger_price, "action": "skipped_pre_open",
                "detail": "B-1380: no SL before 09:15 IST (exchange rejects it)", "raw_response": None}
    skip = _position_already_closed(kotak_trading_symbol, qty, "B")  # B-1581: never re-protect a covered short
    if skip is not None:
        skip["trigger_price"] = trigger_price
        return skip
    trigger_price, floor_info = apply_entry_day_floor(kotak_trading_symbol, trigger_price, "short")  # B-1440
    trigger_price, clamped_from = _preclamp_short_stop(kotak_trading_symbol, trigger_price)  # only ever lowers
    trigger_price, market_info = clamp_stop_to_market(kotak_trading_symbol, trigger_price, "short")  # B-1520
    floor_info = {**floor_info, **market_info}
    res = _place_real_short_stop_loss_once(kotak_trading_symbol, qty, trigger_price, product)
    res.update(floor_info)
    if clamped_from is not None:
        res["band_clamped_from"] = clamped_from
    if res.get("ok") or not _is_price_range_rejection(res.get("detail")):
        return res
    _note_rejected(res, f"buy-stop Rs{float(trigger_price):.2f} was outside the day's price band; retried at the next band ceiling (B-1305)")
    kb = _kotak_band_stop(kotak_trading_symbol, trigger_price, "short", res.get("detail"))  # B-1554
    if kb is not None:
        r2 = _place_real_short_stop_loss_once(kotak_trading_symbol, qty, kb, product)
        if r2.get("ok"):
            r2["band_clamped_from"] = clamped_from if clamped_from is not None else trigger_price
            r2["band_source"] = "kotak_rejection"
            return r2
        _note_rejected(r2, f"buy-stop Rs{kb:.2f} inside Kotak's stated band was still rejected (B-1554)")
        res = r2
        if not _is_price_range_rejection(r2.get("detail")):
            return res
    prev, last = _reference_prices(kotak_trading_symbol)
    if not prev or not last:
        return res
    tick = _tick_size_for(kotak_trading_symbol)
    tried = {round(float(trigger_price), 2)}
    for band in _PRICE_BAND_PCTS:
        cand = _round_to_tick(prev * (1 + band) * 0.997, tick)
        if cand >= trigger_price or cand in tried or cand <= last * 1.005:
            continue
        tried.add(cand)
        r2 = _place_real_short_stop_loss_once(kotak_trading_symbol, qty, cand, product)
        if r2.get("ok"):
            r2["band_clamped_from"] = clamped_from if clamped_from is not None else trigger_price
            return r2
        _note_rejected(r2, f"band-ceiling buy-stop Rs{cand:.2f} was still outside the day's price band; tried the next band")
        res = r2
        if not _is_price_range_rejection(r2.get("detail")):
            break
    return res


@_records_send("short_sl", "resting BUY stop-loss to protect an open short position")
def _place_real_short_stop_loss_once(kotak_trading_symbol: str, qty: int, trigger_price: float, product: str = "MIS") -> dict:
    """Short mirror of place_real_stop_loss (2026-09-29) - a resting
    BUY-stop (transaction_type="B") that triggers ABOVE the short's entry
    price, to cover the position if it moves against it. Same order_type
    "SL" (limit gated behind trigger_price), same zero-buffer
    price=trigger_price choice as the long side (see place_real_stop_loss's
    own docstring for why: no tick-size input to discount against safely,
    and this exact price already passed the paper engine's own tick-
    aligned stop-loss computation)."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    trigger_price = _round_to_tick(trigger_price, _tick_size_for(kotak_trading_symbol))
    limit_price = trigger_price
    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=product,
            price=str(limit_price),
            order_type="SL",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="B",
            trigger_price=str(trigger_price),
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)

    return {"ok": True, "order_id": str(order_id), "raw_response": resp,
            "trigger_price": trigger_price, "limit_price": limit_price}


@_records_send("target", "resting LIMIT SELL profit target")
def place_real_target(kotak_trading_symbol: str, qty: int, target_price: float, product: str = "CNC") -> dict:
    """Places a REAL resting LIMIT sell order at Kotak for an already-open
    real position, at the paper engine's own profit target, so a
    favorable price move gets sold and booked at the exchange itself even
    if this app's process is down or hasn't yet reached the tick that
    would notice. See this module's top docstring ("Real resting target
    (profit-booking) orders") for the full reasoning.

    order_type="L" (a plain limit sell, no trigger_price) - not a stop
    order, so none of place_real_stop_loss's algo-tag MARKET-order
    concerns apply here. Same never-raises / rejection-confirmed
    discipline as every other function in this module."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    target_price = _round_to_tick(target_price, _tick_size_for(kotak_trading_symbol))
    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product=_long_product(product),  # B-1578
            price=str(target_price),
            order_type="L",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="S",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)

    return {"ok": True, "order_id": str(order_id), "raw_response": resp, "target_price": target_price}


@_records_send("short_target", "resting LIMIT BUY profit target for a short")
def place_real_short_target(kotak_trading_symbol: str, qty: int, target_price: float) -> dict:
    """Short mirror of place_real_target (2026-09-29) - a resting LIMIT
    BUY order at the short's profit target (BELOW entry price), to cover
    and book the gain at the exchange itself. order_type="L", no
    trigger_price, same as the long side - a plain limit order, not a
    stop, so none of the SL algo-tag concerns apply here either."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    target_price = _round_to_tick(target_price, _tick_size_for(kotak_trading_symbol))
    try:
        resp = client.place_order(
            exchange_segment="nse_cm",
            product="MIS",
            price=str(target_price),
            order_type="L",
            quantity=str(qty),
            validity="DAY",
            trading_symbol=kotak_trading_symbol,
            transaction_type="B",
        )
    except Exception as e:
        return {"ok": False, "detail": f"place_order raised: {e}"}

    order_id = resp.get("nOrdNo") if isinstance(resp, dict) else None
    if not order_id:
        return {"ok": False, "detail": f"no order id in response: {resp}", "raw_response": resp}

    status = _confirm_order_status(order_id)
    if status["status"] == "rejected":
        return _rejected_result(order_id, status, resp)

    return {"ok": True, "order_id": str(order_id), "raw_response": resp, "target_price": target_price}


@_records_send("cancel", "cancel of a resting order")
def cancel_real_order(order_id: str) -> dict:
    """Cancels a real resting order (e.g. a stop-loss placed by
    place_real_stop_loss) at Kotak. Never raises - a cancel failure (the
    order already filled, already cancelled, or a transient API error) is
    reported back, never thrown; the caller treats a failed cancel as
    best-effort (see main.py's real-SL sync/exit call sites) since the
    exchange itself is always the source of truth on whether a given
    order can still be cancelled."""
    try:
        client = kotak_neo.login()
    except Exception as e:
        return {"ok": False, "detail": f"login failed: {e}"}

    try:
        resp = client.cancel_order(order_id=str(order_id))
    except Exception as e:
        return {"ok": False, "detail": f"cancel_order raised: {e}"}

    if isinstance(resp, dict) and resp.get("error"):
        return {"ok": False, "detail": str(resp["error"]), "raw_response": resp}
    return {"ok": True, "raw_response": resp}
