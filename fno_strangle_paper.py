"""B-2252 (user 2026-12-29, "Build on paper"): View 7 sold strangles with the 3x adjustment, PAPER ONLY.

Rule (user's commentary): sell a call and a put at equal premium. When one leg is worth 3x the OTHER leg (500 against 150, not
3x its own entry price), book the cheap leg and sell a new option on that side at the expensive leg's premium.
Four separate strategies, the ones whose backtest made money (docs/STRATEGY_LEARNINGS.md, 2026-12-29):
  weekly        both legs on the next expiry, sold on the previous expiry day
  monthly10     both legs on the monthly expiry, sold 10 sessions before it
  wcall_mput    weekly call + monthly put, both closed on the weekly expiry
  weekly_monthly  a weekly and a monthly strangle, each opened and closed on its own dates
Settings of the backtest: each leg about 0.2% of the index, stop at a loss of 2x the premium collected, held to expiry.
Differences from the backtest: the 3x rule and the stop are checked every 3 minutes, not once a day at the close; entry is
15:00-15:12 IST and the expiry-day exit 15:10 IST, not the close.

Rows live in View 7's own table (structure "sstrang") and are held over several days, so main.py's same-day View 7 rules skip
them. A booked leg stays in `legs` with "out": true and its exit price frozen, so View 7's mark, P&L and cost cover the rolls.
Prices are Kotak's read-only quotes. There is no order call in this file; the real side is fo_strangle_real.py."""
from __future__ import annotations

import datetime as dt
import json
import math
import time

STRUCTURE = "sstrang"
RATIO = 3.0             # expensive leg / cheap leg
PREM_PCT = 0.002        # each leg's premium as a share of the index
STOP_X_CREDIT = 2.0
CAPITAL_PCT = 0.13      # 1-lot margin as a share of the contract value: an estimate for the % column, not Kotak's figure
MIN_LOTS = 20           # contracts traded today before a strike may be sold (same as the backtest)
ENTRY_FROM_MIN, ENTRY_TO_MIN = 15 * 60, 15 * 60 + 12
EXIT_MIN, EXIT_LAST_MIN = 15 * 60 + 10, 15 * 60 + 16
EVERY_S = 180
SPAN_PCT, MAX_STRIKES = 0.08, 45
UNDERLYINGS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX")
CYCLES = {"weekly": ("W",), "monthly10": ("M",), "wcall_mput": ("X",), "weekly_monthly": ("W", "M")}
_ST = {"last_ts": 0.0}


def variants() -> tuple:
    """The View 7 cells in fno_multileg.VARIANTS form; `sstrang` keeps every same-day View 7 rule off them."""
    return tuple({"structure": STRUCTURE, "k": 0, "kind": kind, "cycles": cyc, "trail": None, "target": None,
                  "hold_min": 60 * 24 * 60, "loss_frac": STOP_X_CREDIT, "exit": "adj3x_sl2x_expiry",
                  "tag": f"fno_multileg__sstrang_{kind}__neutral_short__3m__p0d2_adj3x_sl2x_expiry__v1"}
                 for kind, cyc in CYCLES.items())


# ---------------------------------------------------------------- dates
def sessions_between(m, a: dt.date, b: dt.date) -> int:
    """Trading days after a, up to and including b."""
    return sum(1 for i in range(1, (b - a).days + 1) if m._nse_regular_trading_day(a + dt.timedelta(days=i)))


def monthly_expiries(exps) -> list:
    last = {}
    for e in sorted(exps):
        last[(e.year, e.month)] = e
    return sorted(last.values())


def due_expiries(m, cycle: str, exps, today: dt.date):
    """(call expiry, put expiry) when `today` is this cycle's entry day, else None."""
    ahead = sorted(e for e in set(exps) if e > today)
    if not ahead:
        return None
    months = monthly_expiries(exps)
    if cycle == "M":
        e = next((x for x in months if x > today and sessions_between(m, today, x) == 10), None)
        return (e, e) if e else None
    w = ahead[0]
    if today not in exps or not 3 <= sessions_between(m, today, w) <= 6:
        return None
    if cycle == "W":
        return w, w
    e = next((x for x in months if x > w), None)
    return (w, e) if e else None


# ---------------------------------------------------------------- prices (Kotak, read only)
class Quotes:
    """One pass's quotes. Each strike ladder is asked once: every other strike or so, then the gaps next to the best one."""

    span = SPAN_PCT

    def __init__(self, m):
        self.m, self.seen = m, {}

    def spot(self, u) -> float:
        return _num((self.m._fno_kotak_spot(u) or (None,))[0])

    def contracts(self, u):
        rows, _ = self.m._fno_kotak_contracts(u)
        return rows or [], (self.m._FNO_KOTAK_CONTRACTS.get(u) or {}).get("segment") or "nse_fo"

    def ask(self, seg, tokens) -> dict:
        need = [t for t in dict.fromkeys(tokens) if (seg, t) not in self.seen]
        if need:
            got = self.m._fno_kotak_quote_rows(need, seg)
            for t in need:
                self.seen[(seg, t)] = got.get(t) or {}
        return {t: self.seen[(seg, t)] for t in tokens}

    def pick(self, u, exp, cp, target, spot, otm):
        """The traded strike whose premium is nearest `target`, as a sold leg, or None."""
        rows, seg = self.contracts(u)
        lad = sorted((r for r in rows if r[0] == exp and r[2] == cp and abs(r[1] / spot - 1.0) <= self.span
                      and (not otm or (r[1] >= spot if cp == "CE" else r[1] <= spot))), key=lambda r: r[1])
        if not lad:
            return None
        step = max(1, math.ceil(len(lad) / MAX_STRIKES))

        def best(idx):
            q = self.ask(seg, [lad[i][3] for i in idx])
            ok = []
            for i in idx:
                d = q[lad[i][3]]
                px = _num(d.get("ltp"))
                if px > 0 and _num(d.get("last_volume")) / max(lad[i][4], 1) >= MIN_LOTS:
                    ok.append((abs(math.log(px / target)), i, px))
            return min(ok) if ok else None
        idx = list(range(0, len(lad), step))
        b = best(idx)
        if b and step > 1:
            b = best(sorted({b[1]} | {i for i in range(b[1] - step + 1, b[1] + step) if 0 <= i < len(lad)}))
        if not b:
            return None
        r, label = lad[b[1]], exp.strftime("%d-%b-%Y")
        row = {"underlying": u, "strikePrice": r[1], "optionType": cp, "expiryDate": label}
        return {"contract": self.m._fno_label(row), "side": -1, "option_type": cp, "strike": r[1], "expiry": label,
                "entry": b[2], "last": b[2], "token": r[3], "seg": seg, "spot": round(spot, 2)}


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _exp(leg) -> dt.date:
    return dt.datetime.strptime(leg["expiry"], "%d-%b-%Y").date()


def live_legs(legs) -> list:
    return [lg for lg in legs if not lg.get("out")]


# ---------------------------------------------------------------- one pass
def _entry_legs(q, m, u, ce, pe, spot):
    target = PREM_PCT * spot
    c, p = q.pick(u, ce, "CE", target, spot, True), q.pick(u, pe, "PE", target, spot, True)
    if not c or not p:
        return None, "skipped_no_traded_strike"
    lo, hi = sorted((c["entry"], p["entry"]))
    if hi / lo > 1.4 or abs(math.log(lo / target)) > 0.5:
        return None, "skipped_premiums_not_equal"
    return [c, p], None


def _enter(m, conn, q, now, now_ts, note) -> list:
    fml, day, today, acts = m._fml, now.strftime("%Y-%m-%d"), now.date(), []
    for var in variants():
        for u in UNDERLYINGS:
            exps = {r[0] for r in q.contracts(u)[0]}
            for cyc in var["cycles"]:
                pair = due_expiries(m, cyc, exps, today)
                if pair is None:
                    continue
                rows = conn.execute("SELECT entry_meta, day, status FROM fno_ml_paper_trades WHERE tag = ? AND underlying = ? "
                                    "AND (day = ? OR status = 'open')", (var["tag"], u, day)).fetchall()
                same = [r for r in rows if (json.loads(r[0] or "{}")).get("cycle") == cyc]
                if any(r[1] == day for r in same):
                    continue
                if same:  # the old one leaves at 15:10 the same afternoon; the next pass enters
                    note(var["tag"], f"{u} skipped_previous_cycle_open")
                    continue
                spot = _num((m._fno_kotak_spot(u) or (None,))[0])
                legs, skip = _entry_legs(q, m, u, pair[0], pair[1], spot) if spot > 0 else (None, "skipped_no_live_index_price")
                if legs is None:
                    note(var["tag"], f"{u} {skip}")
                    continue
                why = (f"{u} at {spot:.2f}: sold {legs[0]['contract']} at {legs[0]['entry']} and {legs[1]['contract']} at "
                       f"{legs[1]['entry']}")
                meta = {"cycle": cyc, "spot": spot, "credit": round(-fml.mark(legs, "entry"), 4), "adjusts": 0}
                # the archive key is (tag, open time, index): a weekly and a monthly strangle of one pass must differ
                acts.append(m._fno_ml_open(conn, var, u, legs, why, now_ts + (0.5 if cyc == "M" else 0.0), day, meta))
                conn.commit()  # never hold the write lock while the next index waits for a quote
    return acts


def _adjust(q, m, u, legs, now, note, tag):
    """(legs, True) after booking the cheap leg and selling its replacement, else (legs, False)."""
    ls = live_legs(legs)
    if len(ls) != 2:
        return legs, False
    hi, lo = sorted(ls, key=lambda lg: -lg["last"])
    if lo["last"] <= 0 or hi["last"] / lo["last"] < RATIO:
        return legs, False
    spot = q.spot(u)
    new = q.pick(u, _exp(lo), lo["option_type"], hi["last"], spot, False) if spot > 0 else None
    if new is None or new["contract"] == lo["contract"] or not 1 / RATIO < new["entry"] / hi["last"] < RATIO:
        note(tag, f"{u} skipped_no_strike_for_the_adjustment")
        return legs, False
    lo.update(out=True, out_ist=now.strftime("%Y-%m-%d %H:%M IST"))
    return legs + [new], True


def _manage(m, conn, q, row, now, now_ts, note) -> list:
    fml, var = m._fml, m._fml.BY_TAG.get(row["tag"])
    legs, meta = json.loads(row["legs"]), json.loads(row["entry_meta"] or "{}")
    mins, today, live = now.hour * 60 + now.minute, now.date(), live_legs(legs)
    if var is None:
        var = {"structure": STRUCTURE, "k": 0}
    first = min(_exp(lg) for lg in live)
    if first < today:  # the bot was down on expiry day: no price for that day, so the row is left out of the statistics
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "stale_after_expiry", now_ts)]
    fresh = 0
    for lg in live:
        px = _num(q.ask(lg["seg"], [lg["token"]])[lg["token"]].get("ltp"))
        if px > 0:
            lg["last"], fresh = px, fresh + 1
    complete = fresh == len(live)
    if first == today and mins >= EXIT_MIN and (complete or mins >= EXIT_LAST_MIN):
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "expiry_day_1510", now_ts)]
    if not complete:
        note(row["tag"], f"{row['underlying']} skipped_leg_quote_missing")
        return []
    pnl = fml.mark(legs) - fml.mark(legs, "entry")
    credit = _num(meta.get("credit"))
    if credit > 0 and pnl <= -STOP_X_CREDIT * credit:
        return [m._fno_ml_close(conn, row, var, legs, fml.mark(legs), "stop_2x_credit", now_ts)]
    acts = []
    if first != today or mins < EXIT_MIN:
        legs, done = _adjust(q, m, row["underlying"], legs, now, note, row["tag"])
        if done:
            meta["adjusts"] = int(meta.get("adjusts") or 0) + 1
            acts.append({"action": "adjust", "tag": row["tag"], "underlying": row["underlying"]})
            print(f"[FNO_ML] PAPER adjust {m._fno_ml_name(row['tag'])} {row['underlying']} booked the cheap leg, sold "
                  f"{legs[-1]['contract']} at {legs[-1]['entry']}")
    m0, now_v = fml.mark(legs, "entry"), fml.mark(legs)
    conn.execute("UPDATE fno_ml_paper_trades SET legs = ?, entry_meta = ?, entry_value = ?, last_value = ?, last_ts = ?, "
                 "peak_value = ?, trough_value = ?, stop_value = ? WHERE id = ?",
                 (json.dumps(legs), json.dumps(meta), m0, now_v, now_ts, max(row["peak_value"], now_v),
                  min(row["trough_value"], now_v), round(m0 - STOP_X_CREDIT * credit, 4), row["id"]))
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

        def note(tag, why):
            m._fno_ml_skip(tag, why, now_ts)
        q = Quotes(m)
        rows = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open' AND structure = ?", (STRUCTURE,)).fetchall()
        by_seg = {}
        for r in rows:  # every held leg in one quote batch per exchange
            for lg in live_legs(json.loads(r["legs"])):
                by_seg.setdefault(lg["seg"], []).append(lg["token"])
        for seg, toks in by_seg.items():
            q.ask(seg, toks)
        for r in rows:
            acts += _manage(m, conn, q, r, now, now_ts, note)
            conn.commit()  # never hold the write lock while the next row waits for a quote
        if ENTRY_FROM_MIN <= now.hour * 60 + now.minute <= ENTRY_TO_MIN:
            acts += _enter(m, conn, q, now, now_ts, note)
        conn.commit()
        if acts:
            m.sync_generic_tables_external(only=(m._FNO_ML_TABLE,))
    except Exception as e:  # noqa: BLE001
        conn.commit()  # rows already written stay (B-2239)
        m._FNO_ML_HEALTH["last_error"] = f"strangles: {str(e)[:180]}"
        print(f"[FNO_ML] strangle cells failed (non-fatal): {str(e)[:200]}")
    return acts
