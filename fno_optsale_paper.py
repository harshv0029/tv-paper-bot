"""B-2258 (user 2026-12-29: "whenever the pfnet is greater than 1, irrespective of capital reqwuired, then build it, wire it for real
money"): View 7 weekly option sales, the paper side. The real side is fo_optsale_real.py; there is no order call in this file.

The user's commentary: sell a far weekly NIFTY call at about 25 every week; one gap week takes months of profit back; so buy the call
100 points higher and halve the size before events. As told it lost (docs/STRATEGY_LEARNINGS.md 2026-12-29): naked 0.91, hedged 0.71.
What made money is a stop inside the day instead of the hedge. One option worth about 0.1% of the index is sold:
  nifty_call3   NIFTY call, 3 sessions before the weekly expiry
  sensex_call5  SENSEX call, 5 sessions before (3 to 6: the previous expiry day)
  nifty_put2    NIFTY put, 2 sessions before
Stop: out at 3x the premium (a loss of 2x). Trail: once the option is worth half or less in the last 15 minutes of a day, out at 1.5x.
Held to 15:10 IST on expiry day. Rows live in View 7's own table (structure "osale"), main.py's same-day View 7 rules skip them."""
from __future__ import annotations

import json
import math
import time

import fno_strangle_paper as _s

STRUCTURE = "osale"
PREM_PCT, PREM_TOL = 0.001, 0.4      # premium as a share of the index; |ln| tolerance, as in the backtest
STOP_X, HALF, TRAIL_X = 3.0, 0.5, 1.5
TRAIL_FROM_MIN = 15 * 60 + 15
CAPITAL_PCT = _s.CAPITAL_PCT
ENTRY_FROM_MIN, ENTRY_TO_MIN = _s.ENTRY_FROM_MIN, _s.ENTRY_TO_MIN
EXIT_MIN, EXIT_LAST_MIN = _s.EXIT_MIN, _s.EXIT_LAST_MIN
EVERY_S = 60
CELLS = {"nifty_call3": ("NIFTY", "CE", 3), "sensex_call5": ("SENSEX", "CE", "expiry_day"), "nifty_put2": ("NIFTY", "PE", 2)}
_ST = {"last_ts": 0.0}


def variants() -> tuple:
    return tuple({"structure": STRUCTURE, "k": 0, "kind": kind, "underlying": c[0], "right": c[1], "when": c[2], "trail": None, "target": None,
                  "hold_min": 60 * 24 * 60, "loss_frac": None, "exit": "stop3x_trail_expiry",
                  "tag": f"fno_multileg__osale_{kind}__{'bearish' if c[1] == 'CE' else 'bullish'}__1m__p0d1_sl3x_half1d5x_expiry__v1"}
                 for kind, c in CELLS.items())


def entry_day(m, when, exps, today):
    """The weekly expiry to sell today, or None."""
    ahead = sorted(e for e in exps if e > today)
    if not ahead:
        return None
    n = _s.sessions_between(m, today, ahead[0])
    ok = (today in exps and 3 <= n <= 6) if when == "expiry_day" else n == when
    return ahead[0] if ok else None


def next_stop(entry, stop, last, mins) -> float:
    """The stop after this look at the price; it only ever comes down."""
    if mins >= TRAIL_FROM_MIN and 0 < last <= HALF * entry:
        return min(stop, round(TRAIL_X * entry, 2))
    return stop


# ---------------------------------------------------------------- one pass
def _enter(m, conn, q, now, now_ts, note) -> list:
    day, today, acts = now.strftime("%Y-%m-%d"), now.date(), []
    for var in variants():
        u = var["underlying"]
        exp = entry_day(m, var["when"], {r[0] for r in q.contracts(u)[0]}, today)
        if exp is None or conn.execute("SELECT 1 FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? AND (day = ? OR status = 'open')",
                                       (var["tag"], u, day)).fetchone():
            continue
        spot = _s._num((m._fno_kotak_spot(u) or (None,))[0])
        lg = q.pick(u, exp, var["right"], PREM_PCT * spot, spot, True) if spot > 0 else None
        if lg is None or abs(math.log(lg["entry"] / (PREM_PCT * spot))) > PREM_TOL:
            note(var["tag"], f"{u} skipped_no_traded_strike" if spot > 0 else f"{u} skipped_no_live_index_price")
            continue
        stop = round(STOP_X * lg["entry"], 2)
        why = f"{u} at {spot:.2f}: sold {lg['contract']} at {lg['entry']}, stop {stop}"
        acts.append(m._fno_ml_open(conn, var, u, [lg], why, now_ts, day, {"spot": spot, "credit": lg["entry"], "stop": stop}))
        conn.commit()  # never hold the write lock while the next index waits for a quote
    return acts


def _manage(m, conn, q, row, now, now_ts, note) -> list:
    fml, legs, meta = m._fml, json.loads(row["legs"]), json.loads(row["entry_meta"] or "{}")
    var = fml.BY_TAG.get(row["tag"]) or {"structure": STRUCTURE, "k": 0}
    lg, mins, today = legs[0], now.hour * 60 + now.minute, now.date()
    exp = _s._exp(lg)
    if exp < today:  # the bot was down on expiry day: no price for that day, so the row is left out of the statistics
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "stale_after_expiry", now_ts)]
    px = _s._num(q.ask(lg["seg"], [lg["token"]])[lg["token"]].get("ltp"))
    if px > 0:
        lg["last"] = px
    if exp == today and mins >= EXIT_MIN and (px > 0 or mins >= EXIT_LAST_MIN):
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "expiry_day_1510", now_ts)]
    if not px > 0:
        note(row["tag"], f"{row['underlying']} skipped_leg_quote_missing")
        return []
    stop = float(meta.get("stop") or STOP_X * lg["entry"])
    if px >= stop:
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "stop", now_ts)]
    meta["stop"] = next_stop(lg["entry"], stop, px, mins)
    now_v = fml.mark(legs)
    conn.execute("UPDATE fno_ml_paper_trades SET legs = ?, entry_meta = ?, last_value = ?, last_ts = ?, peak_value = ?, trough_value = ?, stop_value = ? "
                 "WHERE id = ?", (json.dumps(legs), json.dumps(meta), now_v, now_ts, max(row["peak_value"], now_v), min(row["trough_value"], now_v),
                                  -meta["stop"], row["id"]))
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
        for r in rows:
            lg = json.loads(r["legs"])[0]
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
        m._FNO_ML_HEALTH["last_error"] = f"option sales: {str(e)[:180]}"
        print(f"[FNO_ML] option sale cells failed (non-fatal): {str(e)[:200]}")
    return acts
