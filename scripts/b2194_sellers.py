"""B-2194 (user 2026-12-23): the option SELLER side of View 6 and credit spreads for View 7, on the signals the buyers use.

A rise is sold as a put, a fall as a call (the leg opposite to the one a buyer takes); a credit spread buys a wing 2 or 4 strikes further
out. The list was fixed before the first run:
  signals  first opening-range break / first EMA 9x21 cross of the day, last entry 13:30 or 14:45, five volatility gates (B-2076);
           control = both sides sold at 09:45 (1h: 10:15) every day, no signal at all: what selling alone earns at these prices;
           index gap >= 0.3 / 0.6% continued or faded at 09:45 (B-2073); 5m, 15m, 1h candles of NIFTY and SENSEX
  strike   at the money, or 2 strikes out of the money
  wing     none (naked), 2, 4 strikes
  stop     premium of the position 25 / 50 / 100% above what was received: every cell has one from entry
  target   30 / 50 / 80% of the credit kept, or the close (15:10 IST)
Prices are the Black-Scholes proxy of B-2075 (IV = prior day's India VIX, constant in the day, no smile): NOT evidence for real money.
In a candle the worst point is tried first, so a stop beats a target. Spread 0.5% (at least 0.25 points) a leg and side, brokerage and
taxes from fno_futhedge.round_trip_cost. Capital: 15% of the index value for a naked leg (an ESTIMATE of Kotak's margin), the most it can
lose for a spread; PFnet hardly depends on it. Halves = the days split in the middle.
usage: python3 scripts/b2194_sellers.py OUT.csv.gz"""
import collections
import csv
import datetime as dt
import gzip
import io
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import b2022_idxgap_options as G  # noqa: E402
import b2075_iv_families as B  # noqa: E402

MARGIN = .15
STOPS, TARGETS, WINGS, OTMS = (.25, .5, 1.0), (.3, .5, .8, None), (0, 2, 4), (0, 2)


def signals(tf):
    """{rule: [(index, day, side, bar, path)]}"""
    out, data = collections.defaultdict(list), {}
    for nm, fn in G.FILES.items():
        rows = G.load(tf, fn)
        data[nm], dc = rows, B.daily_closes(nm)
        for cut in ((13, 30), (14, 45)):
            t = B.triggers(rows, tf, dt.time(*cut))
            for trig in ("orb", "ema"):
                for gate in ("none", "ivltrv", "ivltrv90", "vixlt15", "vixfall"):
                    out[f"{trig}_{gate}_c{cut[0]}{cut[1]:02d}"] += [(nm, *ev) for ev in t[trig] if B.in_window(tf, ev[0]) and B.gate_iv(gate, ev[0], dc)]
        for d, gap, e, path in G.trades_for(nm, tf, rows, None):
            for g in G.GAPS:
                if abs(gap) >= g and B.vix_prev(d):
                    for mode in ("cont", "fade"):
                        out[f"gap{mode}_g{str(g).replace('.', 'd')}"].append((nm, d, (1 if gap > 0 else -1) * (1 if mode == "cont" else -1), e, path))
            if B.vix_prev(d) and B.in_window(tf, d):
                out["control_both"] += [(nm, d, side, e, path) for side in (1, -1)]
    return data, out


def legs_of(nm, c0, side, otm, wing):
    """[(strike, right, +1 bought / -1 sold)]: a put below for a rise, a call above for a fall."""
    right = "put" if side > 0 else "call"
    legs = [(B.P.strike_for(c0, G.STEP[nm], right, otm), right, -1)]
    return legs + [(B.P.strike_for(c0, G.STEP[nm], right, otm + wing), right, 1)] if wing else legs


def path_values(nm, rows, side, e, path, legs, iv):
    """Cost to close at entry, and per later candle at its worst point and at its close; leg prices at entry and per candle close."""
    t0 = G.dte(nm, rows[e][0])
    px = lambda s, i: np.array([B.opt_px(nm, s, k, t0 - B.held_days(rows, e, i), iv, r) for k, r, _q in legs])  # noqa: E731
    q = -np.array([x[2] for x in legs], float)
    p0 = px(rows[e][4], e)
    closes = [px(rows[i][4], i) for i in path[1:]]
    return p0, float(q @ p0), [float(q @ px(rows[i][3 if side > 0 else 2], i)) for i in path[1:]], [float(q @ p) for p in closes], closes


def outcome(credit, worst, close, stop, target):
    """(candle number, cost to close)"""
    for j, (w, c) in enumerate(zip(worst, close)):
        if w >= credit * (1 + stop):
            return j, credit * (1 + stop)
        if target and c <= credit * (1 - target):
            return j, c
    return len(close) - 1, close[-1]


def net_of(nm, c0, legs, p0, p1, credit, back, wing):
    lot = B.LOT[nm]
    spread = sum(max(G.HALF * x, .25) for x in (*p0, *p1))
    cost = sum(B.FH.round_trip_cost("opt", a * lot, b * lot) for a, b in zip(p0, p1))
    cap = (wing * G.STEP[nm] - credit) if wing else MARGIN * c0
    return ((credit - back - spread) * lot - cost) / (cap * lot)


def main(out):
    rows_out = []
    for tf in B.TFS:
        data, sig = signals(tf)
        memo = {}
        for rule, evs in sorted(sig.items()):
            days = sorted({e[1] for e in evs})
            if len(evs) < 1:
                continue
            mid = days[len(days) // 2]
            for otm in OTMS:
                for wing in WINGS:
                    cells = collections.defaultdict(list)
                    for nm, d, side, e, path in evs:
                        key = (nm, e, side, otm, wing)
                        rows = data[nm]
                        if key not in memo:
                            legs = legs_of(nm, rows[e][4], side, otm, wing)
                            memo[key] = (legs, *path_values(nm, rows, side, e, path, legs, B.vix_prev(d)[0] / 100))
                        legs, p0, credit, worst, close, px = memo[key]
                        if credit <= .5 or not close or (wing and credit >= wing * G.STEP[nm]):
                            continue
                        for sl in STOPS:
                            for tg in TARGETS:
                                j, back = outcome(credit, worst, close, sl, tg)
                                cells[(sl, tg)].append((net_of(nm, rows[e][4], legs, p0, px[j], credit, back, wing), d >= mid, (j + 1) * B.TF_MIN[tf] / 60))
                    fam = "credit_spread" if wing else "sold_opt"
                    for (sl, tg), r in cells.items():
                        x, late = np.array([a[0] for a in r]), np.array([a[1] for a in r])
                        tag = f"{fam}__{rule}_otm{otm}{f'_w{wing}' if wing else ''}__short_opt__{tf}__sl{int(sl * 100)}_{f'tp{int(tg * 100)}' if tg else 'close'}__v1"
                        rows_out.append({"tag": tag, "n": len(x), "pfnet": round(B.pf(x), 3), "pfnet_1st_half": round(B.pf(x[~late]), 3) if (~late).any() else "",
                                         "pfnet_2nd_half": round(B.pf(x[late]), 3) if late.any() else "", "avg_net_pct": round(100 * x.mean(), 3),
                                         "win_pct": round(100 * (x > 0).mean(), 1), "worst_pct": round(100 * x.min(), 1), "avg_hold_h": round(float(np.mean([a[2] for a in r])), 2)})
        print(tf, len(rows_out), flush=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, list(rows_out[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows_out)
    with open(out, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:
        f.write(buf.getvalue().encode())
    return rows_out


if __name__ == "__main__":
    main(sys.argv[1])
