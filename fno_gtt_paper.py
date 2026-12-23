"""B-2101 (user 2026-12-22 "paper-only View 6 variants with a fixed buy trigger, stop and target ... Try that").

PAPER ONLY. Mirrors what a hand-placed Kotak GTT can do: at a :20 mark of the hourly run one buy trigger, one stop and one
target are fixed from the premium quoted then, and nothing is changed afterwards (no trailing, no index exit). Sold by 15:10 IST
the same day (B-2045). Rows go to fno_momo_paper_trades; no Kotak order call and no real-order function is reached from here,
and main._fno_v6_parked refuses the tags. `m` is the main module. No new market fetch: the View 6 chain window is read.
Selection: scripts/b2101_gtt_options.py, docs/backtest_data/b2101_gtt_options_20261222.json. All three made money on modelled
premiums in both samples (5m Sep-Dec 2026, 1h Dec 2025-Sep 2026) but only narrowly, and two of them lost in the newest month.
An order waiting for its trigger lives in memory: a restart loses it for that day (logged as skipped_after_order_mark).
"""
from __future__ import annotations

import json
import math
import time

import fno_iv_paper as IV

MARK_GRACE_MIN = 5   # the order must be written within this many minutes of its mark
FLAT_MIN = 15 * 60 + 10
LIMIT_OVER = 0.05    # a buy-on-strength GTT's limit price sits 5% above its trigger
SYMS = ("NIFTY", "SENSEX")


def _v(tag, mark, b, sl, r, noexp):
    return {"tag": tag, "mark": mark, "b": b, "sl": sl, "r": r, "noexp": noexp, "ot": "PE", "vix_max": 15.0}


VARIANTS = (
    _v("gtt_opt__t1120_atm_noexp_vixlt15_brk20_pe__long_opt__5m__sl40_r2d0__v1", (11, 20), 0.20, 0.40, 2.0, True),
    _v("gtt_opt__t1120_atm_noexp_vixlt15_dip5_pe__long_opt__5m__sl15_r3d0__v1", (11, 20), -0.05, 0.15, 3.0, True),
    _v("gtt_opt__t1020_atm_vixlt15_dip10_pe__long_opt__5m__sl30_r2d0__v1", (10, 20), -0.10, 0.30, 2.0, False),
)
_ST: dict = {"day": None, "orders": {}, "done": {}, "why": {}}


def levels(v, ref: float) -> dict:
    """The fixed prices of one GTT written when the premium is `ref`."""
    trig = round(ref * (1 + v["b"]), 2)
    return {"ref": ref, "trigger": trig, "limit": round(trig * (1 + LIMIT_OVER), 2) if v["b"] > 0 else trig,
            "stop": round(trig * (1 - v["sl"]), 2), "target": round(trig * (1 + v["sl"] * v["r"]), 2)}


def fill(v, o: dict, px: float):
    """Fill price at quote px; None = keeps waiting; "missed" = jumped over the limit."""
    if v["b"] > 0:
        return None if px < o["trigger"] else px if px <= o["limit"] else "missed"
    return o["trigger"] if px <= o["trigger"] else None


def exit_reason(row, meta: dict, px: float, mins: int):
    """(reason, paper price) or None. A gap below the stop sells at the quote seen, never at the better stop price."""
    if mins >= FLAT_MIN:
        return "eod_1510", px
    if px <= row["stop_price"]:
        return "gtt_sl", px
    return ("gtt_target", meta["target"]) if px >= meta["target"] else None


def _quote(rows, contract):
    px = next((r.get("lastPrice") for r in rows if r.get("contract") == contract), None)
    try:
        return float(px) if px and math.isfinite(float(px)) and float(px) > 0 else None
    except (TypeError, ValueError):
        return None


def step(m, conn, variant, snap=None, now=None, now_ts=None) -> list:
    """One pass of one variant: exits, then writing / filling at most one GTT per index and day."""
    now, now_ts, tag, v, acts = IV._naive(m, now), now_ts or time.time(), variant["tag"], variant["gtt"], []
    day, mins, chains = now.strftime("%Y-%m-%d"), now.hour * 60 + now.minute, m._fno_ml_chains(now_ts)
    state = m._FNO_MOMO_STATES[tag]
    if _ST["day"] != day:
        _ST.update(day=day, orders={}, done={}, why={})
    for row in conn.execute("SELECT * FROM fno_momo_paper_trades WHERE status = 'open' AND tag = ?", (tag,)).fetchall():
        held = row["last_price"] or row["entry_price"]
        if row["day"] != day:
            acts.append(m._fno_momo_close(conn, row, held, "stale_prev_day_close", now_ts))
            continue
        seen = _quote((chains.get(row["underlying"]) or ([],))[0], row["contract"])
        px = seen or held
        hit = exit_reason(row, json.loads(row["entry_meta"]), px, mins)
        if hit:
            acts.append(m._fno_momo_close(conn, row, hit[1], hit[0], now_ts, observed=px))
        elif seen:
            trough, path = m._fno_momo_path_add(row, px, now_ts)
            conn.execute("UPDATE fno_momo_paper_trades SET peak_price = ?, last_price = ?, last_ts = ?, trough_price = ?, "
                         "price_path = ? WHERE id = ?", (max(row["peak_price"], px), px, now_ts, trough, path, row["id"]))

    def decide(u, why, cand=None):
        _ST["done"][(tag, u)] = why or "entered"
        _ST["orders"].pop((tag, u), None)
        state["last_scan"] = {"ts": now_ts, "candidate": cand, "entered": cand is not None, "skip": why,
                              "checked": [{"underlying": u, "skip": why}]}
        m._fno_momo_scan_log(conn, tag, day, state["last_scan"])
    mark = v["mark"][0] * 60 + v["mark"][1]
    for u in SYMS if mins >= mark else ():
        key = (tag, u)
        if key in _ST["done"]:
            continue
        if conn.execute("SELECT 1 FROM fno_momo_paper_trades WHERE tag = ? AND underlying = ? AND day = ?", (tag, u, day)).fetchone():
            _ST["done"][key] = "entered"  # restored row after a restart
            continue
        rows, o = (chains.get(u) or ([], None))[0], _ST["orders"].get(key)
        if o is None:
            if mins > mark + MARK_GRACE_MIN:
                decide(u, _ST["why"].get(key) or "skipped_after_order_mark")
                continue
            vix, exp, spot = IV.vix_prev(m, conn, snap, now), IV._expiry(rows), IV.live_px(m, u, now_ts)
            if vix is None or exp is None or spot is None:
                _ST["why"][key] = ("skipped_vix_missing" if vix is None else "skipped_no_chain" if exp is None
                                   else "skipped_no_live_index_price")
                continue  # tried again until the grace ends
            if vix[0] >= v["vix_max"]:
                decide(u, "skipped_vix_high")
                continue
            if v["noexp"] and exp <= now.date():
                decide(u, "skipped_expiry_day")
                continue
            leg = m._fml.find(rows, IV.F.nearest(m._fml.ladder(rows), spot), v["ot"])
            ref = _quote(rows, leg["contract"]) if leg else None
            if ref is None:
                _ST["why"][key] = "skipped_no_chain"
                continue
            _ST["orders"][key] = dict(levels(v, ref), contract=leg["contract"], written=f"{now:%H:%M}", vix=vix[0])
            print(f"[FNO_GTT] PAPER order {tag} {_ST['orders'][key]}")
            continue  # a GTT written on this quote can only fill on a later one
        if mins >= FLAT_MIN:
            decide(u, "skipped_never_triggered")
            continue
        px = _quote(rows, o["contract"])
        got = fill(v, o, px) if px else None
        if got is None:
            continue
        if got == "missed":
            decide(u, "skipped_jumped_over_limit")
            continue
        why = (f"{u} GTT written {o['written']} IST at premium {o['ref']}: buy trigger {o['trigger']}, limit {o['limit']}, stop "
               f"{o['stop']}, target {o['target']}; prior-day VIX {o['vix']}")
        conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
                     "entry_price, peak_price, stop_price, last_price, last_ts, open_reason, entry_meta, trough_price, price_path) "
                     "VALUES (?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (tag, day, o["contract"], u, v["ot"], now_ts, got, max(got, px), o["stop"], px, now_ts, why, json.dumps(o),
                      min(got, px), json.dumps([[round(now_ts, 1), got]])))
        decide(u, None, {"contract": o["contract"], "underlying": u, "option_type": v["ot"], "lastPrice": got})
        acts.append({"action": "entry", "contract": o["contract"], "price": got, "reason": why})
        print(f"[FNO_GTT] PAPER entry {tag} {o['contract']} @ {got} ({why})")
    conn.commit()
    if acts:
        m._fno_paper_push("fno_momo_paper_trades")  # B-2067: one push per View 6 pass
    return acts
