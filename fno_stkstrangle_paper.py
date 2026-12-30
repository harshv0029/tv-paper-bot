"""B-2259 (user 2026-12-29: "whenever the pfnet is greater than 1 ... build it, wire it for real money"; 2026-12-30: "Build it backtest
it and then decide basis the pfnet"): View 7's sold strangle on STOCK options, the paper side. The real side is fo_strangle_real.py;
there is no order call in this file.

Rule (the 3x rule of fno_strangle_paper.py on a stock's monthly options): 10 sessions before expiry sell a call and a put, each worth
about 0.2% of the share price. Out at 15:10 IST four sessions before expiry, ahead of the physical-delivery days. Out at once when the
pair has lost 2x the premium collected. In the last half hour of a day: a leg worth 3x the other has the cheap leg booked and a new
one sold at its own premium. Confirmed news on the stock, good or bad, closes it and keeps a new one out.
Stocks: the 60 with the most option contracts traded in the calendar year before (NAMES; the backtest ranked the same way, refresh each
January). The contract lists are read one stock at a time from noon on an entry day, so 15:00 finds them ready.
Rows live in View 7's own table (structure "stkstr"); main.py's same-day View 7 rules skip them."""
from __future__ import annotations

import json
import time

import fno_strangle_paper as _s

STRUCTURE = "stkstr"
KIND = "stk10x4"
SESSIONS_IN, SESSIONS_OUT = 10, 4
STOP_X_CREDIT = _s.STOP_X_CREDIT
CAPITAL_PCT = 0.20                       # 1-lot margin as a share of the contract value: an estimate for the % column, not Kotak's figure
PRELOAD_FROM_MIN = 12 * 60
ENTRY_FROM_MIN, ENTRY_TO_MIN = 14 * 60 + 45, 15 * 60 + 12
ADJUST_FROM_MIN = 15 * 60
EXIT_MIN = _s.EXIT_MIN
EVERY_S, PASS_BUDGET_S, PRELOAD_PER_PASS = 60, 20, 2
NAMES = tuple("""RELIANCE HDFCBANK TCS INFY SBIN MARUTI DIXON BSE ITC ICICIBANK BHARTIARTL LT TMPV AXISBANK HAL INDIGO TRENT MCX BEL HCLTECH
M&M VEDL TATASTEEL ETERNAL BAJAJ-AUTO TITAN ADANIENT BAJFINANCE COALINDIA HINDALCO SUNPHARMA COFORGE HINDUNILVR EICHERMOT HINDZINC
KALYANKJIL PERSISTENT WIPRO NTPC PAYTM ONGC HEROMOTOCO BHEL ASIANPAINT JIOFIN DIVISLAB ADANIPORTS POWERINDIA POLICYBZR SHRIRAMFIN
SOLARINDS KOTAKBANK POLYCAB TATAPOWER ULTRACEMCO APOLLOHOSP SWIGGY ABB WAAREEENER MUTHOOTFIN""".split())
_ST = {"last_ts": 0.0, "day": None, "ready": {}, "tried": {}}


def variants() -> tuple:
    return ({"structure": STRUCTURE, "k": 0, "kind": KIND, "trail": None, "target": None, "hold_min": 60 * 24 * 60, "loss_frac": STOP_X_CREDIT,
             "exit": "adj3x_sl2x_4before", "tag": "fno_multileg__stkstr_d10x4__neutral_short__1m__p0d2_adj3x_sl2x_4before__v1"},)


def entry_expiry(m, today):
    """The monthly expiry to sell today (NIFTY's list: stock options end the same day), or None."""
    return (_s.due_expiries(m, "M", {r[0] for r in (m._fno_kotak_contracts("NIFTY")[0] or [])}, today) or (None,))[0]


def leave_now(m, today, exp, mins) -> bool:
    left = _s.sessions_between(m, today, exp)
    return left < SESSIONS_OUT or (left == SESSIONS_OUT and mins >= EXIT_MIN)


def news_against(m, u) -> str | None:
    """Confirmed news either way: a sold strangle loses on a big move in both directions."""
    return m._news_blocks_entry(f"{u}.NS", "long") or m._news_blocks_entry(f"{u}.NS", "short")


class Quotes(_s.Quotes):
    span, exp = 0.25, None

    def contracts(self, u):
        if u not in _ST["ready"] and self.exp:                  # an adjustment on a day without entries: only that stock's list
            _load(u, self.exp)
        return _ST["ready"].get(u) or [], "nse_fo"

    def spot(self, u) -> float:
        return _s._num(self.m._news_live_ltp(f"{u}.NS"))       # the live feed's price, only while it is fresh and the market is open


def _load(u, exp) -> bool:
    """One stock's contracts of this expiry, from the day's list the real order side reads too."""
    import nse_fo_chain as c
    out = []
    for ot in ("ce", "pe"):
        rows, _ = c._fo_rows(u, option_type=ot)
        for r in rows or []:
            try:
                if c._parse_expiry(r["pExpiryDate"]) == exp and str(r.get("pOptionType", "")).strip().lower() == ot:
                    out.append((exp, float(r["dStrikePrice;"]) / 100.0, ot.upper(), str(r["pSymbol"]), int(r.get("lLotSize") or 1)))
            except (KeyError, TypeError, ValueError):
                continue
    _ST["ready"][u] = out
    return bool(out)


# ---------------------------------------------------------------- one pass
def _enter(m, conn, q, exp, now, now_ts, note) -> list:
    var, day, acts, t0 = variants()[0], now.strftime("%Y-%m-%d"), [], time.time()
    taken = {r[0] for r in conn.execute("SELECT underlying FROM fno_ml_paper_trades WHERE tag = ? AND (day = ? OR status = 'open')", (var["tag"], day))}
    for u in sorted((u for u in NAMES if u not in taken), key=lambda u: _ST["tried"].get(u, 0)):       # the longest waiting first
        if time.time() - t0 > PASS_BUDGET_S:
            break
        _ST["tried"][u] = now_ts
        if not _ST["ready"].get(u) and not _load(u, exp):
            note(var["tag"], f"{u} skipped_no_contracts")
            continue
        if news_against(m, u):
            note(var["tag"], f"{u} skipped_news_avoid")
            continue
        spot = q.spot(u)
        legs, skip = _s._entry_legs(q, m, u, exp, exp, spot) if spot > 0 else (None, "skipped_no_live_share_price")
        if legs is None:
            note(var["tag"], f"{u} {skip}")
            continue
        why = f"{u} at {spot:.2f}: sold {legs[0]['contract']} at {legs[0]['entry']} and {legs[1]['contract']} at {legs[1]['entry']}"
        meta = {"spot": spot, "credit": round(-m._fml.mark(legs, "entry"), 4), "adjusts": 0}
        acts.append(m._fno_ml_open(conn, var, u, legs, why, now_ts, day, meta))
        conn.commit()  # never hold the write lock while the next stock waits for a quote
    return acts


def _manage(m, conn, q, row, now, now_ts, note) -> list:
    fml, u = m._fml, row["underlying"]
    var = fml.BY_TAG.get(row["tag"]) or variants()[0]
    legs, meta = json.loads(row["legs"]), json.loads(row["entry_meta"] or "{}")
    mins, today, live = now.hour * 60 + now.minute, now.date(), _s.live_legs(legs)
    if mins < 9 * 60 + 16 or mins >= 15 * 60 + 30:
        return []

    def close(why):
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), why, now_ts)]
    exp = min(_s._exp(lg) for lg in live)
    if exp < today:  # the bot was down for days: no price, so the row is left out of the statistics
        return close("stale_after_expiry")
    fresh = 0
    for lg in live:
        px = _s._num(q.ask(lg["seg"], [lg["token"]])[lg["token"]].get("ltp"))
        if px > 0:
            lg["last"], fresh = px, fresh + 1
    if leave_now(m, today, exp, mins):
        return close("out_4_sessions_before_expiry")
    against = news_against(m, u)
    if against:
        return close(f"news_exit: {against}"[:200])
    if fresh != len(live):
        note(row["tag"], f"{u} skipped_leg_quote_missing")
        return []
    credit, acts = _s._num(meta.get("credit")), []
    if credit > 0 and fml.mark(legs) - fml.mark(legs, "entry") <= -STOP_X_CREDIT * credit:
        return close("stop_2x_credit")
    if mins >= ADJUST_FROM_MIN and row["day"] != now.strftime("%Y-%m-%d") and meta.get("adjust_day") != str(today):
        q.exp = exp
        legs, done = _s._adjust(q, m, u, legs, now, note, row["tag"])
        if done:
            meta.update(adjusts=int(meta.get("adjusts") or 0) + 1, adjust_day=str(today))
            acts.append({"action": "adjust", "tag": row["tag"], "underlying": u})
            print(f"[FNO_ML] PAPER adjust {m._fno_ml_name(row['tag'])} {u} booked the cheap leg, sold {legs[-1]['contract']} at {legs[-1]['entry']}")
    m0, now_v = fml.mark(legs, "entry"), fml.mark(legs)
    conn.execute("UPDATE fno_ml_paper_trades SET legs = ?, entry_meta = ?, entry_value = ?, last_value = ?, last_ts = ?, peak_value = ?, "
                 "trough_value = ?, stop_value = ? WHERE id = ?",
                 (json.dumps(legs), json.dumps(meta), m0, now_v, now_ts, max(row["peak_value"], now_v), min(row["trough_value"], now_v),
                  round(m0 - STOP_X_CREDIT * credit, 4), row["id"]))
    return acts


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
        today, mins = now.date(), now.hour * 60 + now.minute
        if _ST["day"] != today:
            _ST.update(day=today, ready={}, tried={})

        def note(tag, why):
            m._fno_ml_skip(tag, why, now_ts)
        q = Quotes(m)
        rows = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ?", (STRUCTURE,)).fetchall()
        q.ask("nse_fo", [lg["token"] for r in rows for lg in _s.live_legs(json.loads(r["legs"]))])     # every held leg in one batch
        for r in rows:
            acts += _manage(m, conn, q, r, now, now_ts, note)
            conn.commit()  # never hold the write lock while the next row waits for a quote
        if PRELOAD_FROM_MIN <= mins <= ENTRY_TO_MIN:
            exp = entry_expiry(m, today)
            if exp and mins >= ENTRY_FROM_MIN:
                acts += _enter(m, conn, q, exp, now, now_ts, note)
            elif exp:
                for u in [u for u in NAMES if u not in _ST["ready"]][:PRELOAD_PER_PASS]:
                    _load(u, exp)
        conn.commit()
        if acts:
            m.sync_generic_tables_external(only=(m._FNO_ML_TABLE,))
    except Exception as e:  # noqa: BLE001
        conn.commit()  # rows already written stay (B-2239)
        m._FNO_ML_HEALTH["last_error"] = f"stock strangles: {str(e)[:180]}"
        print(f"[FNO_ML] stock strangle cells failed (non-fatal): {str(e)[:200]}")
    return acts
