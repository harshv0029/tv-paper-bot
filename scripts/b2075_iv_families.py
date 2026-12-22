"""B-2075..B-2081 (user 2026-12-21 "For view 5,6,7,8,9 create new strategies using ur brain, live data, Greeks, IV and
internet research"; "Full pass yes, build all seven"). PAPER research only: nothing here is wired or touches real orders.

Seven families, each with the B-1907 stop/exit sweep where the exit is on the underlying (ATR k x 10 exits):
  F1 news_ivgate   (View 5)  stock open gap >= 2/3% (news proxy: no stored news history, local news tables are empty),
                              cont / fade at 09:45, gated by India VIX (none / <15 / falling / rising); 0.8% cost.
  F2 ivrv_gamma    (View 6)  index ORB / EMA9x21 trigger -> bought ATM option, gated by IV vs realised vol
                              (IV = prior-day India VIX; RV = 20-day close-to-close); last entry 13:30 or 14:45.
  F3 idxgap_v6x    (View 6)  B-2073: the index gap trades re-run with View 6's own exits (3% premium stop, 3% trail
                              armed at +1R, time exit 15 / 30 min), IV = prior-day VIX.
  F4 expiry_condor (View 7)  short iron fly / condor on expiry day (dte0) or the day before (dte1), entry after the
                              first 30 min, gated by VIX; exits hold / 50% take-profit / 1x, 2x credit stop.
  F5 trend_debit   (View 7)  the F2 triggers as a debit spread (buy ATM, sell 2 or 4 strikes OTM) instead of a naked buy.
  F6 fut_vixdiv    (View 8)  index future (spot proxy, no basis) on the F2 triggers, long only when VIX fell the prior
                              day and short only when it rose; real Kotak F&O cost model, return on 20% margin.
  F7 fut_hedge_iv  (View 9)  F6 future + bought ATM / 25-delta hedge, or a 25-delta collar (sell the other side).

Prices: Black-Scholes premium PROXY (option_premium_proxy, session clock B-2074), constant IV within a day = prior-day
India VIX close (docs/intraday/proxy/1d/india_vix.csv, fetched from the NSE Bhavcopy MCP 2026-12-21). No smile, no
intraday IV moves, no real chain: the short-premium family (F4) is the most exposed to that bias. Not real-money
evidence (PROXY_NOT_REAL_MONEY_EVIDENCE). Windows: 5m/15m 2026-09-21..2026-12-18; 1h 2025-12-23..2026-12-18 (VIX span).
"""
import datetime as dt
import gzip
import json
import math
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import option_premium_proxy as P  # noqa: E402
import fno_futhedge as FH  # noqa: E402
import b2022_idxgap_options as G  # noqa: E402

TFS = ("5m", "15m", "1h")
TF_MIN = {"5m": 5, "15m": 15, "1h": 60}
KS = G.KS
EXITS = G.EXITS
LOT = {"NIFTY": 65, "SENSEX": 20}  # only scales the fixed Rs20/order brokerage in the F6/F7 cost (not verified live)
OUT = os.path.join(ROOT, "docs", "backtest_data", "b2075_iv_families_20261221.json")


def kt(k):
    return str(k).replace(".", "d")


def load_vix():
    out = {}
    with open(os.path.join(ROOT, "docs", "intraday", "proxy", "1d", "india_vix.csv")) as f:
        next(f)
        for ln in f:
            d, c = ln.strip().split(",")
            out[dt.date.fromisoformat(d)] = float(c)
    return out


VIX = load_vix()
VDAYS = sorted(VIX)


def vix_prev(day):
    """Prior trading day's VIX close and its change (no look-ahead); None before the fetched span."""
    prev = [d for d in VDAYS if d < day]
    if len(prev) < 2:
        return None
    return VIX[prev[-1]], VIX[prev[-1]] / VIX[prev[-2]] - 1.0


def daily_closes(name):
    rows = G.load("1h", G.FILES[name])
    out = {}
    for r in rows:
        out[r[0].date()] = r[4]
    return out


def rv20(dc, day):
    ds = [d for d in sorted(dc) if d < day][-21:]
    if len(ds) < 21:
        return None
    lr = np.diff(np.log([dc[d] for d in ds]))
    return float(np.std(lr, ddof=1) * math.sqrt(252))


def pf(x):
    return G.pf(x)


def under_exit(rows, e, path, side, risk, ex):
    """Underlying exit (price, index) for the B-1907 exit set; same logic as b2022_idxgap_options.sim."""
    c0 = rows[e][4]
    stop = c0 - side * risk
    best = c0
    be_done = False
    for i in path[1:]:
        ts, o, h, l, c = rows[i]
        adverse = l if side > 0 else h
        if (adverse - stop) * side <= 0:
            return stop, i
        fav = h if side > 0 else l
        if ex.startswith("r"):
            m = {"r1": 1, "r1d5": 1.5, "r2": 2, "r3": 3}[ex]
            tgt = c0 + side * m * risk
            if (fav - tgt) * side >= 0:
                return tgt, i
        best = max(best, c) if side > 0 else min(best, c)
        if ex.startswith("be") and not be_done:
            m = 0.5 if ex == "be0d5" else 1.0
            if (fav - (c0 + side * m * risk)) * side >= 0:
                stop, be_done = c0, True
        if ex == "atrtrail" and (best - (c0 + side * risk)) * side >= 0:
            ns = best - side * risk
            stop = max(stop, ns) if side > 0 else min(stop, ns)
        if ex.startswith("trail_pct"):
            pc = 0.02 if ex == "trail_pct2" else 0.05
            ns = best * (1 - side * pc)
            stop = max(stop, ns) if side > 0 else min(stop, ns)
    return rows[path[-1]][4], path[-1]


def held_days(rows, e, i):
    return (rows[i][0] - rows[e][0]).total_seconds() / 60.0 / G.SESSION_MIN * G.TD


def opt_px(name, spot, strike, t, iv, right):
    return P.bs_price(spot, strike, max(t, 5.0 / 1440.0), iv, right)


def strike_delta(name, spot, t, iv, right, target):
    """Listed strike whose |BS delta| is closest to target (25-delta hedges)."""
    step = G.STEP[name]
    best, bk = 9.0, None
    for n in range(0, 40):
        k = P.strike_for(spot, step, right, n)
        d = abs(P.bs_delta(spot, k, max(t, 5.0 / 1440.0), iv, right))
        if abs(d - target) < best:
            best, bk = abs(d - target), k
    return bk


def by_day(rows):
    days = {}
    for i, r in enumerate(rows):
        days.setdefault(r[0].date(), []).append(i)
    return days


def ema(vals, n):
    a, out, v = 2.0 / (n + 1), [], None
    for x in vals:
        v = x if v is None else v + a * (x - v)
        out.append(v)
    return out


def triggers(rows, tf, cutoff):
    """(day, side, entry_idx, path) per day: first ORB break and first EMA9x21 cross, one each per day."""
    bar = TF_MIN[tf]
    days = by_day(rows)
    closes = [r[4] for r in rows]
    e9, e21 = ema(closes, 9), ema(closes, 21)
    out = {"orb": [], "ema": []}
    or_end = dt.time(9, 45) if bar < 60 else dt.time(10, 15)
    for d, idx in days.items():
        if rows[idx[0]][0].time() != dt.time(9, 15):
            continue
        pre = [i for i in idx if (rows[i][0] + dt.timedelta(minutes=bar)).time() <= or_end]
        if not pre:
            continue
        hi, lo = max(rows[i][2] for i in pre), min(rows[i][3] for i in pre)
        live = [i for i in idx if i > pre[-1] and (rows[i][0] + dt.timedelta(minutes=bar)).time() <= cutoff]
        path_end = [i for i in idx if (rows[i][0] + dt.timedelta(minutes=bar)).time() <= G.SQ]
        for i in live:
            if rows[i][4] > hi or rows[i][4] < lo:
                side = 1 if rows[i][4] > hi else -1
                p = [j for j in path_end if j >= i]
                if len(p) > 1:
                    out["orb"].append((d, side, i, p))
                break
        for i in live:
            if i == 0:
                continue
            up = e9[i - 1] <= e21[i - 1] and e9[i] > e21[i]
            dn = e9[i - 1] >= e21[i - 1] and e9[i] < e21[i]
            if up or dn:
                p = [j for j in path_end if j >= i]
                if len(p) > 1:
                    out["ema"].append((d, 1 if up else -1, i, p))
                break
    return out


def summarise(tag, dirn, tf, rets, holds, days_set, sess, oos_cut, dates, extra):
    rets = np.asarray(rets)
    oos = rets[np.asarray([d >= oos_cut for d in dates])] if len(rets) else rets
    row = {"tag": tag, "dir": dirn, "tf": tf, "n": int(len(rets)), "pfnet": round(pf(rets), 3),
           "pfnet_oos": round(pf(oos), 3) if len(oos) else None, "n_oos": int(len(oos)),
           "avg_net_pct": round(float(rets.mean()) * 100, 3), "win_pct": round(float((rets > 0).mean()) * 100, 1),
           "avg_hold_h": round(float(np.mean(holds)), 2) if holds else None,
           "ret_per_day_pct": round(float(rets.sum()) * 100 / max(sess, 1), 3)}
    row.update(extra)
    return row


def oos_cut_of(dates):
    ds = sorted(set(dates))
    return ds[int(len(ds) * 0.7)] if ds else None


def in_window(tf, d):
    return vix_prev(d) is not None and (tf != "1h" or d >= dt.date(2025, 12, 23))


# ---------------------------------------------------------------------------------------------------------- F2 / F5
def gate_iv(gate, day, dc):
    v = vix_prev(day)
    if v is None:
        return False
    iv, chg = v[0] / 100.0, v[1]
    if gate == "none":
        return True
    if gate == "vixlt15":
        return v[0] < 15.0
    if gate == "vixfall":
        return chg < 0
    rv = rv20(dc, day)
    if rv is None:
        return False
    return iv < rv if gate == "ivltrv" else iv < 0.9 * rv


def fam_option_dir(res):
    """F2 ivrv_gamma (naked ATM buy) and F5 trend_debit (debit spread)."""
    for tf in TFS:
        data = {}
        for name, fn in G.FILES.items():
            rows = G.load(tf, fn)
            data[name] = (rows, G.atr14(rows), daily_closes(name),
                          {c: triggers(rows, tf, dt.time(*c)) for c in ((13, 30), (14, 45))})
        sess = len({r[0].date() for nm in data for r in data[nm][0] if in_window(tf, r[0].date())})
        for trig in ("orb", "ema"):
            for cut in ((13, 30), (14, 45)):
                for gate in ("none", "ivltrv", "ivltrv90", "vixlt15", "vixfall"):
                    evs = [(nm, ev) for nm in data for ev in data[nm][3][cut][trig]
                           if in_window(tf, ev[0]) and gate_iv(gate, ev[0], data[nm][2])]
                    if not evs:
                        continue
                    oc = oos_cut_of([ev[0] for _, ev in evs])
                    for k in KS:
                        for ex in EXITS:
                            for fam, width in (("gamma", 0), ("debit2", 2), ("debit4", 4)):
                                if fam != "gamma" and (gate in ("ivltrv90",) or cut != (14, 45)):
                                    continue  # debit spreads: one cutoff, four gates (keeps the grid finite)
                                rets, holds, dates = [], [], []
                                for nm, (d, side, e, path) in evs:
                                    rows, atr = data[nm][0], data[nm][1]
                                    xp, xi = under_exit(rows, e, path, side, k * atr[e], ex)
                                    right = "call" if side > 0 else "put"
                                    iv = vix_prev(d)[0] / 100.0
                                    c0 = rows[e][4]
                                    t0 = G.dte(nm, rows[e][0])
                                    t1 = t0 - held_days(rows, e, xi)
                                    kb = P.strike_for(c0, G.STEP[nm], right, 0)
                                    p0 = opt_px(nm, c0, kb, t0, iv, right)
                                    p1 = opt_px(nm, xp, kb, t1, iv, right)
                                    if width:
                                        ks = P.strike_for(c0, G.STEP[nm], right, width)
                                        p0 -= opt_px(nm, c0, ks, t0, iv, right)
                                        p1 -= opt_px(nm, xp, ks, t1, iv, right)
                                    if p0 <= 0.5:
                                        continue
                                    legs = 2 if width else 1
                                    r = (p1 - p0 - G.HALF * legs * 2 * p0) / p0 - G.COST
                                    rets.append(r)
                                    holds.append((xi - e) * TF_MIN[tf] / 60.0)
                                    dates.append(d)
                                if len(rets) < 1:
                                    continue
                                c = f"c{cut[0]}{cut[1]:02d}"
                                if fam == "gamma":
                                    tag = f"ivrv_gamma__{trig}_{gate}_{c}__long_opt__{tf}__atr{kt(k)}_{ex}__v1"
                                else:
                                    tag = f"trend_debit__{trig}_{gate}_w{width}__long_opt__{tf}__atr{kt(k)}_{ex}__v1"
                                res.append(summarise(tag, "long", tf, rets, holds, None, sess, oc, dates,
                                                     {"family": fam if fam == "gamma" else "debit", "view": 6 if fam == "gamma" else 7,
                                                      "trigger": trig, "gate": gate, "stop": f"atr{kt(k)}", "exit": ex}))


# ---------------------------------------------------------------------------------------------------------- F3
def fam_gap_v6(res):
    for tf in ("5m", "15m"):
        data = {}
        for name, fn in G.FILES.items():
            rows = G.load(tf, fn)
            data[name] = (rows, G.trades_for(name, tf, rows, None))
        sess = len({r[0].date() for nm in data for r in data[nm][0]})
        for mode in ("cont", "fade"):
            for g in G.GAPS:
                for otm in G.OTMS:
                    for ecode, trail, hold_s in FNO_C5_EXITS:
                        rets, holds, dates = [], [], []
                        for nm, (rows, evs) in data.items():
                            for d, gap, e, path in evs:
                                if abs(gap) < g or vix_prev(d) is None:
                                    continue
                                side = (1 if gap > 0 else -1) * (1 if mode == "cont" else -1)
                                right = "call" if side > 0 else "put"
                                iv = vix_prev(d)[0] / 100.0
                                c0 = rows[e][4]
                                kb = P.strike_for(c0, G.STEP[nm], right, otm)
                                t0 = G.dte(nm, rows[e][0])
                                p0 = opt_px(nm, c0, kb, t0, iv, right)
                                if p0 <= 0.5:
                                    continue
                                stop, best, armed, xp, xi = p0 * (1 - trail), p0, False, None, path[-1]
                                for i in path[1:]:
                                    t = t0 - held_days(rows, e, i)
                                    worst = rows[i][3] if side > 0 else rows[i][2]
                                    pw = opt_px(nm, worst, kb, t, iv, right)
                                    if pw <= stop:
                                        xp, xi = stop, i
                                        break
                                    pc = opt_px(nm, rows[i][4], kb, t, iv, right)
                                    best = max(best, pc)
                                    if best >= p0 * (1 + trail):
                                        armed = True
                                    if armed:
                                        stop = max(stop, best * (1 - trail))
                                    if (rows[i][0] - rows[e][0]).total_seconds() + TF_MIN[tf] * 60 > hold_s:
                                        xp, xi = pc, i
                                        break
                                if xp is None:
                                    xp = opt_px(nm, rows[xi][4], kb, t0 - held_days(rows, e, xi), iv, right)
                                r = xp * (1 - G.HALF) / (p0 * (1 + G.HALF)) - 1 - G.COST
                                rets.append(r)
                                holds.append((xi - e) * TF_MIN[tf] / 60.0)
                                dates.append(d)
                        if not rets:
                            continue
                        tag = (f"idxgap_v6x__{mode}_g{str(g).replace('.', 'd')}_w30_otm{otm}__long_opt__{tf}__{ecode}__v1")
                        res.append(summarise(tag, "long", tf, rets, holds, None, sess, oos_cut_of(dates), dates,
                                             {"family": "gap_v6x", "view": 6, "mode": mode, "gap_min_pct": g, "otm": otm,
                                              "stop": "prem3pct", "exit": ecode}))


FNO_C5_EXITS = (("trail3arm1r_hold15", 0.03, 900), ("trail3arm1r_hold30", 0.03, 1800))  # main.FNO_C5_EXITS


# ---------------------------------------------------------------------------------------------------------- F4
def fam_condor(res):
    for tf in TFS:
        for dte_want in (0, 1):
            for struct in ("fly", "c0d5", "c1d0"):
                for gate in ("none", "vixlt15", "vixlt13", "vixge15"):
                    for exc in ("hold", "tp50", "sl1x", "tp50_sl1x", "sl2x"):
                        rets, holds, dates, sess_days = [], [], [], set()
                        for nm, fn in G.FILES.items():
                            rows = G.load(tf, fn)
                            step = G.STEP[nm]
                            for d, idx in by_day(rows).items():
                                if not in_window(tf, d) or rows[idx[0]][0].time() != dt.time(9, 15):
                                    continue
                                sess_days.add(d)
                                t_open = G.dte(nm, rows[idx[0]][0])
                                day_dte = 0 if t_open <= 1.01 * G.TD else (1 if t_open <= 2.01 * G.TD else 9)
                                if day_dte != dte_want:
                                    continue
                                v = vix_prev(d)[0]
                                if (gate == "vixlt15" and v >= 15) or (gate == "vixlt13" and v >= 13) or \
                                        (gate == "vixge15" and v < 15):
                                    continue
                                start = dt.time(9, 45) if tf != "1h" else dt.time(10, 15)
                                ent = [i for i in idx if (rows[i][0] + dt.timedelta(minutes=TF_MIN[tf])).time() == start]
                                if not ent:
                                    continue
                                e = ent[0]
                                path = [i for i in idx if i >= e and (rows[i][0] + dt.timedelta(minutes=TF_MIN[tf])).time() <= G.SQ]
                                if len(path) < 2:
                                    continue
                                s0, iv, t0 = rows[e][4], v / 100.0, G.dte(nm, rows[e][0])
                                atm = round(s0 / step) * step
                                off = {"fly": 0, "c0d5": 0.005, "c1d0": 0.01}[struct]
                                kc = atm + max(round(s0 * off / step), 0) * step
                                kp = atm - max(round(s0 * off / step), 0) * step
                                wing = 4 * step
                                legs = ((kc, "call", -1), (kp, "put", -1), (kc + wing, "call", 1), (kp - wing, "put", 1))

                                def val(s, t):
                                    return sum(-q * opt_px(nm, s, k, t, iv, r) for k, r, q in legs)  # short value

                                credit = val(s0, t0)
                                prem0 = [opt_px(nm, s0, k, t0, iv, r) for k, r, q in legs]
                                if credit <= 0.5:
                                    continue
                                max_risk = wing - credit
                                xi, xv = path[-1], None
                                for i in path[1:]:
                                    t = t0 - held_days(rows, e, i)
                                    worst = max(val(rows[i][2], t), val(rows[i][3], t))
                                    if "sl1x" in exc and worst >= 2 * credit:
                                        xi, xv = i, 2 * credit
                                        break
                                    if exc == "sl2x" and worst >= 3 * credit:
                                        xi, xv = i, 3 * credit
                                        break
                                    vc = val(rows[i][4], t)
                                    if "tp50" in exc and vc <= 0.5 * credit:
                                        xi, xv = i, vc
                                        break
                                if xv is None:
                                    xv = val(rows[xi][4], t0 - held_days(rows, e, xi))
                                pnl_pts = credit - xv
                                prem1 = [opt_px(nm, rows[xi][4], k, t0 - held_days(rows, e, xi), iv, r) for k, r, q in legs]
                                spread = sum(max(G.HALF * p, 0.25) for p in prem0) + sum(max(G.HALF * p, 0.25) for p in prem1)
                                cost = sum(FH.round_trip_cost("opt", a * LOT[nm], b * LOT[nm]) for a, b in zip(prem0, prem1))
                                net = (pnl_pts - spread) * LOT[nm] - cost
                                rets.append(net / (max_risk * LOT[nm]))
                                holds.append((xi - e) * TF_MIN[tf] / 60.0)
                                dates.append(d)
                        if not rets:
                            continue
                        tag = f"expiry_condor__{struct}_dte{dte_want}_{gate}__short_opt__{tf}__w4_{exc}__v1"
                        res.append(summarise(tag, "short", tf, rets, holds, None, len(sess_days), oos_cut_of(dates), dates,
                                             {"family": "condor", "view": 7, "struct": struct, "dte": dte_want, "gate": gate,
                                              "stop": exc, "exit": exc, "ret_basis": "net / max risk"}))


# ---------------------------------------------------------------------------------------------------------- F6 / F7
def fam_futures(res):
    for tf in TFS:
        data = {}
        for name, fn in G.FILES.items():
            rows = G.load(tf, fn)
            data[name] = (rows, G.atr14(rows), triggers(rows, tf, dt.time(14, 45)))
        sess = len({r[0].date() for nm in data for r in data[nm][0] if in_window(tf, r[0].date())})
        for trig in ("orb", "ema"):
            for gate in ("none", "vixdiv", "vixdiv3"):
                evs = []
                for nm in data:
                    for ev in data[nm][2][trig]:
                        v = vix_prev(ev[0])
                        if not in_window(tf, ev[0]):
                            continue
                        if gate != "none":
                            thr = 0.03 if gate == "vixdiv3" else 0.0
                            if not ((ev[1] > 0 and v[1] < -thr) or (ev[1] < 0 and v[1] > thr)):
                                continue
                        evs.append((nm, ev))
                if not evs:
                    continue
                oc = oos_cut_of([ev[0] for _, ev in evs])
                for hedge in ("none", "atm", "d25", "collar25"):
                    if hedge != "none" and gate == "vixdiv3":
                        continue
                    for k in KS:
                        for ex in EXITS:
                            rets, holds, dates = [], [], []
                            for nm, (d, side, e, path) in evs:
                                rows, atr = data[nm][0], data[nm][1]
                                xp, xi = under_exit(rows, e, path, side, k * atr[e], ex)
                                c0, lot = rows[e][4], LOT[nm]
                                direction = "long" if side > 0 else "short"
                                if hedge == "none":
                                    tr = FH.trade_result(direction, lot, c0, xp)
                                    rets.append(tr["net_pct"] / 100.0)
                                else:
                                    iv = vix_prev(d)[0] / 100.0
                                    t0 = G.dte(nm, rows[e][0])
                                    t1 = t0 - held_days(rows, e, xi)
                                    hr = "put" if side > 0 else "call"
                                    kh = (P.strike_for(c0, G.STEP[nm], hr, 0) if hedge == "atm"
                                          else strike_delta(nm, c0, t0, iv, hr, 0.25))
                                    o0 = opt_px(nm, c0, kh, t0, iv, hr) * (1 + G.HALF)
                                    o1 = opt_px(nm, xp, kh, t1, iv, hr) * (1 - G.HALF)
                                    tr = FH.trade_result(direction, lot, c0, xp, o0, o1)
                                    net, cap = tr["net_inr"], tr["capital_inr"]
                                    if hedge == "collar25":
                                        sr = "call" if side > 0 else "put"
                                        ks = strike_delta(nm, c0, t0, iv, sr, 0.25)
                                        s0 = opt_px(nm, c0, ks, t0, iv, sr) * (1 - G.HALF)
                                        s1 = opt_px(nm, xp, ks, t1, iv, sr) * (1 + G.HALF)
                                        net += (s0 - s1) * lot - FH.round_trip_cost("opt", s1 * lot, s0 * lot)
                                        cap -= s0 * lot  # the sold call/put's premium funds part of the hedge
                                    rets.append(net / max(cap, 1.0))
                                holds.append((xi - e) * TF_MIN[tf] / 60.0)
                                dates.append(d)
                            fam = "fut_vixdiv" if hedge == "none" else "fut_hedge_iv"
                            gtag = gate if hedge == "none" else f"{gate}_{hedge}"
                            tag = f"{fam}__{trig}_{gtag}__both__{tf}__atr{kt(k)}_{ex}__v1"
                            res.append(summarise(tag, "both", tf, rets, holds, None, sess, oc, dates,
                                                 {"family": fam, "view": 8 if hedge == "none" else 9, "trigger": trig,
                                                  "gate": gate, "hedge": hedge, "stop": f"atr{kt(k)}", "exit": ex,
                                                  "ret_basis": "net / (20% margin + hedge premium)"}))


# ---------------------------------------------------------------------------------------------------------- F1
def load_equity():
    """{sym: [(ts, o, h, l, c)]} from the 5m equity archive (IST timestamps)."""
    out = {}
    base = os.path.join(ROOT, "docs", "intraday", "5m")
    for fn in sorted(os.listdir(base)):
        with gzip.open(os.path.join(base, fn), "rt") as f:
            next(f)
            for ln in f:
                p = ln.rstrip().split(",")
                out.setdefault(p[0], []).append((dt.datetime.strptime(p[1][:16], "%Y-%m-%dT%H:%M"),
                                                 float(p[2]), float(p[3]), float(p[4]), float(p[5])))
    return out


def fam_news(res):
    eq = load_equity()
    events = []  # (day, sym, gap, rows, atr, e, path)
    sess = set()
    for sym, rows in eq.items():
        rows.sort()
        atr = G.atr14(rows)
        days = by_day(rows)
        dl = sorted(days)
        for a, b in zip(dl, dl[1:]):
            idx = days[b]
            sess.add(b)
            if rows[idx[0]][0].time() != dt.time(9, 15) or vix_prev(b) is None:
                continue
            gap = (rows[idx[0]][1] / rows[days[a][-1]][4] - 1) * 100
            if abs(gap) < 2.0:
                continue
            ent = [i for i in idx if rows[i][0].time() == dt.time(9, 40)]
            if not ent:
                continue
            e = ent[0]
            path = [i for i in idx if i >= e and (rows[i][0] + dt.timedelta(minutes=5)).time() <= G.SQ]
            if len(path) > 1:
                events.append((b, sym, gap, rows, atr, e, path))
    for mode in ("cont", "fade"):
        for g in (2.0, 3.0):
            for gate in ("none", "vixlt15", "vixfall", "vixrise"):
                evs = []
                for ev in events:
                    v = vix_prev(ev[0])
                    if abs(ev[2]) < g or (gate == "vixlt15" and v[0] >= 15) or (gate == "vixfall" and v[1] >= 0) \
                            or (gate == "vixrise" and v[1] <= 0):
                        continue
                    evs.append(ev)
                if not evs:
                    continue
                oc = oos_cut_of([ev[0] for ev in evs])
                for k in KS:
                    for ex in EXITS:
                        rets, holds, dates = [], [], []
                        for d, sym, gap, rows, atr, e, path in evs:
                            side = (1 if gap > 0 else -1) * (1 if mode == "cont" else -1)
                            xp, xi = under_exit(rows, e, path, side, k * atr[e], ex)
                            rets.append(side * (xp / rows[e][4] - 1) - G.COST)
                            holds.append((xi - e) * 5 / 60.0)
                            dates.append(d)
                        tag = f"news_ivgate__{mode}_g{int(g)}_w25_{gate}__both__5m__atr{kt(k)}_{ex}__v1"
                        res.append(summarise(tag, "both", "5m", rets, holds, None, len(sess), oc, dates,
                                             {"family": "news_ivgate", "view": 5, "mode": mode, "gap_min_pct": g,
                                              "gate": gate, "stop": f"atr{kt(k)}", "exit": ex}))


def main():
    res = []
    only = set(sys.argv[1:])
    for name, fn in (("news", fam_news), ("optdir", fam_option_dir), ("gapv6", fam_gap_v6), ("condor", fam_condor),
                     ("fut", fam_futures)):
        if only and name not in only:
            continue
        n0 = len(res)
        fn(res)
        print(name, len(res) - n0, "cells, >1:", sum(1 for r in res[n0:] if r["pfnet"] > 1.0), flush=True)
    res.sort(key=lambda r: -r["pfnet"])
    json.dump({"ref": "B-2075..B-2081 IV/Greeks families (2026-12-21)", "label": P.PROXY_LABEL,
               "iv": "prior-day India VIX", "cost_pct": G.COST * 100, "rows": res}, open(OUT, "w"), indent=0)
    print(len(res), "cells total")


if __name__ == "__main__":
    main()
