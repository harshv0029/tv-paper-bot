"""B-2076..B-2081 glue: runs the fno_iv_families cells inside the PAPER engines of Views 6 (parked), 7, 8 and 9.

PAPER ONLY: rows go to fno_momo_paper_trades / fno_ml_paper_trades / fno_fut_paper_trades; no order call is made here, and only the holiday put (B-2317) is offered to View 6's real mirror; no other real-order function is reached
from here (tests/test_b2079_iv_paper.py asserts it). `m` is the main module.

No new market fetch: index bars come from the idx-ip engine's own frame cache (5m / 15m; 1h is built from 15m), option prices
from the View 6 chain window, futures and hedge legs from the F&O feed, VIX from the View 6 snapshot's quote.
New state: the last VIX closes (table fno_vix_closes, one row) with one Upstash key, written once per trading day and read
once per boot: ~22 SET + ~100 GET a month, < 100 KB; no Render egress.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import time

import fno_iv_families as F
import oi_washout
import option_premium_proxy as P

ENGINE = F.ENGINE
VIX_KEY = "fno:vix_closes"
VIX_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "intraday", "proxy", "1d", "india_vix.csv")
CONDOR_MIN = 10 * 60 + 15
VIX_FROM_MIN = 9 * 60 + 30  # before this a quote may still carry yesterday's day change
LIVE_MAX_AGE_S = 180
_ST: dict = {"day": None, "done": {}, "why": {}, "rows": {}}
_VIX: dict = {"closes": None, "retry_at": 0.0}


# ---------------------------------------------------------------- index bars, live index price
def bars(m, u: str, tf: str, now) -> list:
    """Completed bars of the index from the idx-ip frame cache, [] when today's frame is not there. The newest bar of the
    frame may still be forming at fetch time, so it is never used."""
    src = "15m" if tf == "1h" else tf
    hit = m._IDX_IP_FRAME_CACHE.get((F.SYMS[u], src))
    if not hit or hit[1] is None or not str(hit[0]).startswith(f"{now:%Y-%m-%d}:"):
        return []
    c = _ST["rows"].get((u, tf))
    if c and c[0] is hit[1]:
        return c[1]
    df, step = hit[1], F.TF_MIN[src]
    out = [(ts.to_pydatetime(), float(o), float(h), float(l), float(cl)) for ts, o, h, l, cl in
           zip(df.index, df["Open"], df["High"], df["Low"], df["Close"])]
    out = [r for r in out[:-1] if (r[0].hour * 60 + r[0].minute - F.OPEN_MIN) % step == 0 and r[0].second == 0]
    out = F.to_1h(out) if tf == "1h" else out
    _ST["rows"][(u, tf)] = (hit[1], out)
    return out


def live_px(m, u: str, now_ts: float):
    h = m._FNO_IDX_HIST.get(u) or []
    return float(h[-1][1]) if h and now_ts - h[-1][0] <= LIVE_MAX_AGE_S else None


# ---------------------------------------------------------------- prior-day India VIX
def prev_trading_day(m, day: dt.date):
    for i in range(1, 12):
        d = day - dt.timedelta(days=i)
        if m._nse_regular_trading_day(d):
            return d
    return None


def after_holiday(m, day: dt.date) -> bool:
    """B-2316 / B-2317: a weekday without a session lies between the last regular session and `day`."""
    prev, d = prev_trading_day(m, day), day - dt.timedelta(days=1)
    return any((d - dt.timedelta(days=i)).weekday() < 5 for i in range((d - prev).days))


def _csv_closes() -> dict:
    try:
        with open(VIX_CSV) as f:
            return {d: float(c) for d, c in (ln.strip().split(",") for ln in list(f)[1:][-15:])}
    except Exception:  # noqa: BLE001
        return {}


def _vix_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS fno_vix_closes (id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT NOT NULL)")


def vix_closes(m, conn) -> dict:
    """{date: close}: the committed csv, then the DB row, or after a wipe the Upstash copy (written back to the DB)."""
    if _VIX["closes"] is not None:
        return _VIX["closes"]
    if time.time() < _VIX["retry_at"]:
        return _csv_closes()
    got = {}
    try:
        _vix_table(conn)
        r = conn.execute("SELECT payload FROM fno_vix_closes WHERE id = 1").fetchone()
        raw = r[0] if r else (m._upstash_get(VIX_KEY) if m.UPSTASH_REDIS_REST_URL and m.UPSTASH_REDIS_REST_TOKEN else None)
        got = {str(k): float(v) for k, v in (json.loads(raw) if raw else {}).items()}
        if got and not r:
            conn.execute("INSERT OR REPLACE INTO fno_vix_closes (id, payload) VALUES (1, ?)", (json.dumps(got),))
            conn.commit()
    except Exception as e:  # noqa: BLE001
        _VIX["retry_at"] = time.time() + 300
        print(f"[FNO_IV] VIX closes load failed (non-fatal, retried in 5 min): {str(e)[:120]}")
        return _csv_closes()
    _VIX["closes"] = {**_csv_closes(), **got}
    return _VIX["closes"]


def _live_prev_close(m, snap):
    """Yesterday's VIX close from today's quote: last / (1 + day change)."""
    pct = ((snap or {}).get("index_pct") or {}).get("INDIAVIX")
    k = m._FNO_KOTAK_SPOT_CACHE.get("INDIAVIX") or {}
    last = k.get("last") if k.get("pct") is not None and k.get("pct") == pct else \
        (((snap or {}).get("index_detail") or {}).get("INDIAVIX") or {}).get("last")
    if pct is None or not last:
        return None
    v = round(float(last) / (1.0 + float(pct) / 100.0), 2)
    return v if 5.0 < v < 100.0 else None


def vix_prev(m, conn, snap, now):
    """(prior trading day's close, its change vs the day before or None), or None. Nothing of today's VIX is used.
    The caller's connection is used: a second one would wait on the caller's own open write."""
    d1 = prev_trading_day(m, now.date())
    d2 = prev_trading_day(m, d1) if d1 else None
    if d2 is None:
        return None
    k1, k2, closes = d1.isoformat(), d2.isoformat(), vix_closes(m, conn)
    if k1 not in closes and _VIX["closes"] is not None and now.hour * 60 + now.minute >= VIX_FROM_MIN:
        v = _live_prev_close(m, snap)
        if v is not None:
            closes[k1] = v
            for k in sorted(closes)[:-15]:
                closes.pop(k)
            payload = json.dumps(closes)
            try:
                _vix_table(conn)
                conn.execute("INSERT OR REPLACE INTO fno_vix_closes (id, payload) VALUES (1, ?)", (payload,))
                conn.commit()
                if m.UPSTASH_REDIS_REST_URL and m.UPSTASH_REDIS_REST_TOKEN:
                    m._upstash_set(VIX_KEY, payload)
            except Exception as e:  # noqa: BLE001
                print(f"[FNO_IV] VIX close save failed (non-fatal): {str(e)[:120]}")
    if k1 not in closes:
        return None
    return closes[k1], (closes[k1] / closes[k2] - 1.0 if closes.get(k2) else None)


# ---------------------------------------------------------------- signals (one per cell, index and day)
def _roll_day(now):
    day = now.strftime("%Y-%m-%d")
    if _ST["day"] != day:
        _ST.update(day=day, done={}, why={}, rows={})
    return day


def _decide(key, why: str, note) -> None:
    _ST["done"][key] = why
    print(f"[FNO_IV] {key[0]} {key[1]}: {why}")
    note(key[0], key[1], why)


def due_signals(m, conn, variants, table: str, sym_col: str, snap, now, now_ts, note):
    """Yields (variant, underlying, signal) for each fresh, gate-passed signal not yet taken today. The caller marks it with
    done(...) or retry(...). Every refused signal is recorded once through note(tag, underlying, reason)."""
    day = _roll_day(now)
    vix = None
    for v in variants:
        if v["trig"] == "postholiday" and not after_holiday(m, now.date()):
            continue
        if v["trig"] == "secshock" and not oi_washout.shock_today(m, now, now_ts):  # B-2345 / B-2346
            continue
        for u in v.get("syms") or F.SYMS:
            key = (v["tag"], u)
            if key in _ST["done"]:
                continue
            rows = bars(m, u, v["tf"], now)
            sig = None if not rows or rows[-1][0].date() != now.date() else (
                F.first_bar_signal(rows, F.EVENT_SIDE[v["trig"]]) if v["trig"] in F.EVENT_SIDE else F.day_signal(rows, v["tf"], v["trig"], v["cut"]))
            if sig is None:
                continue
            side, i = sig
            end = rows[i][0] + dt.timedelta(minutes=F.TF_MIN[v["tf"]])
            if conn.execute(f"SELECT 1 FROM {table} WHERE tag = ? AND {sym_col} = ? AND day = ?", (v["tag"], u, day)).fetchone():
                _ST["done"][key] = "entered"  # restored row after a restart
                continue
            if (now - end).total_seconds() > F.FRESH_MIN * 60:
                _decide(key, _ST["why"].get(key) or "skipped_signal_stale", note)
                continue
            vix = vix_prev(m, conn, snap, now) if vix is None and v["gate"] != "none" else vix
            skip = F.gate_skip(v["gate"], side, vix)
            if skip == "skipped_vix_missing":
                retry(key, skip)
                continue
            if skip:
                _decide(key, skip, note)
                continue
            live = live_px(m, u, now_ts)
            if live is None:
                retry(key, "skipped_no_live_index_price")
                continue
            if F.index_exit(rows, rows[i][0], side, v["k"], v["ex"], live):
                _decide(key, "skipped_index_exit_already_hit", note)
                continue
            yield v, u, {"side": side, "bar": rows[i][0].isoformat(), "end": end, "c0": rows[i][4],
                         "risk": round(v["k"] * F.atr14(rows, i), 4), "live": live, "vix": vix}


def done(key) -> None:
    _ST["done"][key] = "entered"


def retry(key, why: str) -> None:
    """Not entered on this pass; tried again until the signal is FRESH_MIN old, then logged with this reason."""
    _ST["why"][key] = why


def _why(v, u, s) -> str:
    gate = "" if v["gate"] == "none" else f"; gate {v['gate']}, prior-day VIX {s['vix'][0]}" + (
        f" ({s['vix'][1] * 100:+.1f}%)" if s["vix"][1] is not None else "")
    return (f"{u} {v['tf']} {v['trig']} {'up' if s['side'] > 0 else 'down'} on the bar ending {s['end']:%H:%M} IST at "
            f"{s['c0']:.2f}; index stop {s['c0'] - s['side'] * s['risk']:.2f}, exit {v['ex']}{gate}")


def cell_exit(m, v, u: str, bar, side: int, now, now_ts, c0=None, risk=None):
    """Exit reason of an open position from the index rule, else None."""
    if now.hour * 60 + now.minute >= F.FLAT_MIN:
        return "eod_1510"
    hit = F.index_exit(bars(m, u, v["tf"], now), bar, side, v["k"], v["ex"], live_px(m, u, now_ts), c0, risk)
    return hit[0] if hit else None


# ---------------------------------------------------------------- View 6 (parked to paper: main._fno_v6_parked)
def view6_step(m, conn, variant, snap=None, now=None, now_ts=None) -> list:
    """One pass of one ivrv_gamma cell: at most one paper leg per index and day. Only the holiday put
    (B-2317) is offered to the real mirror; the parked cells never are. Exits: index stop / target, the premium trailing SL, 15:10 IST."""
    now, now_ts, tag, v, acts = _naive(m, now), now_ts or time.time(), variant["tag"], variant["iv"], []
    day, chains, state = _roll_day(now), m._fno_ml_chains(now_ts), m._FNO_MOMO_STATES[variant["tag"]]
    for row in conn.execute("SELECT * FROM fno_momo_paper_trades WHERE status = 'open' AND tag = ?", (tag,)).fetchall():
        held = row["last_price"] or row["entry_price"]
        if row["day"] != day:
            acts.append(m._fno_momo_close(conn, row, held, "stale_prev_day_close", now_ts))
            continue
        quote = next((r for r in (chains.get(row["underlying"]) or ([],))[0] if r.get("contract") == row["contract"]), {})
        px = float(quote.get("lastPrice") or 0) or held
        s, stop = json.loads(row["entry_meta"]), row["stop_price"]
        why = "trailing_sl" if px <= stop else _safe_exit(m, m._FNO_MOMO_HEALTH, lambda: cell_exit(
            m, v, row["underlying"], dt.datetime.fromisoformat(s["bar"]), s["side"], now, now_ts, s["c0"], s["risk"]))
        if why:
            acts.append(m._fno_momo_close(conn, row, stop if why == "trailing_sl" else px, why, now_ts, observed=px))
            continue
        peak = max(row["peak_price"], px)
        trough, path = m._fno_momo_path_add(row, px, now_ts)
        conn.execute("UPDATE fno_momo_paper_trades SET peak_price = ?, stop_price = ?, last_price = ?, last_ts = ?, "
                     "trough_price = ?, price_path = ? WHERE id = ?",
                     (peak, m._fno_momo_trail_stop(variant, row, peak), px, now_ts, trough, path, row["id"]))

    def note(_tag, u, why, cand=None):
        state["last_scan"] = {"ts": now_ts, "candidate": cand, "entered": cand is not None, "skip": why,
                              "checked": [{"underlying": u, "skip": why}]}
        m._fno_momo_scan_log(conn, tag, day, state["last_scan"])
    real = False
    if now.hour * 60 + now.minute < F.FLAT_MIN:
        for _, u, s in due_signals(m, conn, (v,), "fno_momo_paper_trades", "underlying", snap, now, now_ts, note):
            rows, ot = (chains.get(u) or ([], None))[0], "CE" if s["side"] > 0 else "PE"
            leg = m._fml.find(rows, F.nearest(m._fml.ladder(rows), s["c0"]), ot)
            if leg is None:
                retry((tag, u), "skipped_no_chain")
                continue
            px, why = float(leg["lastPrice"]), _why(v, u, s) + f"; premium SL trails {variant['trail'] * 100:.0f}%"
            stop = round(px * (1.0 - variant["trail"]), 4)
            meta = {k: s[k] for k in ("side", "bar", "c0", "risk", "vix")}
            conn.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, opened_ts, "
                         "entry_price, peak_price, stop_price, last_price, last_ts, entry_pchange, open_reason, entry_meta, "
                         "trough_price, price_path) VALUES (?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (tag, day, leg["contract"], u, ot, now_ts, px, px, stop, px, now_ts, m._fno_num(leg.get("pChange")),
                          why, json.dumps(meta), px, json.dumps([[round(now_ts, 1), px]])))
            note(tag, u, None, {"contract": leg["contract"], "underlying": u, "option_type": ot, "lastPrice": px})
            done((tag, u))
            acts.append({"action": "entry", "contract": leg["contract"], "price": px, "reason": why})
            print(f"[FNO_IV] PAPER entry {tag} {leg['contract']} @ {px} ({why})")
            if not m._fno_v6_parked(tag):
                conn.commit()  # B-2091: broker calls follow; never hold the write lock through them
                cand = {"contract": leg["contract"], "underlying": u, "option_type": ot, "row": leg}
                real = m._fno_v6_real_entry(conn, tag, variant, cand, why, now=now) == "placed" or real
    conn.commit()
    if acts:
        m._fno_paper_push("fno_momo_paper_trades")  # B-2067: one push per View 6 pass
        if real:
            m._fno_paper_push_flush()  # a real leg depends on this paper row
    return acts


# ---------------------------------------------------------------- View 7
def _naive(m, now):
    return (now or m.ist_now()).replace(tzinfo=None)


def _expiry(rows):
    try:
        return dt.datetime.strptime(str(rows[0].get("expiryDate")), "%d-%b-%Y").date()
    except Exception:  # noqa: BLE001
        return None


def view7_enter(m, conn, snap=None, now=None, now_ts=None) -> list:
    """trend_debit and expiry_condor entries. Never raises: View 7's own cells must not stop."""
    acts = []
    try:
        now, now_ts = _naive(m, now), now_ts or time.time()
        if not m._nse_regular_trading_day(now) or now.hour * 60 + now.minute >= F.FLAT_MIN:
            return acts
        chains, day = m._fno_ml_chains(now_ts), _roll_day(now)
        vix_prev(m, conn, snap, now)  # yesterday's close is recorded every trading day, signal or not

        def note(tag, u, why):
            m._fno_ml_skip(tag, f"{u} {why}", now_ts)
        for v, u, s in due_signals(m, conn, F.V7_DEBIT + F.V7_EVENT + F.V7_SHOCK, m._FNO_ML_TABLE, "underlying", snap, now, now_ts, note):
            rows, atm = chains.get(u) or ([], None)
            var, k = m._fml.BY_TAG[v["tag"]], F.nearest(m._fml.ladder(rows), s["c0"])
            cand = m._fml.find(rows, k, "CE" if s["side"] > 0 else "PE")
            legs, skip = m._fml.build(var, rows, atm, cand_row=cand) if cand else (None, "skipped_no_chain")
            if legs is None:
                retry((v["tag"], u), skip)
                continue
            meta = {k_: s[k_] for k_ in ("side", "bar", "c0", "risk")}
            acts.append(m._fno_ml_open(conn, var, u, legs, _why(v, u, s), now_ts, day, dict(meta, vix=s["vix"])))
            done((v["tag"], u))
        mins = now.hour * 60 + now.minute
        for v in F.V7_CONDOR if CONDOR_MIN <= mins else ():
            for u in F.SYMS:
                key = (v["tag"], u)
                if key in _ST["done"]:
                    continue
                if conn.execute(f"SELECT 1 FROM {m._FNO_ML_TABLE} WHERE tag = ? AND underlying = ? AND day = ?",
                                (v["tag"], u, day)).fetchone():
                    done(key)
                    continue
                if mins > CONDOR_MIN + F.FRESH_MIN:
                    _decide(key, _ST["why"].get(key) or "skipped_after_entry_window", note)
                    continue
                rows, _ = chains.get(u) or ([], None)
                exp, live = _expiry(rows), live_px(m, u, now_ts)
                if exp is None or live is None:
                    retry(key, "skipped_no_chain" if exp is None else "skipped_no_live_index_price")
                    continue
                if (exp if v["dte"] == 0 else prev_trading_day(m, exp)) != now.date():
                    _decide(key, f"skipped_not_dte{v['dte']}", note)
                    continue
                var = m._fml.BY_TAG[v["tag"]]
                legs, skip = m._fml.build(var, rows, live)
                if legs is None:
                    retry(key, skip)
                    continue
                why = f"{u} at {live:.2f}, {v['dte']} session(s) to expiry {exp}: sold {legs[0]['strike']:.0f} CE / {legs[1]['strike']:.0f} PE"
                acts.append(m._fno_ml_open(conn, var, u, legs, why, now_ts, day, {"spot": live}))
                done(key)
        if acts:
            conn.commit()
            m.sync_generic_tables_external(only=(m._FNO_ML_TABLE,))
    except Exception as e:  # noqa: BLE001
        m._FNO_ML_HEALTH["last_error"] = f"iv cells: {str(e)[:180]}"
        print(f"[FNO_IV] View 7 cells failed (non-fatal): {str(e)[:200]}")
    return acts


def _safe_exit(m, health, fn):
    """The index rule must never stop the other rows of the pass: an error is recorded and the row stays open (15:10 exit)."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        health["last_error"] = f"iv exit: {str(e)[:180]}"
        print(f"[FNO_IV] index exit check failed (non-fatal): {str(e)[:200]}")
        return None


def view7_exit(m, var, row, now, now_ts):
    """Index-rule exit of an open trend_debit row (condors use fno_multileg.exit_reason alone)."""
    if var.get("structure") != "tdebit":
        return None

    def check():
        s = json.loads(row["entry_meta"])
        return cell_exit(m, var["iv"], row["underlying"], dt.datetime.fromisoformat(s["bar"]), s["side"], _naive(m, now), now_ts,
                         s["c0"], s["risk"])
    return _safe_exit(m, m._FNO_ML_HEALTH, check)


# ---------------------------------------------------------------- Views 8 / 9
def _epoch(t) -> int:
    return calendar.timegm(t.timetuple()) - 19800


def hedge_leg(m, u: str, side: int, spot: float, vix_level: float, now):
    """The bought hedge nearest 25 delta (put under a long future, call over a short one) on the nearest expiry in the feed."""
    import kotak_fo_candle_feed as kfc
    right, best = ("put" if side > 0 else "call"), None
    opts = [(tok, d) for (_s, tok), d in kfc.get_cached_fo_universe().items() if d.get("underlying") == u and
            d.get("kind") == "option" and d.get("right") == right and d.get("strike") and str(d.get("expiry"))[:10] >= f"{now:%Y-%m-%d}"]
    if not opts:
        return None
    exp = min(str(d["expiry"])[:10] for _, d in opts)
    t = max(P.session_days_to_expiry(now, dt.date.fromisoformat(exp)), 5.0 / 1440.0)
    for tok, d in opts:
        if str(d["expiry"])[:10] == exp:
            gap = abs(abs(P.bs_delta(spot, float(d["strike"]), t, vix_level / 100.0, right)) - 0.25)
            if gap <= 0.10 and (best is None or gap < best[0]):
                best = (gap, dict(d, token=str(tok)))
    return best[1] if best else None


def view8_enter(m, conn, snap=None, now=None, now_ts=None) -> int:
    try:
        return _view8_enter(m, conn, snap, now, now_ts)
    except Exception as e:  # noqa: BLE001
        m._FNO_FUT_HEALTH["last_error"] = f"iv cells: {str(e)[:180]}"
        print(f"[FNO_IV] View 8 / 9 cells failed (non-fatal): {str(e)[:200]}")
        return 0


def _view8_enter(m, conn, snap, now, now_ts) -> int:
    now, now_ts, n = _naive(m, now), now_ts or time.time(), 0

    def note(tag, u, why):
        m._FNO_FUT_SKIPS.append({"ts": now_ts, "engine": ENGINE, "symbol": u, "src_entry_ts": None, "reason": why, "detail": tag})
        del m._FNO_FUT_SKIPS[:-300]
    legs = None
    for v, u, s in due_signals(m, conn, F.V8 + F.V9, m._FNO_FUT_TABLE, "symbol", snap, now, now_ts, note):
        key = (v["tag"], u)
        legs = m._fno_fut_legs() if legs is None else legs
        fut = (legs.get(u) or {}).get("future")
        px = m._fno_fut_price(fut["token"], now_ts) if fut else None
        lot = float((fut or {}).get("lot_size") or 0)
        opt = hedge_leg(m, u, s["side"], s["live"], s["vix"][0], now) if v["hedge"] else None
        opx = m._fno_fut_price(opt["token"], now_ts) if opt else None
        if not px or lot <= 0 or (v["hedge"] and not opx):
            retry(key, "skipped_index_future_not_in_feed" if not px or lot <= 0 else
                  "skipped_no_25delta_strike" if not opt else "skipped_hedge_no_price")
            continue
        row = {"view": v["view"], "tag": v["tag"], "day": f"{now:%Y-%m-%d}", "status": "open", "src_engine": ENGINE,
               "src_strategy": f"{v['trig']}_{v['tf']}_{v['gate']}", "symbol": u, "direction": "long" if s["side"] > 0 else "short",
               "src_entry_ts": _epoch(s["end"]), "src_entry_price": s["c0"], "opened_ts": now_ts, "lot_size": lot,
               "fut_symbol": fut.get("kotak_trading_symbol"), "fut_token": str(fut["token"]), "fut_expiry": str(fut.get("expiry"))[:10],
               "fut_entry": px, "fut_last": px, "last_ts": now_ts, "open_reason": _why(v, u, s)}
        if opt:
            row.update(opt_symbol=opt.get("kotak_trading_symbol"), opt_token=opt["token"], opt_right=opt["right"],
                       opt_strike=opt["strike"], opt_entry=opx, opt_last=opx)
        conn.execute(f"INSERT OR IGNORE INTO {m._FNO_FUT_TABLE} ({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                     tuple(row.values()))
        done(key)
        n += 1
    return n


def view8_exit(m, row, now, now_ts):
    now = _naive(m, now)
    v = next((x for x in F.V8 + F.V9 if x["tag"] == row["tag"]), None)
    if row["day"] != f"{now:%Y-%m-%d}" or v is None:
        return "stale_prev_day_close" if v else "retired_variant_close"
    end = dt.datetime.utcfromtimestamp(int(row["src_entry_ts"]) + 19800)
    return _safe_exit(m, m._FNO_FUT_HEALTH, lambda: cell_exit(
        m, v, row["symbol"], end - dt.timedelta(minutes=F.TF_MIN[v["tf"]]), 1 if row["direction"] == "long" else -1, now, now_ts))
