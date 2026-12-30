"""B-2245 step 1: every wired daily pattern rule on shares with a fixed stop of 1 / 1.5 / 2.5 / 4 / 6 ATR and its own hold, the simulation of
scripts/pattern_lab.py (signal at the close, next open, stop filled at the stop or a worse open, one position a stock), on the 250 stocks
the bot scans. The outcome of an entry on every bar is worked out once a stock, so 1,700 rules take minutes.
Beside the plain result (0.8% cost): `fit` = only entries the account can buy (whole shares for RISK rupees, at least MIN rupees) with the
depository charge of Rs 23.60 on top of the cost, and the same split in two halves. RESEARCH ONLY.
Step 2, --exits: the same with targets of 1 / 1.5 / 2 / 3 R, breakeven at 0.5 / 1 R and trailing stops (the stop's own distance or 2% / 5% below
the best close, from the entry or from 1 R on). Levels move at the close and count from the next day; stop before target within one day.
--keep all.json = only rules whose buyable trades came to at least 0.95 with a stop up to 2.5 ATR in step 1.
usage: python3 scripts/pattern_stop_screen.py --out r.json [--part 0/4] [--risk 218] [--usable 21823]; then --join a.json b.json --out all.json"""
import argparse
import json
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import pattern_tight_stop_replay as T  # noqa: E402

KS = (1.0, 1.5, 2.5, 4.0, 6.0)
COST, DP, MIN = 0.008, 23.60, 4720.0
EXITS = ("fixed", "tgt1", "tgt1.5", "tgt2", "tgt3", "be0.5", "be1", "trail", "trail1", "pct2", "pct5")
PARTS = ("all", "is", "oos", "fit", "fit_is", "fit_oos")


def outcomes(o, h, l, c, atr, bad, hold, k, ex="fixed"):
    """For an entry signalled on every bar: gross return (nan = no trade) and the bar it ends on."""
    n = len(c)
    ret, end = np.full(n, np.nan), np.zeros(n, int)
    t = np.arange(n - hold) if n > hold else np.arange(0)
    if not len(t):
        return ret, end
    ent, stop = o[t + 1], o[t + 1] - k * atr[t]
    px, out = c[t + hold].copy(), t + hold
    live = np.ones(len(t), bool)
    risk, now, best = ent - stop, stop.copy(), ent.copy()
    x = float(ex.lstrip("abcdefghijklmnopqrstuvwxyz") or 0)
    tgt = ent + x * risk if ex.startswith("tgt") else np.full(len(t), np.inf)
    for j in range(1, hold + 1):
        hit = live & (l[t + j] <= now)
        px[hit], out[hit] = np.minimum(now, o[t + j])[hit], (t + j)[hit]
        live &= ~hit
        won = live & (h[t + j] >= tgt)
        px[won], out[won] = np.maximum(tgt, o[t + j])[won], (t + j)[won]
        live &= ~won
        if ex[:2] in ("be", "tr", "pc"):
            best = np.fmax(best, c[t + j])
            if ex.startswith("be"):
                new = np.where(best >= ent + x * risk, ent * (1 + COST), -np.inf)
            elif ex.startswith("trail"):
                new = np.where(best >= ent + x * risk, best - risk, -np.inf)
            else:
                new = best * (1 - x / 100)
            now = np.fmax(now, new)
    b = np.r_[0, np.cumsum(bad)]
    ok = np.isfinite(atr[t]) & (atr[t] > 0) & (ent > 0) & (stop > 0) & (b[out + 1] - b[t] == 0)
    ret[t], end[t] = np.where(ok, px / np.where(ent > 0, ent, 1) - 1, np.nan), out
    return ret, end


def picks(fire, ret, end):
    got, nxt = [], 0
    for t in fire:
        if t >= nxt and ret[t] == ret[t]:
            got.append(t)
            nxt = end[t] + 1
    return np.asarray(got, int)


def add(acc, r, held):
    if len(r):
        for i, x in enumerate((r[r > 0].sum(), -r[r < 0].sum(), len(r), (r > 0).sum(), held.sum(), r.sum())):
            acc[i] += float(x)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--part", default="0/1")
    ap.add_argument("--risk", type=float, default=218.23)
    ap.add_argument("--usable", type=float, default=21823.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--join", nargs="*")
    ap.add_argument("--exits", action="store_true")
    ap.add_argument("--keep")
    a = ap.parse_args(argv)
    tot = {}
    if a.join:
        for f in a.join:
            for key, parts in json.load(open(f)).items():
                x = tot.setdefault(key, {p: [0.0] * 6 for p in PARTS})
                for p in PARTS:
                    x[p] = [u + v for u, v in zip(x[p], parts[p])]
        json.dump(tot, open(a.out, "w"))
        return tot
    import main as bot
    SR, i0, n0 = T.K.R.SR, *map(int, a.part.split("/"))
    syms = sorted(s for s in bot.NSE_FULL_UNIVERSE if s not in bot.ETF_SYMBOLS)[i0::n0]
    syms = syms[:a.limit] if a.limit else syms
    split, cells = np.datetime64(T.K.R.SPLIT["1d"]), T.cells()
    pairs = [(k, ex) for k in KS[:3] for ex in EXITS] if a.exits else [(k, "fixed") for k in KS]
    if a.keep:
        ok = {x.rsplit("|", 1)[0] for x, v in json.load(open(a.keep)).items()
              if float(x.split("|")[2]) <= 2.5 and v["fit"][2] >= 100 and v["fit"][0] >= 0.95 * v["fit"][1]}
        cells = [x for x in cells if f"{x[0]}__{x[1]}|{x[2]}" in ok]
        print(len(cells), "rules kept", flush=True)
    for s, df, bad in SR.frames(bot, "1d", syms, None, None, None):
        o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
        atr, late = T.K.P.atr_arr(h, l, c), df.index.tz_localize(None).to_numpy() >= split if df.index.tz else df.index.to_numpy() >= split
        grid, sigs = {}, T.K.signals(df)
        for hold in {x[2] for x in cells}:
            for k, ex in pairs:
                ret, end = outcomes(o, h, l, c, atr, np.asarray(bad, bool), hold, k, ex)
                ent = np.r_[o[1:], np.nan]
                with np.errstate(all="ignore"):
                    qty = np.nan_to_num(np.floor(np.minimum(a.risk / (k * atr), a.usable / ent)), posinf=0)
                    val = np.nan_to_num(qty * ent)
                grid[hold, k, ex] = ret, end, val
        near = {}
        for fam, var, hold, key in cells:
            x, _, y = key.partition("&")
            if x not in sigs or (y and y not in sigs):
                continue
            m = sigs[x][0]
            if y:
                if y not in near:
                    near[y] = T.K.C.near(sigs[y][0])
                m = m & near[y]
            fire = np.flatnonzero(m)
            if not len(fire):
                continue
            for k, ex in pairs:
                ret, end, val = grid[hold, k, ex]
                g = picks(fire, ret, end)
                if not len(g):
                    continue
                acc = tot.setdefault(f"{fam}__{var}|{hold}|{k}" + (f"|{ex}" if a.exits else ""), {p: [0.0] * 6 for p in PARTS})
                r, held, lt = ret[g] - COST, end[g] - g, late[g]
                cross = ~lt & late[np.minimum(end[g], len(late) - 1)]
                add(acc["all"], r, held), add(acc["is"], r[~lt & ~cross], held[~lt & ~cross]), add(acc["oos"], r[lt], held[lt])
                f = val[g] >= MIN
                rf = ret[g][f] - COST - DP / val[g][f]
                lf, cf = lt[f], cross[f]
                add(acc["fit"], rf, held[f]), add(acc["fit_is"], rf[~lf & ~cf], held[f][~lf & ~cf]), add(acc["fit_oos"], rf[lf], held[f][lf])
        T.K._SIG.clear()
    json.dump(tot, open(a.out, "w"))
    return tot


if __name__ == "__main__":
    main()
