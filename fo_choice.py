"""B-2191 / B-2193 (user 23-Dec-2026 "keep checking if money is enough for the option selling then prefer that", "prefer the future
... if the capital is enough", "Build with 1% limit"): which contract a real entry uses. Pure: no network, no database, no clock.

choose(...) says sell_option or future only when EVERY test below passes, else the trade is made as today (buy_option / shares):
  * Kotak's own margin answer for this very contract is there, and margin + reserve fits half of the free cash (the other tranche);
  * loss at the stop, with charges and slippage, fits 1% of that half (the risk limit is not a setting here);
  * the same loss fits what is left of today's loss room (realised loss and every open stop already taken off);
  * the seller / futures version has a measured PFnet above 1.00 at its own cost and passes the view's own viability rule.
Anything unknown or not a number fails its test. The reserve is money kept back for the daily mark-to-market."""
from __future__ import annotations

import math

TRANCHES = 2                 # = main.CAPITAL_TRANCHES (asserted in the tests)
RISK_PCT = 1.0               # = main.REAL_RISK_PCT_MAX (asserted in the tests)
FUT_RESERVE_PCT = 5.0        # reserve of a future: 5% of the contract value (one bad day), or twice the loss at the stop if that is more
SLIPPAGE_PCT = {"option": 1.0, "future": 0.05}      # per side, % of the price: assumed, not measured
AS_TODAY = {"option": "buy_option", "future": "shares"}
WANTED = {"option": "sell_option", "future": "future"}


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def loss_at_stop(kind, side, price, stop, qty, charges):
    """Rupees lost if the stop fills: distance x quantity + slippage on both sides + charges. None when the stop is unknown or
    not on the losing side."""
    price, stop, qty, charges = map(_num, (price, stop, qty, charges))
    if None in (price, stop, qty, charges) or min(price, stop, qty) <= 0 or charges < 0:
        return None
    dist = stop - price if side == "S" else price - stop
    if dist <= 0:
        return None
    return round(qty * (dist + (price + stop) * SLIPPAGE_PCT[kind] / 100.0) + charges, 2)


def reserve(kind, price, qty, loss):
    return round(max(2 * loss, price * qty * FUT_RESERVE_PCT / 100.0) if kind == "future" else loss, 2)


def choose(kind, *, side, price, stop, qty, charges, free_cash, risk_left, margin, stats, hedged_margin=None) -> dict:
    """kind = "option" (sell to open, side "S") or "future" (side "B" / "S"). margin / hedged_margin = {"ok", "reqd_margin_inr"} from
    Kotak, or None. stats = {"pfnet", "trades", "viable", "why"} of the seller / futures version, or None.
    Returns {"choice", "why", numbers..., "hedged_fits": information only}."""
    out = {"choice": AS_TODAY[kind], "why": "", "loss_at_stop": None, "margin": None, "reserve": None, "usable": None, "hedged_fits": None}

    def no(why):
        out["why"] = f"as today ({AS_TODAY[kind].replace('_', ' ')}): {why}"
        return out
    cash, left = _num(free_cash), _num(risk_left)
    if cash is None or cash <= 0:
        return no("free Kotak cash unknown")
    usable = out["usable"] = round(cash / TRANCHES, 2)
    st = stats or {}
    pf, n = _num(st.get("pfnet")), _num(st.get("trades"))
    if pf is None or not n:
        return no("no measured PFnet of its own for this version")
    if not pf > 1.0:
        return no(f"its own PFnet {pf:.2f} is not above 1.00")
    if st.get("viable") is not True:
        return no(f"it does not pass the viability rule ({st.get('why') or 'unknown'})")
    loss = out["loss_at_stop"] = loss_at_stop(kind, side, price, stop, qty, charges)
    if loss is None:
        return no("price, stop, lot or charges unknown, or the stop is on the wrong side")
    cap = usable * RISK_PCT / 100.0
    if loss > cap:
        return no(f"loss at the stop Rs{loss:,.0f} is over 1% of half the free cash (Rs{cap:,.0f})")
    if left is None:
        return no("today's loss room unknown")
    if loss > left:
        return no(f"loss at the stop Rs{loss:,.0f} is over what is left of today's loss room (Rs{left:,.0f})")
    keep = out["reserve"] = reserve(kind, float(price), float(qty), loss)

    def fits(m):
        need = _num((m or {}).get("reqd_margin_inr"))
        return None if need is None or need <= 0 else (m.get("ok") is True and need + keep <= usable)
    need = out["margin"] = _num((margin or {}).get("reqd_margin_inr"))
    ok = fits(margin)
    if ok is None:
        return no("Kotak gave no margin figure")
    if not ok:
        out["hedged_fits"] = fits(hedged_margin)
        return no((f"margin Rs{need:,.0f} + reserve Rs{keep:,.0f} is over half the free cash (Rs{usable:,.0f})" if need + keep > usable
                   else "Kotak's margin check refused it") + ("; with a bought further strike it would fit (information only)" if out["hedged_fits"] else ""))
    out["choice"] = WANTED[kind]
    out["why"] = (f"{WANTED[kind].replace('_', ' ')}: margin Rs{need:,.0f} + reserve Rs{keep:,.0f} fits Rs{usable:,.0f}, loss at the stop "
                  f"Rs{loss:,.0f} fits Rs{cap:,.0f}, PFnet {pf:.2f} on {int(n)} trades")
    return out
