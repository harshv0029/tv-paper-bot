"""B-2126 second half (Murphy p. 154): does selling just before a round number beat other profit targets? Daily breakouts (first close
above the last 20 or 55 highs) on the full NSE file from the store, next-open entry, fixed stop k x ATR14, out after 30 days at the
latest, 0.8% cost, one trade per stock at a time. Targets, all at least 1 ATR away: just before the next round number (0.1% short of
it), just beyond it (0.5% past), and the same rule on a grid moved by half a step (numbers that are not round) as the control.
Round steps: 10 under Rs 100, 50 to 500, 100 to 2,000, 500 to 10,000, 1,000 above. Shorts mirror it.
usage: python3 docs/research/round_number_exit_b2126_20261223.py <out.csv>   (MARKET_DATA_CACHE set, from the repo root)"""
import csv
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts")]
import main  # noqa: E402
import store_replay as R  # noqa: E402
import unwired_rules as U  # noqa: E402
from book_ideas_rules import _weeks, breakouts  # noqa: E402

HOLD, COST = 30, 0.8
KINDS = ("none", "before_round", "past_round", "before_half", "past_half")


def step_of(p):
    return np.select([p < 100, p < 500, p < 2000, p < 10000], [10, 50, 100, 500], 1000).astype(float)


def target(ep, atr, side, kind):
    if kind == "none":
        return np.full(len(ep), np.inf * side)
    st = step_of(ep)
    off = st / 2 if kind.endswith("half") else 0 * st
    near = ep + side * atr
    r = (np.ceil((near - off) / st) if side == 1 else np.floor((near - off) / st)) * st + off
    return r * (1 + side * (-0.001 if kind.startswith("before") else 0.005))


def walk(o, h, lo, c, i, atr, side, k, kind):
    """(exit offset, price) per signal; the stop is checked before the target on the same day, gaps fill at the open."""
    n, ep = len(o), o[i + 1]
    stop, tgt = ep - side * k * atr[i], target(ep, atr[i], side, kind)
    j = i[:, None] + 1 + np.arange(HOLD)
    ok = j < n
    j = np.minimum(j, n - 1)
    O, H, L_ = o[j], h[j], lo[j]
    s_hit = ((L_ <= stop[:, None]) if side == 1 else (H >= stop[:, None])) & ok
    t_hit = ((H >= tgt[:, None]) if side == 1 else (L_ <= tgt[:, None])) & ok
    first = lambda a: np.where(a.any(1), a.argmax(1), 10 ** 6)  # noqa: E731
    fs, ft, last = first(s_hit), first(t_hit), ok.sum(1) - 1
    x = np.minimum(np.minimum(fs, ft), last)
    q = np.arange(len(i))
    ox = O[q, x]
    px_s = np.minimum(ox, stop) if side == 1 else np.maximum(ox, stop)
    px_t = np.maximum(ox, tgt) if side == 1 else np.minimum(ox, tgt)
    px = np.where((fs <= ft) & (fs <= last), px_s, np.where(ft <= last, px_t, c[j[q, x]]))
    return x, px, ep


def pf(x):
    loss = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / loss), 4) if loss > 0 else None


def run(out):
    syms = sorted(s for s in set(main._load_nse_universe_from_file()) if s.endswith(".NS"))
    res = {}
    for _s, df, bad in R.frames(main, "1d", syms, "2016-01-01", "2026-12-21", pd.Timestamp("2026-12-21")):
        o, h, lo, c, v = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close", "Volume"))
        atr, wk, bs, yr = U.atr14(h, lo, c), _weeks(df.index), np.r_[0, np.cumsum(bad)], df.index.year.to_numpy()
        for n in (20, 55):
            for side in (1, -1):
                sig = breakouts(h, lo, c, v, wk, n, "none") if side == 1 else breakouts(1 / lo, 1 / h, 1 / c, v, wk, n, "none")
                i0 = np.flatnonzero(sig[:-2])
                i0 = i0[(atr[i0] > 0) & (o[i0 + 1] > 3 * atr[i0])]
                if not len(i0):
                    continue
                for k in (1.0, 1.5, 2.5):
                    for kind in KINDS:
                        x, px, ep = walk(o, h, lo, c, i0, atr, side, k, kind)
                        busy, keep = -1, []
                        for a, b in enumerate(i0):
                            if b > busy:
                                keep.append(a)
                                busy = b + 1 + x[a]
                        keep = np.array(keep)
                        e = i0[keep] + 1 + x[keep]
                        fine = bs[e + 1] == bs[i0[keep]]
                        g = side * (px[keep] / ep[keep] - 1) * 100
                        res.setdefault((n, side, k, kind), []).append(np.c_[g - COST, x[keep] + 1, yr[i0[keep]]][fine])
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("n side stop_atr target trades pfnet pfnet_to_2020 pfnet_from_2021 win_pct avg_net_pct avg_days net_pct_per_day".split())
        for (n, side, k, kind), parts in sorted(res.items(), key=str):
            t = np.concatenate(parts)
            y = t[:, 0]
            w.writerow([n, "long" if side == 1 else "short", k, kind, len(y), pf(y), pf(y[t[:, 2] <= 2020]), pf(y[t[:, 2] > 2020]),
                        round(100 * (y > 0).mean(), 2), round(y.mean(), 4), round(t[:, 1].mean(), 2), round(y.sum() / t[:, 1].sum(), 4)])


if __name__ == "__main__":
    run(sys.argv[1])
