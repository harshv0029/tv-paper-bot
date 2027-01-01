"""B-2352 (user 2027-01-01 "read book 13, 14, 15, 16 - backtest those strategies with all details and dry run"): View 7 option structures of
Fontanills (Trade Options Online), Jordan (FT Guide to Options) and Gallacher (The Options Edge). PAPER ONLY: there is no order call here.

Backtest: docs/research/books_13_16_options_20270101.py (exchange settlement prices 2021-2026, one position at a time per index, 0.8% of every
leg's premium, 0.05% a future). S = the at-the-money straddle's price at entry: every strike distance, stop and trigger is a share of it.
  putladder  buy the put at the index, sell one 0.5 S and one 1 S below        put1x2   buy the put at the index, sell two 1 S below
  revironfly buy the straddle, sell the wings 1 S out (sold the other way round: 0.71)  strangle sell the call and put 0.5 S out
  hedged     Gallacher: sell it, hold to expiry; index past entry -/+ trigger x S at a daily check = take a future that way, drop it when the
             index is back at its entry level                                   straddle / strangle05
  books 17 (Wolfinger, Create Your Own Hedge Fund) and 19 (Garner / Brittain, Commodity Options), B-2360, docs/research/books_17_25: put1 / put05 sell
  one put 1 S / 0.5 S below; jade sells that put and a call spread; covcallitm future bought, call 0.5 S below sold; callspreadput call spread paid
  for with a sold put; callratioput call 1 x 2 with a sold put; futput future bought with a put 0.5 S below; riskrev call bought, put sold
  collar     future bought, put 0.5 S below bought, call 0.5 S above sold      covcall  future bought, call 0.5 S above sold
Entry, profit, stop, trigger and time exits are judged once a day between 15:00 and 15:12 IST (the backtest used the day's settlement), the
rest at 15:10 IST on expiry day. A future is a leg priced on the index level, its `last` = points gained since it was taken.
Rows live in View 7's own table (structure "bookopt") and are held over days, so main.py's same-day View 7 rules skip them."""
from __future__ import annotations

import datetime as dt
import json
import time

import fno_ratio_paper as _r
import fno_strangle_paper as _s

STRUCTURE = "bookopt"
ENTRY_FROM_MIN, ENTRY_TO_MIN = _s.ENTRY_FROM_MIN, _s.ENTRY_TO_MIN
EXIT_MIN, EXIT_LAST_MIN = _s.EXIT_MIN, _s.EXIT_LAST_MIN
EVERY_S, TRIES, FUT_COST = 60, 3, 0.0005
UNDERLYINGS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
DAILY = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "FINNIFTY": "NIFTY_FIN_SERVICE.NS", "MIDCPNIFTY": "NIFTY_MID_SELECT.NS"}
SHAPES = {   # (right, distance from the index in S, lots); FUT = the future
    "putladder": (("PE", 0, 1), ("PE", 0.5, -1), ("PE", 1, -1)), "put1x2": (("PE", 0, 1), ("PE", 1, -2)),
    "revironfly": (("CE", 0, 1), ("PE", 0, 1), ("CE", 1, -1), ("PE", 1, -1)), "strangle05": (("CE", 0.5, -1), ("PE", 0.5, -1)),
    "straddle": (("CE", 0, -1), ("PE", 0, -1)), "collar": (("FUT", 0, 1), ("PE", 0.5, 1), ("CE", 0.5, -1)), "covcall": (("FUT", 0, 1), ("CE", 0.5, -1)),
    # B-2360, books 17 (Wolfinger) and 19 (Garner / Brittain)
    "put05": (("PE", 0.5, -1),), "put1": (("PE", 1, -1),), "jade": (("PE", 0.5, -1), ("CE", 0.5, -1), ("CE", 1, 1)),
    "covcallitm": (("FUT", 0, 1), ("CE", -0.5, -1)), "callspreadput": (("CE", 0, 1), ("CE", 1, -1), ("PE", 1, -1)),
    "callratioput": (("CE", 0, 1), ("CE", 1, -2), ("PE", 1, -1)), "futput": (("FUT", 0, 1), ("PE", 0.5, 1)), "riskrev": (("CE", 0.5, 1), ("PE", 0.5, -1))}
MARGIN = {"putladder": 0.14, "put1x2": 0.15, "revironfly": 0.06, "strangle05": 0.16, "straddle": 0.17, "collar": 0.13, "covcall": 0.16,
          "put05": 0.13, "put1": 0.12, "jade": 0.16, "covcallitm": 0.16, "callspreadput": 0.13, "callratioput": 0.16, "futput": 0.12, "riskrev": 0.14}  # estimate, share of the contract value
#        kind: shape, days to expiry, filter, profit, stop (share of the base), time exit, hedge trigger (x S), bias, tag params
CELLS = {
    "putladder30": ("putladder", 30, "ivmad", None, None, "half", None, "bearish", "ivmad_half"),
    "putladder15": ("putladder", 15, "up", None, None, "tm3", None, "bearish", "up_tm3"),
    "putladder4": ("putladder", 4, None, None, None, None, None, "bearish", "all_expiry"),
    "put1x2_30": ("put1x2", 30, "ivmad", None, 1.0, None, None, "bearish", "ivmad_sl1x_expiry"),
    "put1x2_15": ("put1x2", 15, "ivmad", 0.5, None, None, None, "bearish", "ivmad_tp50_expiry"),
    "revironfly15": ("revironfly", 15, None, 0.5, 0.5, None, None, "neutral_long", "all_tp50_sl50"),
    "strangle30": ("strangle05", 30, "up", 0.5, 0.5, None, None, "neutral_short", "up_tp50_sl50"),
    "hedstrangle4": ("strangle05", 4, None, None, None, None, 0.5, "neutral_short", "all_futhedge0d5_expiry"),
    "hedstrangle30": ("strangle05", 30, "up", None, None, None, 1.0, "neutral_short", "up_futhedge1d0_expiry"),
    "hedstraddle30": ("straddle", 30, None, None, None, None, 1.0, "neutral_short", "all_futhedge1d0_expiry"),
    "collar30": ("collar", 30, None, 0.5, None, None, None, "bullish", "all_tp50"),
    "covcall30": ("covcall", 30, None, None, None, "half", None, "bullish", "all_half"),
    # B-2360: books 17 and 19. Each has a stop, judged once a day; pop5 / dip5 = the index moved over 2% up / down in 5 sessions
    "put15pop": ("put1", 15, "pop5", 0.5, 2.0, "half", None, "bullish", "pop5_tp50_sl2x_half"),
    "put05_15pop": ("put05", 15, "pop5", None, 1.0, "half", None, "bullish", "pop5_sl1x_half"),
    "put15up": ("put1", 15, "up", 0.5, 2.0, None, None, "bullish", "up_tp50_sl2x_expiry"),
    "put30": ("put1", 30, "ivmad", None, 2.0, "half", None, "bullish", "ivmad_sl2x_half"),
    "put4dip": ("put1", 4, "dip5", 0.5, 1.0, None, None, "bullish", "dip5_tp50_sl1x_expiry"),
    "jade15pop": ("jade", 15, "pop5", 0.5, 2.0, "half", None, "bullish", "pop5_tp50_sl2x_half"),
    "jade30": ("jade", 30, "ivmad", 0.5, 2.0, "half", None, "bullish", "ivmad_tp50_sl2x_half"),
    "jade4dip": ("jade", 4, "dip5", None, 2.0, None, None, "bullish", "dip5_sl2x_expiry"),
    "covcallitm15": ("covcallitm", 15, "up", 0.5, 1.0, None, None, "bullish", "up_tp50_sl1x_expiry"),
    "covcallitm4": ("covcallitm", 4, "dip5", 0.5, 2.0, None, None, "bullish", "dip5_tp50_sl2x_expiry"),
    "covcallitm30": ("covcallitm", 30, "ivmad", None, 1.0, None, None, "bullish", "ivmad_sl1x_expiry"),
    "callspreadput30": ("callspreadput", 30, None, None, 2.0, "half", None, "bullish", "all_sl2x_half"),
    "callratioput4": ("callratioput", 4, None, None, 1.0, None, None, "bullish", "all_sl1x_expiry"),
    "futput30": ("futput", 30, None, None, 2.0, "half", None, "bullish", "all_sl2x_half"),
    "riskrev4": ("riskrev", 4, "dip5", None, 2.0, None, None, "bullish", "dip5_sl2x_expiry")}
WHY_NOT = {"ivmad": "skipped_implied_volatility_not_above_market", "up": "skipped_index_not_rising", "pop5": "skipped_index_not_up_2pct_in_5_days",
           "dip5": "skipped_index_not_down_2pct_in_5_days"}
_ST = {"last_ts": 0.0, "day": None, "tries": {}, "turns": {}, "stats": {}}


def variants() -> tuple:
    return tuple({"structure": STRUCTURE, "k": 0, "kind": kind, "shape": c[0], "dte": c[1], "filter": c[2], "tp": c[3], "sl": c[4], "time": c[5], "hedge": c[6],
                  "margin_pct": MARGIN[c[0]], "underlyings": UNDERLYINGS, "trail": None, "target": None, "hold_min": 90 * 24 * 60, "loss_frac": None,
                  "exit": c[8], "tag": f"fno_multileg__book_{kind}__{c[7]}__1m__{c[8]}__v1"} for kind, c in CELLS.items())


# ---------------------------------------------------------------- the market's state
def state_of(closes, spot, s30, f30, dte30) -> dict:
    """closes: daily index closes before today, oldest first; spot stands in for today's. ivmad: the implied volatility of the 30-day straddle is
    above the market's own, from 30 days of average moves (Gallacher). up: above the 50-day mean, the 20-day mean higher than 5 days ago."""
    c = [float(x) for x in closes] + [float(spot)]
    if len(c) < 52:
        return {}
    move = [abs(b / a - 1) for a, b in zip(c[-31:-1], c[-30:])]
    market = sum(move) / 30 * 252 ** 0.5 * 1.2533
    ma = lambda n, back=0: sum(c[len(c) - back - n:len(c) - back]) / n  # noqa: E731
    implied = s30 / f30 / 0.7979 / (dte30 / 365.0) ** 0.5 if s30 and dte30 else None
    return {"ivmad": None if implied is None else implied > market, "up": spot > ma(50) and ma(20) > ma(20, 5),
            "pop5": spot / c[-6] - 1 > 0.02, "dip5": spot / c[-6] - 1 < -0.02, "implied": implied, "market": market}


def _closes(m, u, today: str):
    """Daily closes before today, once a day per index; None = not available (asked again on the next pass)."""
    if u not in _ST["stats"]:
        d = m.fetch_ohlc(DAILY[u], "6mo", "1d")
        d = d.assign(day=d["Date"].astype(str).str[:10]).dropna(subset=["Close"]).drop_duplicates("day", keep="last")
        c = d[d["day"] < today]["Close"].tolist()
        if len(c) < 51:
            return None
        _ST["stats"][u] = c
    return _ST["stats"][u]


# ---------------------------------------------------------------- entry
def expiry_for(exps, today: dt.date, dte: int):
    near = [e for e in exps if e > today and abs((e - today).days - dte) <= max(3, dte * 0.35)]
    return min(near, key=lambda e: abs((e - today).days - dte)) if near else None


def straddle(q, m, u, exp, spot):
    """(forward, S) of this expiry from the put and the call at the index, or None."""
    c, p = (_r._pick(q, m, u, exp, cp, spot, spot) for cp in ("CE", "PE"))
    return (c["strike"] + c["entry"] - p["entry"], c["entry"] + p["entry"]) if c and p and c["strike"] == p["strike"] else None


def fut_leg(u, side, spot):
    return {"contract": f"{u} future at the index", "option_type": "FUT", "strike": 0.0, "expiry": "", "entry": 0.0, "last": 0.0, "ref": round(spot, 2),
            "token": None, "seg": None, "spot": round(spot, 2), "side": side}


def build(q, m, u, var, exp, spot, fwd, s):
    legs = []
    for right, dist, lots in SHAPES[var["shape"]]:
        if right == "FUT":
            legs.append(fut_leg(u, lots, spot))
            continue
        lg = _r._pick(q, m, u, exp, right, fwd + (1 if right == "CE" else -1) * dist * s, spot)
        if lg is None:
            return None, "skipped_no_traded_strike"
        legs.append(dict(lg, side=lots))
    at = [(lg["option_type"], lg["strike"]) for lg in legs]
    return (legs, None) if len(set(at)) == len(at) else (None, "skipped_strikes_too_close")


def base_of(legs, s) -> float:
    """What a profit or stop share is a share of: the net premium, at least 0.35 S (a near-zero-cost spread has hardly any)."""
    return round(max(abs(sum(lg["side"] * lg["entry"] for lg in legs)), 0.35 * s), 4)


def _enter(m, conn, q, now, now_ts, note) -> list:
    day, today, acts = now.strftime("%Y-%m-%d"), now.date(), []
    for u in sorted(UNDERLYINGS, key=lambda x: _ST["turns"].get(x, 0)):  # the index tried least often first, one index a minute: each leg needs quotes
        due = [v for v in variants() if (v["tag"], u) not in _ST["tries"] or 0 < _ST["tries"][(v["tag"], u)] < TRIES]
        due = [v for v in due if not conn.execute("SELECT 1 FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? AND (day = ? OR status = 'open')",
                                                  (v["tag"], u, day)).fetchone()]
        exps = sorted({r[0] for r in q.contracts(u)[0]}) if due else []
        if not exps:
            continue
        _ST["turns"][u] = _ST["turns"].get(u, 0) + 1
        spot, seen, st = q.spot(u), {}, None
        for var in due:
            key = (var["tag"], u)

            def skip(why, final=False):
                _ST["tries"][key] = TRIES if final else _ST["tries"].get(key, 0) + 1
                if _ST["tries"][key] >= TRIES:
                    note(var["tag"], f"{u} {why}")
            exp = expiry_for(exps, today, var["dte"])
            if exp is None:
                skip("skipped_no_expiry_near_the_wanted_days", True)
                continue
            if spot <= 0:
                skip("skipped_no_live_index_price")
                continue
            for e in (exp, expiry_for(exps, today, 30) if var["filter"] == "ivmad" else None):
                if e and e not in seen:
                    seen[e] = straddle(q, m, u, e, spot)
            if not seen[exp]:
                skip("skipped_no_traded_strike")
                continue
            if var["filter"]:
                if st is None:
                    e30 = expiry_for(exps, today, 30)
                    f30, s30 = seen.get(e30) or (None, None)
                    try:
                        closes = _closes(m, u, day)
                    except Exception as e:  # noqa: BLE001
                        closes = None
                        print(f"[FNO_ML] book options, daily candles of {u} missing: {str(e)[:120]}")
                    st = state_of(closes, spot, s30, f30, (e30 - today).days if e30 else None) if closes else {}
                on = st.get(var["filter"])
                if on is None:
                    st = None
                    skip("skipped_market_state_unknown")
                    continue
                if not on:
                    skip(WHY_NOT[var["filter"]], True)
                    continue
            fwd, s = seen[exp]
            legs, why_not = build(q, m, u, var, exp, spot, fwd, s)
            if legs is None:
                skip(why_not)
                continue
            opt = ", ".join(f"{'bought' if lg['side'] > 0 else 'sold'} {abs(lg['side'])} {lg['contract']}" + (f" at {lg['entry']}" if lg["token"] else "") for lg in legs)
            meta = {"spot": spot, "straddle": round(s, 4), "base": base_of(legs, s), "sessions": _s.sessions_between(m, today, exp), "expiry": exp.isoformat()}
            acts.append(m._fno_ml_open(conn, var, u, legs, f"{u} at {spot:.2f}, straddle {s:.2f}: {opt}", now_ts, day, meta))
            conn.commit()  # never hold the write lock while the next structure waits for a quote
        break
    return acts


# ---------------------------------------------------------------- exits
def daily_exit(var, meta, pnl: float, held: int):
    """The exit that applies at today's check, else None. pnl in points a unit, before costs, as in the backtest."""
    if held < 1:
        return None
    if var.get("tp") and pnl >= var["tp"] * meta["base"]:
        return f"profit_{round(var['tp'] * 100)}pct"
    if var.get("sl") and pnl <= -var["sl"] * meta["base"]:
        return f"stop_{round(var['sl'] * 100)}pct"
    last = {"half": max(1, (meta["sessions"] + 1) // 2), "tm3": max(1, meta["sessions"] - 3)}.get(var.get("time"))
    return f"time_{last}_sessions" if last and held >= last else None


def hedge(var, meta, legs, u, spot) -> str | None:
    """Gallacher's defence, once a day: changes `legs` in place, returns what was done."""
    k, away, did = meta["spot"], var["hedge"] * meta["straddle"], None
    live = next((lg for lg in legs if lg["option_type"] == "FUT" and not lg.get("out")), None)
    if live and (spot - k) * live["side"] < 0:
        live["out"] = True
        live, did = None, "future closed, index back at its entry level"
    if live is None and abs(spot - k) > away:
        legs.append(fut_leg(u, 1 if spot > k else -1, spot))
        did = f"future {'bought' if spot > k else 'sold'} at {spot:.2f}"
    return did


def _manage(m, conn, q, row, now, now_ts, note) -> list:
    fml, legs, meta = m._fml, json.loads(row["legs"]), json.loads(row["entry_meta"] or "{}")
    var = fml.BY_TAG.get(row["tag"]) or {"structure": STRUCTURE, "k": 0, "margin_pct": 0.15}
    mins, today, exp = now.hour * 60 + now.minute, now.date(), dt.date.fromisoformat(meta["expiry"])
    if exp < today:  # the bot was down on expiry day: no price for that day, so the row is left out of the statistics
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "stale_after_expiry", now_ts)]
    spot, fresh = q.spot(row["underlying"]), 0
    for lg in legs:
        if lg["option_type"] == "FUT":
            if lg.get("out") or spot > 0:
                fresh += 1
            if not lg.get("out") and spot > 0:
                lg["last"] = round(spot - lg["ref"], 4)
            continue
        px = _s._num(q.ask(lg["seg"], [lg["token"]])[lg["token"]].get("ltp"))
        if px > 0:
            lg["last"], fresh = px, fresh + 1
    complete = fresh == len(legs)
    if exp == today and mins >= EXIT_MIN and (complete or mins >= EXIT_LAST_MIN):
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "expiry_day_1510", now_ts)]
    if not complete:
        note(row["tag"], f"{row['underlying']} skipped_leg_quote_missing")
        return []
    if ENTRY_FROM_MIN <= mins <= ENTRY_TO_MIN and meta.get("checked") != today.isoformat():
        why = daily_exit(var, meta, fml.mark(legs) - fml.mark(legs, "entry"), _s.sessions_between(m, dt.date.fromisoformat(row["day"]), today))
        if why:
            return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), why, now_ts)]
        if var.get("hedge") and spot > 0 and exp != today and row["day"] != today.isoformat():
            did = hedge(var, meta, legs, row["underlying"], spot)
            if did:
                meta.setdefault("hedges", []).append(f"{today}: {did}")
        meta["checked"] = today.isoformat()
    now_v = fml.mark(legs)
    conn.execute("UPDATE fno_ml_paper_trades SET legs = ?, entry_meta = ?, last_value = ?, last_ts = ?, peak_value = ?, trough_value = ? WHERE id = ?",
                 (json.dumps(legs), json.dumps(meta), now_v, now_ts, max(row["peak_value"], now_v), min(row["trough_value"], now_v), row["id"]))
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
        if _ST["day"] != now.date():
            _ST.update(day=now.date(), tries={}, turns={}, stats={})

        def note(tag, why):
            m._fno_ml_skip(tag, why, now_ts)
        q = _s.Quotes(m)
        rows = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ?", (STRUCTURE,)).fetchall()
        by_seg = {}
        for r in rows:  # every held leg in one quote batch per exchange
            for lg in json.loads(r["legs"]):
                if lg.get("token"):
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
        m._FNO_ML_HEALTH["last_error"] = f"book options: {str(e)[:180]}"
        print(f"[FNO_ML] book option cells failed (non-fatal): {str(e)[:200]}")
    return acts
