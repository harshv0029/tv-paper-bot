"""B-1801 View 7: multi-leg index option structures, PAPER ONLY (user 2026-12-01). Design: docs/VIEW7_MULTILEG_DESIGN.md.

Pure logic (no DB, no network, no orders): variant grid, leg building from View 6's cached ATM +-10 chain window, the
position mark, net P&L after the 0.8% cost model and the exit rules. main.py owns the table, the tick hook and the
endpoints. There is no real-order path for View 7 anywhere.

Sign convention: a leg's side is +1 (bought) or -1 (sold). Mark M = sum(side x price). A debit structure opens with
M0 > 0, an iron butterfly with M0 < 0 (credit). P&L in premium points is M - M0 either way.
"""
from __future__ import annotations

import datetime as dt

import fno_book_paper
import fno_iv_families
import fno_optsale_paper
import fno_ratio_paper
import fno_stkstrangle_paper
import fno_strangle_paper

ROUND_TRIP_COST_PCT = 0.8          # same 0.8% cost model as View 6, charged on every leg's own entry premium
# B-1840 cost gate (2026-12-02): the 0.8% is charged on every leg's premium, so a narrow debit spread paid ~22% of its
# debit (dspread2) or ~9.6% (dspread4) in cost before it could earn. A structure may open only when its round-trip
# cost is at most this share of its capital (net debit; iron fly: wing - credit). An entry filter on every View 7
# variant, tags unchanged; a gated entry is logged as skipped_cost_share via _fno_ml_skip (never silent).
MAX_COST_SHARE = 0.05
LAST_ENTRY_MIN = 14 * 60 + 45      # same last entry as View 6's real legs (B-1799)
FORCE_EXIT_MIN = 15 * 60 + 10      # out before the exchange's 15:15 cancel, as View 6's real sweep
STRADDLE_FIRST_MIN = 9 * 60 + 45   # brk15 needs a 15-min premium history first
IFLY_FROM_MIN, IFLY_TO_MIN = 10 * 60, 13 * 60
IFLY_MAX_INDEX_MOVE_PCT = 0.5      # "quiet day": index day move within +-0.5%
BRK_WINDOW_S, BRK_MIN_SPAN_S = 15 * 60, 10 * 60
WEEKLY_UNDERLYINGS = ("NIFTY", "SENSEX")

V6_PARENTS = {  # signal code -> View 6 parent tag per exit (the View 6 paper entry is the spread's trigger)
    "mom5m15m_idxdir_delta_ivatm": "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm__long_opt__5m__{ex}__v1",
    # B-1866 (user 2026-12-04, combinations for more profit): the best View 6 family's lev40 parent (paper n=79,
    # +6.7%/trade) as a debit-spread trigger too. PAPER ONLY like all of View 7.
    "mom5m15m_idxdir_delta_ivatm_lev40":
        "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40__long_opt__5m__{ex}__v1",
    "trendday_nobreadth_pullback5m_delta_ivrel":
        "fno_atm10top5_momo__trendday_nobreadth_pullback5m_delta_ivrel__long_opt__5m__{ex}__v1",
}
EXITS = {"trail2_hold15": {"trail": 0.02, "target": None, "hold_min": 15},
         "trail5_hold30": {"trail": 0.05, "target": None, "hold_min": 30},
         "tgt12_hold30": {"trail": None, "target": 0.12, "hold_min": 30},
         "trail5_hold60": {"trail": 0.05, "target": None, "hold_min": 60},  # B-1891
         "trail8_hold90": {"trail": 0.08, "target": None, "hold_min": 90},  # B-1891
         "tgt20_hold30": {"trail": None, "target": 0.20, "hold_min": 30}}  # B-1926
# B-1891 (user 2026-12-07 stage 3, PAPER ONLY like all of View 7): debit spreads triggered by the View 6 stage-3
#   short-dated parents (legs <= 1 day to expiry averaged +4.6..+6.7%/trade in View 6 paper vs ~0% for longer legs) with
#   roomier exits (View 6: trail5/8 with 45-60 min holds led every day). The parent tag's exit is trail8_hold90.
V6_PARENTS_C3 = {
    "mom5m15m_idxdir_delta_ivatm_lev40_c3_dte1":
        "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40_c3_dte1__long_opt__5m__trail8_hold90__v1",
    "mom5m15m_idxdir_delta_ivatm_c3_niftyonly_dte1":
        "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_c3_niftyonly_dte1__long_opt__5m__trail8_hold90__v1",
}

# B-1926 (user 2026-12-08 stage 4, PAPER ONLY like all of View 7): every View 7 cell was negative 02..07-Dec (debit
#   spreads with a 2% trail worst: -2.9..-4.5%/trade, 13-15% wins; the trail on the spread's value is whipsawed by its
#   own bid/ask noise). So stage 4 drops the tight trail: debit spreads triggered by the two stage-4 View 6 parents that
#   survived the best-day-removed replay, exiting on a 20% target or an 8% trail with a 90-min hold.
V6_PARENTS_C4 = {
    "mom5m15m_idxdir_delta_ivatm_lev40_c4_idxstrong":
        "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40_c4_idxstrong__long_opt__5m__trail2_tgt20_hold30__v1",
    "mom5m15m_idxdir_delta_ivatm_c4_niftypost":
        "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_c4_niftypost__long_opt__5m__trail3_hold15__v1",
}


def _grid() -> tuple:
    out = []
    for k in (2, 4):
        for sig, parent in V6_PARENTS.items():
            for ex in ("trail2_hold15", "trail5_hold30"):
                out.append(dict(EXITS[ex], structure="dspread", k=k, signal=sig, parent=parent.format(ex=ex),
                                tag=f"fno_multileg__dspread{k}_{sig}__debit_long__5m__{ex}__v1", exit=ex))
    for k in (2, 4):  # B-1891 stage 3
        for sig, parent in V6_PARENTS_C3.items():
            for ex in ("trail5_hold60", "trail8_hold90"):
                out.append(dict(EXITS[ex], structure="dspread", k=k, signal=sig, parent=parent,
                                tag=f"fno_multileg__dspread{k}_{sig}__debit_long__5m__{ex}__v1", exit=ex))
    for k in (2, 4):  # B-1926 stage 4
        for sig, parent in V6_PARENTS_C4.items():
            for ex in ("tgt20_hold30", "trail8_hold90"):
                out.append(dict(EXITS[ex], structure="dspread", k=k, signal=sig, parent=parent,
                                tag=f"fno_multileg__dspread{k}_{sig}__debit_long__5m__{ex}__v1", exit=ex))
    for st, k in (("lstrad", 0), ("lstrang", 2), ("lstrang", 4)):  # B-1866: + a wider (k=4) strangle
        for ex in ("trail5_hold30", "tgt12_hold30"):
            code = "lstrad" if st == "lstrad" else f"lstrang{k}"
            out.append(dict(EXITS[ex], structure=st, k=k, trigger="brk15", exit=ex,
                            tag=f"fno_multileg__{code}_brk15__neutral_long__5m__{ex}__v1"))
    for flt in ("all", "expday", "weekly"):
        knob = "" if flt == "all" else "_" + flt
        out.append({"structure": "ifly", "k": 3, "filter": flt, "trail": None, "target": None, "hold_min": 60,
                    "profit_frac": 0.30, "loss_frac": 1.0, "exit": "p30_l100_hold60",
                    "tag": f"fno_multileg__ifly3_1000to1300{knob}__neutral_short__5m__p30_l100_hold60__v1"})
    return tuple(out)


VARIANTS = _grid() + fno_iv_families.v7_variants() + fno_strangle_paper.variants() + fno_ratio_paper.variants() + fno_optsale_paper.variants() + fno_stkstrangle_paper.variants() + fno_book_paper.variants()  # B-2352 books; B-2252, B-2257, B-2258, B-2259 last; B-2078 / B-2079: expiry_condor (condor), trend_debit (tdebit)
CREDIT = ("ifly", "condor", "sstrang", "stkstr")  # structures opened for a net credit
BY_TAG = {v["tag"]: v for v in VARIANTS}


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def opt_type(r: dict) -> str:
    t = str(r.get("optionType") or "").upper()
    if t in ("CE", "CALL", "C"):
        return "CE"
    if t in ("PE", "PUT", "P"):
        return "PE"
    return next((x for x in str(r.get("contract") or "").split() if x in ("CE", "PE")), "")


def ladder(rows) -> list:
    return sorted({_num(r.get("strikePrice")) for r in rows or [] if _num(r.get("strikePrice")) > 0})


def find(rows, strike: float, ot: str):
    return next((r for r in rows or [] if _num(r.get("strikePrice")) == strike and opt_type(r) == ot
                 and _num(r.get("lastPrice")) > 0 and r.get("contract")), None)


def leg(r: dict, side: int) -> dict:
    px = _num(r.get("lastPrice"))
    return {"contract": r["contract"], "side": side, "option_type": opt_type(r), "strike": _num(r.get("strikePrice")),
            "expiry": r.get("expiryDate"), "entry": px, "last": px}


def _offset(strikes: list, strike: float, n: int):
    if strike not in strikes:
        return None
    i = strikes.index(strike) + n
    return strikes[i] if 0 <= i < len(strikes) else None


def build(var: dict, rows, atm, cand_row=None):
    """(legs, None) or (None, skip reason). cand_row: the bought leg (debit spreads only). atm: spot for a condor."""
    strikes = ladder(rows)
    st, k = var["structure"], var["k"]
    if st in ("dspread", "tdebit"):
        if not cand_row:
            return None, "no_v6_leg"
        ot, ks = opt_type(cand_row), _num(cand_row.get("strikePrice"))
        far = _offset(strikes, ks, k if ot == "CE" else -k)  # further OTM: higher call strike / lower put strike
        near_r = find(rows, ks, ot) or (cand_row if _num(cand_row.get("lastPrice")) > 0 else None)
        far_r = find(rows, far, ot) if far is not None else None
        if near_r is None or far_r is None:
            return None, "far_leg_outside_window"
        legs = [leg(near_r, 1), leg(far_r, -1)]
    else:
        a = _num(atm) if st != "condor" else fno_iv_families.nearest(strikes, _num(atm))
        if a not in strikes:
            return None, "no_atm"
        if st == "lstrad":
            pairs = [(a, "CE", 1), (a, "PE", 1)]
        elif st == "lstrang":
            pairs = [(_offset(strikes, a, k), "CE", 1), (_offset(strikes, a, -k), "PE", 1)]
        elif st == "ifly":
            pairs = [(a, "CE", -1), (a, "PE", -1), (_offset(strikes, a, k), "CE", 1), (_offset(strikes, a, -k), "PE", 1)]
        elif st == "condor":
            pairs = fno_iv_families.condor_pairs(strikes, _num(atm), var["iv"]["off"], k)
        else:
            return None, "unknown_structure"
        legs = []
        for s, ot, side in pairs:
            r = find(rows, s, ot) if s is not None else None
            if r is None:
                return None, "leg_outside_window"
            legs.append(leg(r, side))
    m0 = mark(legs, "entry")
    if (st in CREDIT and m0 >= 0) or (st not in CREDIT and m0 <= 0):
        return None, "no_net_debit" if st not in CREDIT else "no_net_credit"
    if cost_share(var, legs) > MAX_COST_SHARE:  # B-1840: build() is the one open path for both entry hooks
        return None, "skipped_cost_share"
    return legs, None


def mark(legs, key: str = "last") -> float:
    return round(sum(lg["side"] * _num(lg[key]) for lg in legs), 4)


def capital_pts(var: dict, legs) -> float:
    """Most the position can lose per unit, in premium points: the net debit, or for the iron fly wing - credit."""
    if var["structure"] in ("sstrang", "osale"):  # B-2252 / B-2258: no loss cap, so the base is an estimated 1-lot margin per unit
        return round(fno_strangle_paper.CAPITAL_PCT * _num(legs[0].get("spot")), 4) if legs else 0.0
    if var["structure"] == "stkstr":  # B-2259: the same for a stock, whose margin is higher
        return round(fno_stkstrangle_paper.CAPITAL_PCT * _num(legs[0].get("spot")), 4) if legs else 0.0
    if var["structure"] == "ratio3":  # B-2257: the same, for one set
        return round(fno_ratio_paper.CAPITAL_PCT * _num(legs[0].get("spot")), 4) if legs else 0.0
    if var["structure"] == fno_book_paper.STRUCTURE:  # B-2352: an estimated margin too, per shape
        return round(var.get("margin_pct", 0.15) * _num(legs[0].get("spot")), 4) if legs else 0.0
    m0 = mark(legs, "entry")
    if var["structure"] not in CREDIT:
        return round(m0, 4)
    short = {lg["option_type"]: lg["strike"] for lg in legs if lg["side"] < 0}
    wing = max(abs(lg["strike"] - short[lg["option_type"]]) for lg in legs if lg["side"] > 0)
    return round(wing + m0, 4)  # m0 = -credit


def cost_pts(legs) -> float:
    fut = sum(_num(lg.get("ref")) for lg in legs if lg.get("option_type") == "FUT") * fno_book_paper.FUT_COST  # B-2352: a future has no premium
    return round(sum(_num(lg["entry"]) * abs(lg["side"]) for lg in legs) * ROUND_TRIP_COST_PCT / 100.0 + fut, 4)


def cost_share(var: dict, legs) -> float:
    """B-1840: round-trip cost as a share of capital (1.0 when capital is not positive, so it never opens)."""
    cap = capital_pts(var, legs)
    return round(cost_pts(legs) / cap, 6) if cap > 0 else 1.0


def net(var: dict, legs, m_now: float) -> tuple:
    """(gross points, net points, net % of capital) after the 0.8% cost on every leg's entry premium."""
    g = round(m_now - mark(legs, "entry"), 4)
    n = round(g - cost_pts(legs), 4)
    cap = capital_pts(var, legs)
    return g, n, (round(n / cap * 100.0, 4) if cap > 0 else 0.0)


def exit_reason(var: dict, m0: float, m_now: float, peak: float, opened_ts: float, now_ts: float, mins: int):
    """First exit that applies, else None. peak = best mark seen (debit structures)."""
    if mins >= FORCE_EXIT_MIN:
        return "eod_1510"
    if var["structure"] in CREDIT:
        credit = -m0
        pnl = m_now - m0
        pf_, lf_ = var.get("profit_frac"), var.get("loss_frac")  # None (condor cells only) = no such exit
        # condor: the research took profit only on an hourly bar close, so it is checked in the 4 min after one
        due = var["structure"] == "ifly" or ((mins - 555) % 60 < 4 and now_ts - opened_ts > 900)
        if pf_ and due and pnl >= pf_ * credit:
            return f"profit_{round(pf_ * 100)}pct_credit"
        if lf_ and -pnl >= lf_ * credit:
            return "loss_1x_credit"
    else:
        if var.get("target") and m_now >= m0 * (1.0 + var["target"]) - 1e-9:
            return "target"
        if var.get("trail") and m_now <= max(peak, m0) * (1.0 - var["trail"]):
            return "trailing_sl"
    if now_ts - opened_ts >= var["hold_min"] * 60:
        return "max_hold"
    return None


def stop_value(var: dict, m0: float, peak: float):
    if var["structure"] in CREDIT:
        return round(m0 - var["loss_frac"] * (-m0), 4) if var.get("loss_frac") else None
    return round(max(peak, m0) * (1.0 - var["trail"]), 4) if var.get("trail") else None


def hist_add(hist: list, ts: float, v: float) -> list:
    hist.append((ts, v))
    while hist and ts - hist[0][0] > BRK_WINDOW_S + 60:
        hist.pop(0)
    return hist


def brk_state(hist: list, ts: float, v: float):
    """(window high before now, span seconds) over the previous 15 min of straddle samples."""
    prev = [x for t, x in hist if ts - BRK_WINDOW_S <= t < ts]
    span = (ts - min(t for t, _ in hist if ts - BRK_WINDOW_S <= t < ts)) if prev else 0.0
    return (max(prev) if prev else None), span


def is_expiry_day(rows, day: str) -> bool:
    for r in rows or []:
        try:
            return dt.datetime.strptime(str(r.get("expiryDate")), "%d-%b-%Y").strftime("%Y-%m-%d") == day
        except ValueError:
            continue
    return False


def display_name(tag: str, rolls: dict) -> str:
    r = rolls.get(tag)
    return f"{r}_MULTI_{tag}" if r else tag
