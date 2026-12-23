"""Market-level book rules that had no harness, on the stored daily bars (run_on_store.py build 1d idx1d first). 0.8% cost.
 B-510 full-universe advance/decline line, up/down volume, big movers   B-511 three-leg bear market   B-513 equal-weight against
 cap-weight, midcap and Nifty 500 divergence   B-514 defensive rotation   -> NIFTY trades: next open, stop 2 or 4 x ATR14, exit
 after 10/20/60 days, long and short, one at a time.
 B-627 laggards of an industry whose peer breaks out, against the same laggards without a peer breakout (control).
 B-503 held book of 20 stocks, quarterly: sell the worst performers of the last 63 days, against keep, sell the best, sell at random.
Universe = stocks listed today (survivorship bias helps every long). python3 docs/research/oneil_market_ideas_20261223.py OUT.json"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import run_on_store as ros  # noqa: E402

COST = .008
OUT = {}


def pf(r):
    r = np.asarray(r, float)
    lo = -r[r < 0].sum()
    return round(float(r[r > 0].sum() / lo), 3) if lo > 0 else None


def atr(o, h, l, c, n=14):
    pc = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - pc), np.abs(l - pc)))
    return pd.Series(tr).rolling(n, min_periods=n).mean().to_numpy()


def trade(sig, o, h, l, c, a, d, k, H):
    out, free, n = [], 0, len(c)
    for s in np.flatnonzero(sig):
        if s < free or s + H >= n or not a[s] > 0 or not o[s + 1] > 0 or not np.isfinite(c[s + 1:s + H + 1]).all():
            continue
        p, x, j = o[s + 1], None, s + 1
        stop = p - d * k * a[s]
        for j in range(s + 1, s + H + 1):
            if d * ((l[j] if d > 0 else h[j]) - stop) <= 0:
                x = stop if j == s + 1 else (min(o[j], stop) if d > 0 else max(o[j], stop))
                break
        x = c[j] if x is None else x
        free = j
        out.append((s, d * (x - p) / p - COST))
    return out


def record(tag, trades, years):
    if not trades:
        return
    r = [x[1] for x in trades]
    y = {}
    for s, v in trades:
        y.setdefault(int(years[s]), []).append(v)
    OUT[tag] = {"n": len(r), "pfnet": pf(r), "pfgross": pf(np.array(r) + COST), "win_pct": round(100 * float(np.mean(np.array(r) > 0)), 1),
                "avg_net_pct": round(100 * float(np.mean(r)), 3), "by_year": {k: [len(v), pf(v)] for k, v in sorted(y.items())}}


# ------------------------------------------------------------------ panels
syms = [s for s in json.load(open(os.path.join(ros.BARS, "1d.json"))) if s.endswith(".NS")]
fr = {}
for s in syms:
    d = ros.bars(s, "1d", True)
    if d is None or len(d) < 260:
        continue
    d = d[~d.index.duplicated()]
    m = d["Close"].pct_change().abs()
    d = d[(d[["Open", "High", "Low", "Close"]] > 0).all(axis=1) & ~(m > .4)]
    fr[s] = d
nf = ros.bars("^NSEI", "idx1d")
days = nf.index[nf.index >= "2016-01-01"]
P = {k: pd.DataFrame({s: d[k] for s, d in fr.items()}).reindex(days) for k in ("Open", "High", "Low", "Close", "Volume")}
C, V = P["Close"], P["Volume"]
ret = C.pct_change(fill_method=None)
liq = (C * V).rolling(20, min_periods=15).median() > 1e7
print("stocks", C.shape[1], "days", C.shape[0], flush=True)

# ------------------------------------------------------------------ index rules
ix = nf.reindex(days)
O, H, L, K = (ix[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
A = atr(O, H, L, K)
Y = days.year.to_numpy()
k = pd.Series(K, index=days)
hi60, lo60 = k >= k.rolling(60).max(), k <= k.rolling(60).min()
adv, dec = (ret > 0).sum(axis=1), (ret < 0).sum(axis=1)
adl = (adv - dec).cumsum()
upv, dnv = (C * V).where(ret > 0).sum(axis=1), (C * V).where(ret < 0).sum(axis=1)
uv10 = upv.rolling(10).sum() / dnv.rolling(10).sum()
big = ((ret > .05).sum(axis=1) - (ret < -.05).sum(axis=1)) / (adv + dec)
ew = (1 + ret.where(liq.shift(1)).clip(-.2, .2).mean(axis=1).fillna(0)).cumprod()


def idx(name):
    x = ros.bars(name, "idx1d")["Close"]
    return x[~x.index.duplicated()].reindex(days).ffill()


R = {}  # name -> (long signal, short signal)
yes = pd.Series(True, index=days)
R["ad_line_diverge"] = (lo60 & (adl > adl.rolling(60).min()), hi60 & (adl < adl.rolling(60).max()))
R["ad_line_confirm"] = (hi60 & (adl >= adl.rolling(60).max()), lo60 & (adl <= adl.rolling(60).min()))
for z in (1.5, 2.0):
    R[f"updown_vol10_{z}"] = (uv10 > z, uv10 < 1 / z)
    R[f"updown_vol10_{z}_fade"] = (uv10 < 1 / z, uv10 > z)
b10 = big.rolling(10).mean()
R["big_movers10"] = (b10 > b10.rolling(250).quantile(.9), b10 < b10.rolling(250).quantile(.1))
R["big_movers10_fade"] = (R["big_movers10"][1], R["big_movers10"][0])
for nm, x in (("equalweight", ew), ("midcap50", idx("^NSEMDCP50")), ("nifty500", idx("^CRSLDX"))):
    rs = (x / k).pct_change(60)
    for z in ((.02, .04) if nm != "nifty500" else (.005, .01)):
        R[f"{nm}_diverge_{z}"] = (lo60 & (rs > z), hi60 & (rs < -z))
        R[f"{nm}_follow_{z}"] = (hi60 & (rs > z), lo60 & (rs < -z))
defn = pd.concat([idx("^CNXFMCG") / k, idx("^CNXPHARMA") / k, idx("^CNXENERGY") / k, idx("GC=F") * idx("INR=X") / k], axis=1).pct_change(60)
for z in (.03, .05):
    lead, lag = (defn > z).sum(axis=1) >= 3, (defn < -z).sum(axis=1) >= 3
    R[f"defensive_lead_{z}"] = (lag, lead)
    R[f"defensive_lead_{z}_after2y30pct"] = (lag & (k.pct_change(500) < .3), lead & (k.pct_change(500) > .3))
    R[f"defensive_lead_{z}_near_high"] = (lag & (k < .9 * k.rolling(250).max()), lead & (k > .97 * k.rolling(60).max()))
R["always_control"] = (yes, yes)  # what any day gives
for nm, (lg, sh) in R.items():
    for dn, sg, d in (("long", lg, 1), ("short", sh, -1)):
        e = np.asarray(sg.fillna(False), bool)
        e = e & ~np.r_[False, e[:-1]] if nm != "always_control" else e
        for kk in (2, 4):
            for hh in (10, 20, 60):
                record(f"mkt__{nm.replace('.', 'd')}__{dn}__1d__atr{kk}_h{hh}__v1", trade(e, O, H, L, K, A, d, kk, hh), Y)

# B-511: NIFTY since 2007. Bear = 10% under the high; a leg = a new low after a rally of 5% or more; a new high ends it.
f = nf[~nf.index.duplicated()]
o2, h2, l2, c2 = (f[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
a2, y2 = atr(o2, h2, l2, c2), f.index.year.to_numpy()
for rally in (.05, .08):
    sh, lg = np.zeros((4, len(c2)), bool), np.zeros(len(c2), bool)
    top, low, leg, up, bear, peak = c2[0], None, 0, False, False, None
    legs = []
    for t in range(1, len(c2)):
        if c2[t] > top:
            if bear:
                legs.append((str(f.index[t].date()), leg))
            top, bear, leg, up = c2[t], False, 0, False
            continue
        if not bear and c2[t] <= .9 * top:
            bear, leg, low, up = True, 1, c2[t], False
            sh[1, t] = True
        elif bear:
            if not up and c2[t] >= low * (1 + rally):
                up = True
                if leg >= 3:
                    lg[t] = True
            if c2[t] < low:
                if up:
                    leg += 1
                    if leg <= 3:
                        sh[leg, t] = True
                    up = False
                low = c2[t]
    OUT[f"legs_rally{rally}"] = {"finished_bears": legs}
    for kk in (2, 4):
        for hh in (20, 60, 120):
            for g in (1, 2, 3):
                record(f"bearleg__leg{g}__short__1d__atr{kk}_h{hh}_r{int(rally * 100)}__v1", trade(sh[g], o2, h2, l2, c2, a2, -1, kk, hh), y2)
            record(f"bearleg__after3__long__1d__atr{kk}_h{hh}_r{int(rally * 100)}__v1", trade(lg, o2, h2, l2, c2, a2, 1, kk, hh), y2)
print("index rules", len(OUT), flush=True)

# ------------------------------------------------------------------ B-627 related stock catch-up
raw = json.load(open(os.path.join(ROOT, "docs", "sector_map.json")))
mp = next(v for v in raw.values() if isinstance(v, dict) and len(v) > 500)
grp = {}
for s in C.columns:
    i = (mp.get(s) or {}).get("industry")
    if i:
        grp.setdefault(i, []).append(s)
grp = {g: m for g, m in grp.items() if len(m) >= 5}
hi55, lo55 = P["High"].rolling(55).max().shift(1), P["Low"].rolling(55).min().shift(1)
volx = V > 1.5 * V.rolling(20).mean().shift(1)
brk = {1: (C > hi55) & ((C > hi55).shift(1) == False) & volx & liq, -1: (C < lo55) & ((C < lo55).shift(1) == False) & volx & liq}  # noqa: E712
r63 = C.pct_change(63, fill_method=None)
acc = {}
arr = {x: P[x].to_numpy(float) for x in P}
col = {s: i for i, s in enumerate(C.columns)}
for g, m in grp.items():
    j = [col[s] for s in m]
    cor = ret[m].rolling(126, min_periods=100).corr(ret[m].mean(axis=1)).shift(1).to_numpy()
    mid = r63[m].median(axis=1).to_numpy()[:, None]
    for d in (1, -1):
        b = brk[d][m].to_numpy()
        peer = (b.sum(axis=1)[:, None] - b) > 0
        behind = (d * (r63[m].to_numpy() - mid) < 0) & ~b & liq[m].to_numpy() & (cor > .4)
        for nm, sg in (("peerbreak", behind & peer), ("nopeer", behind & ~peer)):
            for n, jj in enumerate(j):
                o, h, l, c = (arr[x][:, jj] for x in ("Open", "High", "Low", "Close"))
                e = sg[:, n]
                if nm == "nopeer":      # control: every tenth day only
                    e = e & (np.arange(len(e)) % 10 == 0)
                at = atr(o, h, l, c)
                for kk in (2, 4):
                    for hh in (5, 10, 20):
                        acc.setdefault((nm, d, kk, hh), []).extend(trade(e, o, h, l, c, at, d, kk, hh))
for (nm, d, kk, hh), t in acc.items():
    record(f"related__{nm}__{'long' if d > 0 else 'short'}__1d__atr{kk}_h{hh}__v1", t, Y)
print("related done", flush=True)

# ------------------------------------------------------------------ B-503 quarterly rotation of a held book
cl, op, lo = (arr[x] for x in ("Close", "Open", "Low"))
r126 = C.pct_change(126, fill_method=None).to_numpy()
q63 = r63.to_numpy()
top250 = (C >= .95 * C.rolling(250, min_periods=200).max()).to_numpy() & (liq & ((C * V).rolling(20).median() > 5e7)).to_numpy()
rng = np.random.default_rng(7)
for policy in ("keep", "sellworst", "sellbest", "sellrandom"):
    for frac in ((0,) if policy == "keep" else (.2, .33, .5)):
        for stop_pct in (.08, .25):
            curves, tr = [], []
            for off in range(0, 63, 9):
                cash, book, eq = 1.0, {}, []
                for t in range(260 + off, len(days) - 1):
                    for s in list(book):
                        q, e0, st = book[s]
                        if np.isfinite(lo[t, s]) and lo[t, s] <= st:
                            x = min(op[t, s], st)
                            cash += q * x * (1 - COST / 2)
                            tr.append((t, x / e0 - 1 - COST))
                            del book[s]
                    px = {s: cl[t, s] if np.isfinite(cl[t, s]) else b[1] for s, b in book.items()}
                    val = cash + sum(b[0] * px[s] for s, b in book.items())
                    eq.append(val)
                    if (t - 260 - off) % 63 == 0 and policy != "keep" and book:
                        held = [s for s in book if np.isfinite(q63[t, s])]
                        n = int(round(frac * len(held)))
                        held = list(rng.permutation(held)) if policy == "sellrandom" else sorted(held, key=lambda s: q63[t, s], reverse=policy == "sellbest")
                        for s in held[:n]:
                            x = op[t + 1, s] if np.isfinite(op[t + 1, s]) else px[s]
                            cash += book[s][0] * x * (1 - COST / 2)
                            tr.append((t, x / book[s][1] - 1 - COST))
                            del book[s]
                    if (t - 260 - off) % 21 == 0 and len(book) < 20:
                        cand = [s for s in np.flatnonzero(top250[t]) if s not in book and np.isfinite(r126[t, s]) and np.isfinite(op[t + 1, s])]
                        for s in sorted(cand, key=lambda s: -r126[t, s])[:20 - len(book)]:
                            amt = min(cash, val / 20)
                            if amt < val / 40:
                                break
                            x = op[t + 1, s]
                            book[s] = (amt * (1 - COST / 2) / x, x, x * (1 - stop_pct))
                            cash -= amt
                tr += [(len(days) - 2, px.get(s, b[1]) / b[1] - 1 - COST) for s, b in book.items()]  # still held: valued at the last close
                curves.append(eq)
            cagr = np.median([(e[-1]) ** (252 / len(e)) - 1 for e in curves])
            dd = np.median([1 - np.min(np.array(e) / np.maximum.accumulate(e)) for e in curves])
            tag = f"rotation__{policy}{str(frac).replace('.', 'd')}__long__1d__book20_pct{int(stop_pct * 100)}__v1"
            record(tag, tr, Y)
            OUT[tag].update(cagr_pct=round(100 * float(cagr), 1), maxdd_pct=round(100 * float(dd), 1), starts=len(curves))
            print(tag, OUT[tag]["n"], OUT[tag]["pfnet"], OUT[tag]["cagr_pct"], OUT[tag]["maxdd_pct"], flush=True)

json.dump({"cost_round_trip": COST, "days": [str(days[0].date()), str(days[-1].date())], "stocks": int(C.shape[1]), "results": OUT},
          open(sys.argv[1], "w"), indent=0)
