"""B-2022 run 3 (2026-12-21 IST): index overnight-gap trigger expressed as a bought ATM/OTM index option (View 6 idea).

Research only: no orders, no live logic touched, nothing wired unless pooled PFnet > 1.00.
Idea: NIFTY / SENSEX open with a gap vs the prior session close. `cont` buys the option in the gap direction
(gap up -> call), `fade` buys against it (gap up -> put). Entry at the close of the bar that ends WAIT minutes after
09:15 IST; same-day exit (B-2045: no naked option overnight), square-off 15:10 IST.
Premium: option_premium_proxy Black-Scholes (constant IV, no skew/crush; PROXY, not real-money evidence) with a
0.5% half spread each side, then the house 0.8% round-trip cost on the premium return (decision metric).
Stops/exits (B-1907): underlying ATR(14) stop k 0.5/1.0/1.5/2.5/4.0; exits: 15:10 close, R targets 1/1.5/2/3,
breakeven at 0.5R/1R, ATR trail armed at 1R, 2%/5% trail of the best close. Both modes, both gap signs, 5m/15m/1h.
Pooled over NIFTY + SENSEX. Weekly expiry weekday follows the exchange calendar changes (approximate, holidays ignored).
Data: docs/intraday/proxy/<tf>/_NSEI|_BSESN (5m/15m from 2026-09-21, 1h from 2024-01-03). IV 0.13 (India VIX not
reachable from this session). Output: docs/backtest_data/b2022_idxgap_opt_20261221.json
"""
import datetime as dt
import gzip
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import option_premium_proxy as P  # noqa: E402

IV = 0.13
HALF = 0.005
COST = 0.008
STEP = {"NIFTY": 50, "SENSEX": 100}
FILES = {"NIFTY": "_NSEI", "SENSEX": "_BSESN"}
GAPS = (0.3, 0.6)
OTMS = (0, 2)
KS = (0.5, 1.0, 1.5, 2.5, 4.0)
EXITS = ("close", "r1", "r1d5", "r2", "r3", "be0d5", "be1", "atrtrail", "trail_pct2", "trail_pct5")
WAIT = {"5m": 30, "15m": 30, "1h": 60}
TF_MIN = {"5m": 5, "15m": 15, "1h": 60}
SQ = dt.time(15, 10)
SESSION_MIN = 375.0
TD = 365.0 / 252.0  # trading days -> the proxy's calendar-day year (bs_price uses /365)


def expiry_wd(name, d):
    if name == "NIFTY":
        return 3 if d < dt.date(2025, 9, 1) else 1
    if d < dt.date(2025, 1, 1):
        return 4
    return 1 if d < dt.date(2025, 9, 1) else 3


def dte(name, ts):
    d = ts.date()
    wd = expiry_wd(name, d)
    exp = d + dt.timedelta(days=(wd - d.weekday()) % 7)
    end = dt.datetime.combine(exp, dt.time(15, 30))
    if ts > end:
        exp = exp + dt.timedelta(days=7)
        end = dt.datetime.combine(exp, dt.time(15, 30))
    left_today = max((dt.datetime.combine(d, dt.time(15, 30)) - ts).total_seconds() / 60.0, 0.0) / SESSION_MIN
    full = sum(1 for j in range(1, (exp - d).days + 1) if (d + dt.timedelta(days=j)).weekday() < 5)
    if exp == d:
        full = 0
    return max((left_today + full) * TD, 5.0 / 1440.0)


def load(tf, fn):
    rows = []
    with gzip.open(os.path.join(ROOT, "docs", "intraday", "proxy", tf, fn + ".csv.gz"), "rt") as f:
        next(f)
        for ln in f:
            p = ln.strip().split(",")
            ts = dt.datetime.strptime(p[0][:16], "%Y-%m-%dT%H:%M") + dt.timedelta(hours=5, minutes=30)
            rows.append((ts, float(p[1]), float(p[2]), float(p[3]), float(p[4])))
    return rows


def atr14(rows):
    out, prev, trs = [], None, []
    for ts, o, h, l, c in rows:
        tr = h - l if prev is None else max(h - l, abs(h - prev), abs(l - prev))
        trs.append(tr)
        out.append(float(np.mean(trs[-14:])))
        prev = c
    return out


def trades_for(name, tf, rows, atr):
    """Yield (day, sign, entry_idx, path_idx_list) per gap day; sign +1 gap up / -1 gap down."""
    bar = TF_MIN[tf]
    days = {}
    for i, r in enumerate(rows):
        days.setdefault(r[0].date(), []).append(i)
    dl = sorted(days)
    out = []
    for a, b in zip(dl, dl[1:]):
        prev_c = rows[days[a][-1]][4]
        idx = days[b]
        if rows[idx[0]][0].time() != dt.time(9, 15):
            continue
        gap = (rows[idx[0]][1] / prev_c - 1) * 100
        want = dt.datetime.combine(b, dt.time(9, 15)) + dt.timedelta(minutes=WAIT[tf] - bar)
        ent = [i for i in idx if rows[i][0] == want]
        if not ent:
            continue
        e = ent[0]
        path = [i for i in idx if i >= e and (rows[i][0] + dt.timedelta(minutes=bar)).time() <= SQ] or [e]
        if path[-1] == e:
            nxt = [i for i in idx if i > e]
            if not nxt:
                continue
            path = [e, nxt[0]]
        out.append((b, gap, e, path))
    return out


def sim(name, rows, atr, e, path, side, k, ex, otm, bar):
    """side +1 call (long underlying view), -1 put. Returns net premium return after spread + 0.8%."""
    c0 = rows[e][4]
    risk = k * atr[e]
    stop = c0 - side * risk
    best = c0
    exit_px = rows[path[-1]][4]
    exit_i = path[-1]
    be_done = False
    for i in path[1:]:
        ts, o, h, l, c = rows[i]
        adverse = l if side > 0 else h
        if (adverse - stop) * side <= 0:
            exit_px, exit_i = stop, i
            break
        fav = h if side > 0 else l
        if ex.startswith("r"):
            m = {"r1": 1, "r1d5": 1.5, "r2": 2, "r3": 3}[ex]
            tgt = c0 + side * m * risk
            if (fav - tgt) * side >= 0:
                exit_px, exit_i = tgt, i
                break
        best = max(best, c) if side > 0 else min(best, c)
        if ex.startswith("be") and not be_done:
            m = 0.5 if ex == "be0d5" else 1.0
            if (fav - (c0 + side * m * risk)) * side >= 0:
                stop = c0
                be_done = True
        if ex == "atrtrail" and (best - (c0 + side * risk)) * side >= 0:
            ns = best - side * risk
            stop = max(stop, ns) if side > 0 else min(stop, ns)
        if ex.startswith("trail_pct"):
            pc = 0.02 if ex == "trail_pct2" else 0.05
            ns = best * (1 - side * pc)
            stop = max(stop, ns) if side > 0 else min(stop, ns)
    right = "call" if side > 0 else "put"
    strike = P.strike_for(c0, STEP[name], right, otm)
    t0 = dte(name, rows[e][0])
    # session clock: a trading day's theta is burnt inside the 375-minute session, not spread over 24 h
    # (the calendar clock gave a no-signal call AND put +11%/trade on the 1h control; see learnings)
    held_days = (rows[exit_i][0] - rows[e][0]).total_seconds() / 60.0 / SESSION_MIN * TD
    p0 = P.bs_price(c0, strike, t0, IV, right)
    p1 = P.bs_price(exit_px, strike, max(t0 - held_days, 5.0 / 1440.0), IV, right)
    if p0 <= 0.5:
        return None, 0
    r = p1 * (1 - HALF) / (p0 * (1 + HALF)) - 1 - COST
    return r, (exit_i - e)


def pf(x):
    x = np.asarray(x)
    w, l = x[x > 0].sum(), -x[x < 0].sum()
    return float(w / l) if l > 0 else (99.0 if w > 0 else 0.0)


def main():
    res = []
    for tf in ("5m", "15m", "1h"):
        data = {}
        for name, fn in FILES.items():
            rows = load(tf, fn)
            data[name] = (rows, atr14(rows), trades_for(name, tf, rows, None))
        for mode in ("cont", "fade"):
            for g in GAPS:
                for otm in OTMS:
                    for k in KS:
                        for ex in EXITS:
                            rets, holds, days_set, oos = [], [], set(), []
                            for name, (rows, atr, evs) in data.items():
                                cut = int(len(evs) * 0.7)
                                for j, (day, gap, e, path) in enumerate(evs):
                                    if abs(gap) < g:
                                        continue
                                    side = (1 if gap > 0 else -1) * (1 if mode == "cont" else -1)
                                    r, hb = sim(name, rows, atr, e, path, side, k, ex, otm, TF_MIN[tf])
                                    if r is None:
                                        continue
                                    rets.append(r)
                                    holds.append(hb * TF_MIN[tf] / 60.0)
                                    days_set.add(day)
                                    if j >= cut:
                                        oos.append(r)
                            if not rets:
                                continue
                            sess = len({d for _, (_, _, evs) in data.items() for d, *_ in evs})
                            kt = str(k).replace(".", "d")
                            tag = (f"idxgap_opt__{mode}_g{str(g).replace('.', 'd')}_w{WAIT[tf]}_otm{otm}"
                                   f"__long_opt__{tf}__atr{kt}_{ex}__v1")
                            res.append({"tag": tag, "dir": "long", "tf": tf, "n": len(rets),
                                        "pfnet": round(pf(rets), 3), "pfnet_oos": round(pf(oos), 3) if oos else None,
                                        "n_oos": len(oos), "avg_net_pct": round(float(np.mean(rets)) * 100, 3),
                                        "win_pct": round(float((np.asarray(rets) > 0).mean()) * 100, 1),
                                        "avg_hold_h": round(float(np.mean(holds)), 2),
                                        "ret_per_day_pct": round(float(np.sum(rets)) * 100 / max(sess, 1), 3),
                                        "stop": f"atr{kt}", "exit": ex, "mode": mode, "gap_min_pct": g, "otm": otm})
    res.sort(key=lambda r: -r["pfnet"])
    out = os.path.join(ROOT, "docs", "backtest_data", "b2022_idxgap_opt_20261221.json")
    json.dump({"ref": "B-2022 run 3 (2026-12-21)", "label": P.PROXY_LABEL, "iv": IV, "cost_pct": COST * 100,
               "rows": res}, open(out, "w"), indent=0)
    print(len(res), "cells; top 8:")
    for r in res[:8]:
        print(r["tag"], r["n"], r["pfnet"], r["pfnet_oos"], r["avg_net_pct"], r["ret_per_day_pct"])
    print("above 1.00:", sum(1 for r in res if r["pfnet"] > 1.0))


if __name__ == "__main__":
    main()
