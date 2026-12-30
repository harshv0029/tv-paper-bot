"""B-2257 (user 2026-12-29: "whenever the pfnet is greater than 1, irrespective of capital reqwuired, then build it, wire it for real
money"): View 7 ratio spreads, the paper side. The real side is fo_ratio_real.py; there is no order call in this file.

The user's commentary: buy 1 option, sell 1 further out, sell 3 still further out (NIFTY 25,300 / 25,450 / 25,700 calls), out when
the index reaches the break-even beyond the 3 sold ones. Widths are 0.6% and 1.6% of the index, as in the commentary. As told (NIFTY,
calls, bought on the previous expiry day) it lost: PFnet 0.89. Wired are the forms above 1 (docs/STRATEGY_LEARNINGS.md 2026-12-29):
  put3         puts, NIFTY and SENSEX, 3 sessions before the weekly expiry, bought strike 1% below the index
  call_nifty3  calls, NIFTY, 3 sessions before, bought strike at the index
  call_sensex4 calls, SENSEX, 4 sessions before, bought strike 0.5% above the index
Exit: the index at the break-even, else 15:10 IST on expiry day. Differences from the backtest: entry 15:00-15:12 IST and exit 15:10,
not the close; the break-even is checked every minute, the backtest used the day's high and low.
Rows live in View 7's own table (structure "ratio3") and are held over days, so main.py's same-day View 7 rules skip them. A leg's
`side` carries its lots: 1, -1, -3."""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from statistics import NormalDist

import fno_strangle_paper as _s

STRUCTURE = "ratio3"
LOTS = (1, -1, -3)
WIDTHS = (0.6, 1.6)          # % of the index from the bought strike to the two sold ones
STRIKE_TOL_PCT = 0.35        # a strike further than this from its place is not used
CAPITAL_PCT = 0.32           # margin of one set as a share of one lot's contract value: the commentary's Rs 5.23 lakh, for the % column
MIN_LOTS = _s.MIN_LOTS
ENTRY_FROM_MIN, ENTRY_TO_MIN = _s.ENTRY_FROM_MIN, _s.ENTRY_TO_MIN
EXIT_MIN, EXIT_LAST_MIN = _s.EXIT_MIN, _s.EXIT_LAST_MIN
EVERY_S = 60
CELLS = {"put3": ("PE", 3, 1.0, ("NIFTY", "SENSEX")), "call_nifty3": ("CE", 3, 0.0, ("NIFTY",)), "call_sensex4": ("CE", 4, 0.5, ("SENSEX",))}
_ST = {"last_ts": 0.0}
_N = NormalDist().cdf


def variants() -> tuple:
    return tuple({"structure": STRUCTURE, "k": 0, "kind": kind, "right": c[0], "sessions": c[1], "start_pct": c[2], "underlyings": c[3],
                  "trail": None, "target": None, "hold_min": 60 * 24 * 60, "loss_frac": None, "exit": "breakeven_expiry",
                  "tag": f"fno_multileg__ratio3_{kind}__{'bearish' if c[0] == 'PE' else 'bullish'}__1m__w0d6_1d6_breakeven_expiry__v1"}
                 for kind, c in CELLS.items())


def sign(right) -> int:
    return 1 if right == "CE" else -1


def breakeven(legs):
    """The index level at which the set is back to zero at expiry, beyond the 3 sold strikes; None when it can never make money."""
    g = sign(legs[0]["option_type"])
    k = [float(lg["strike"]) for lg in legs]
    best = g * (k[1] - k[0]) - sum(lg["side"] * lg["entry"] for lg in legs)
    return round(k[2] + g * best / 3.0, 2) if best > 0 else None


def reached(legs, be, spot) -> bool:
    return bool(be) and spot > 0 and sign(legs[0]["option_type"]) * (spot - be) >= 0


def bs(spot, strike, years, vol, right) -> float:
    s = vol * math.sqrt(max(years, 1e-6))
    d = math.log(spot / strike) / s + s / 2
    c = spot * _N(d) - strike * _N(d - s)
    return c if right == "CE" else c - spot + strike


def price_at(spot_to, spot, strike, years, premium, right) -> float:
    """This option's price if the index stood at `spot_to` now, at the volatility its premium shows now."""
    lo, hi = 0.02, 3.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if bs(spot, strike, years, mid, right) > premium else (mid, hi)
    return bs(spot_to, strike, years, hi, right)


def years_left(now, expiry: dt.date) -> float:
    return max((dt.datetime.combine(expiry, dt.time(15, 30)) - now.replace(tzinfo=None)).total_seconds(), 60.0) / (365 * 86400.0)


# ---------------------------------------------------------------- one pass
def _pick(q, m, u, exp, cp, want, spot):
    """The traded strike nearest `want`, or None."""
    rows, seg = q.contracts(u)
    lad = sorted((r for r in rows if r[0] == exp and r[2] == cp and abs(r[1] - want) <= STRIKE_TOL_PCT / 100 * spot), key=lambda r: abs(r[1] - want))[:8]
    got = q.ask(seg, [r[3] for r in lad]) if lad else {}
    for r in lad:
        px = _s._num(got[r[3]].get("ltp"))
        if px > 0 and _s._num(got[r[3]].get("last_volume")) / max(r[4], 1) >= MIN_LOTS:
            label = exp.strftime("%d-%b-%Y")
            row = {"underlying": u, "strikePrice": r[1], "optionType": cp, "expiryDate": label}
            return {"contract": m._fno_label(row), "option_type": cp, "strike": r[1], "expiry": label, "entry": px, "last": px, "token": r[3],
                    "seg": seg, "spot": round(spot, 2)}
    return None


def build(q, m, u, var, exp, spot):
    g, legs = sign(var["right"]), []
    for lots, w in zip(LOTS, (0.0,) + WIDTHS):
        lg = _pick(q, m, u, exp, var["right"], spot * (1 + g * (var["start_pct"] + w) / 100), spot)
        if lg is None:
            return None, "skipped_no_traded_strike"
        legs.append(dict(lg, side=lots))
    k = [g * lg["strike"] for lg in legs]
    if not k[0] < k[1] < k[2]:
        return None, "skipped_strikes_not_in_order"
    return (legs, None) if breakeven(legs) else (None, "skipped_no_profit_possible")


def _enter(m, conn, q, now, now_ts, note) -> list:
    fml, day, today, acts = m._fml, now.strftime("%Y-%m-%d"), now.date(), []
    for var in variants():
        for u in var["underlyings"]:
            exps = sorted({r[0] for r in q.contracts(u)[0] if r[0] > today})
            if not exps or _s.sessions_between(m, today, exps[0]) != var["sessions"]:
                continue
            if conn.execute("SELECT 1 FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? AND (day = ? OR status = 'open')",
                            (var["tag"], u, day)).fetchone():
                continue
            spot = _s._num((m._fno_kotak_spot(u) or (None,))[0])
            legs, skip = build(q, m, u, var, exps[0], spot) if spot > 0 else (None, "skipped_no_live_index_price")
            if legs is None:
                note(var["tag"], f"{u} {skip}")
                continue
            be = breakeven(legs)
            why = (f"{u} at {spot:.2f}: bought 1 {legs[0]['contract']} at {legs[0]['entry']}, sold 1 {legs[1]['contract']} at {legs[1]['entry']} "
                   f"and 3 {legs[2]['contract']} at {legs[2]['entry']}; out if the index reaches {be:.2f}")
            acts.append(m._fno_ml_open(conn, var, u, legs, why, now_ts, day, {"spot": spot, "credit": round(-fml.mark(legs, "entry"), 4), "breakeven": be}))
            conn.commit()  # never hold the write lock while the next index waits for a quote
    return acts


def _manage(m, conn, q, row, now, now_ts, note) -> list:
    fml, legs = m._fml, json.loads(row["legs"])
    var = fml.BY_TAG.get(row["tag"]) or {"structure": STRUCTURE, "k": 0}
    mins, today, exp = now.hour * 60 + now.minute, now.date(), _s._exp(legs[0])
    if exp < today:  # the bot was down on expiry day: no price for that day, so the row is left out of the statistics
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "stale_after_expiry", now_ts)]
    fresh = 0
    for lg in legs:
        px = _s._num(q.ask(lg["seg"], [lg["token"]])[lg["token"]].get("ltp"))
        if px > 0:
            lg["last"], fresh = px, fresh + 1
    complete = fresh == len(legs)
    if exp == today and mins >= EXIT_MIN and (complete or mins >= EXIT_LAST_MIN):
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "expiry_day_1510", now_ts)]
    if not complete:
        note(row["tag"], f"{row['underlying']} skipped_leg_quote_missing")
        return []
    spot = _s._num((m._fno_kotak_spot(row["underlying"]) or (None,))[0])
    if reached(legs, json.loads(row["entry_meta"] or "{}").get("breakeven"), spot):
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "index_at_breakeven", now_ts)]
    now_v = fml.mark(legs)
    conn.execute("UPDATE fno_ml_paper_trades SET legs = ?, last_value = ?, last_ts = ?, peak_value = ?, trough_value = ? WHERE id = ?",
                 (json.dumps(legs), now_v, now_ts, max(row["peak_value"], now_v), min(row["trough_value"], now_v), row["id"]))
    return []


def tick(m, conn, now=None, now_ts=None, force=False) -> list:
    """main.py's hook, inside the View 7 pass. Never raises: View 7's own cells must not stop."""
    now, now_ts, acts = now or m.ist_now(), time.time() if now_ts is None else now_ts, []
    if not force and now_ts - _ST["last_ts"] < EVERY_S:
        return acts
    _ST["last_ts"] = now_ts
    try:
        now = now.replace(tzinfo=None)
        if not m._nse_regular_trading_day(now):
            return acts

        def note(tag, why):
            m._fno_ml_skip(tag, why, now_ts)
        q = _s.Quotes(m)
        rows = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ?", (STRUCTURE,)).fetchall()
        by_seg = {}
        for r in rows:  # every held leg in one quote batch per exchange
            for lg in json.loads(r["legs"]):
                by_seg.setdefault(lg["seg"], []).append(lg["token"])
        for seg, toks in by_seg.items():
            q.ask(seg, toks)
        for r in rows:
            acts += _manage(m, conn, q, r, now, now_ts, note)
            conn.commit()
        if ENTRY_FROM_MIN <= now.hour * 60 + now.minute <= ENTRY_TO_MIN:
            acts += _enter(m, conn, q, now, now_ts, note)
        conn.commit()
        if acts:
            m.sync_generic_tables_external(only=(m._FNO_ML_TABLE,))
    except Exception as e:  # noqa: BLE001
        conn.commit()  # rows already written stay (B-2239)
        m._FNO_ML_HEALTH["last_error"] = f"ratios: {str(e)[:180]}"
        print(f"[FNO_ML] ratio cells failed (non-fatal): {str(e)[:200]}")
    return acts
