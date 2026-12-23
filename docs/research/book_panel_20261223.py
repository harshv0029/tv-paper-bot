"""Rules that compare stocks with each other, daily candles, full NSE file since 2016, scored with the bot's own stops and exits at 0.8% cost.
B-2142 groupwash  (O'Neil): the strongest one or two stocks of an industry fall 5% or 8% in a day; the members that have not fallen yet are
                  sold (mirror: leaders jump, members that have not moved are bought). failrally: 10 days on, the leader is back, the peer is not
B-2154 rankscore  (Chan): every 5 days rank stocks on 12-month momentum, 5-day return, distance from the 52-week high and volume surge; signs
                  of the four come from 2016-2021 only; top tenth bought, bottom tenth sold; each factor alone as the control
B-2162 crashsector (Patterson): NIFTY 15% or more under its 1-year high, then back above its 20-day mean: buy the members of the three
                  industries that fell most (control: the three that fell least)
usage: python3 docs/research/book_panel_20261223.py out.json"""
import json
import os
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts")]
import idea_replay as I  # noqa: E402
import market_history as mh  # noqa: E402
import store_replay as R  # noqa: E402


def main(out):
    import main as bot
    a = SimpleNamespace(universe="full", shard="0/1", limit=0, tf="1d", start="2016-01-01", end="2026-12-21", ideas="", oos_from="2022-01-01")
    xs = []
    b, names = I.table(bot, a, xs.append)
    C, V = (pd.DataFrame({x.sym: pd.Series(getattr(x, k), x.index) for x in xs}).sort_index() for k in "cv")
    H = pd.DataFrame({x.sym: pd.Series(x.h, x.index) for x in xs}).sort_index()
    ind = {s: v["industry"] for s, v in json.load(open("docs/sector_map.json"))["map"].items() if s in C}
    groups = {}
    for s, g in ind.items():
        groups.setdefault(g, []).append(s)
    groups = {g: v for g, v in groups.items() if len(v) >= 5}
    cr = (C * V).rolling(20).mean() / 1e7
    r = C.pct_change(fill_method=None)
    r = r.where(r.abs() < 0.4)
    S = {}

    def put(key, frame, way):
        S.setdefault(key, []).append((frame.fillna(False).astype(bool), way))

    mom = C / C.shift(126) - 1
    r5 = C / C.shift(5) - 1
    for lead in (1, 2):
        for x in (0.05, 0.08):
            down, up, fr = (pd.DataFrame(False, C.index, C.columns) for _ in range(3))
            for g, mem in groups.items():
                m = mom[mem].where(cr[mem] >= 1)
                rank = m.rank(axis=1, ascending=False).shift(1)
                L = rank <= lead
                hit = ((r[mem] <= -x) & L).rolling(3).max().sum(axis=1) >= lead
                jump = ((r[mem] >= x) & L).rolling(3).max().sum(axis=1) >= lead
                new = hit & ~hit.shift(1, fill_value=False)
                newj = jump & ~jump.shift(1, fill_value=False)
                peer = ~L & (cr[mem] >= 1)
                down[mem] = (peer & (r5[mem] > -0.02)).mul(new, axis=0)
                up[mem] = (peer & (r5[mem] < 0.02)).mul(newj, axis=0)
                back = (r[mem].where(L.shift(10, fill_value=False)).mean(axis=1) * 0 + (C[mem] / C[mem].shift(10) - 1).where(L.shift(10, fill_value=False)).mean(axis=1)) >= x
                fr[mem] = (peer & (C[mem] / C[mem].shift(10) - 1 < 0)).mul(back & new.shift(10, fill_value=False), axis=0)
            p = f"l{lead}_x{int(x * 100)}"
            put(("groupwash", "peers", p), down, -1)
            put(("groupwash", "peers", p), up, 1)
            put(("groupwash", "failrally", p), fr, -1)

    liquid = cr >= 1
    F = {"mom": C.shift(21) / C.shift(252) - 1, "rev": r5, "high": C / H.rolling(252).max(), "vol": V.rolling(5).mean() / V.rolling(50).mean()}
    F = {k: v.where(liquid).rank(axis=1, pct=True) - 0.5 for k, v in F.items()}
    fwd = (C.shift(-21) / C.shift(-1) - 1).where(liquid)
    fr_ = fwd.rank(axis=1, pct=True) - 0.5
    train = C.index < "2022-01-01"
    sign = {k: float(np.sign((v[train] * fr_[train]).mean(axis=1).mean())) for k, v in F.items()}
    every5 = pd.Series(np.arange(len(C)) % 5 == 0, C.index)
    score = sum(sign[k] * v for k, v in F.items())
    for name, z in (("all4", score), *((k, sign[k] * v) for k, v in F.items())):
        q = z.rank(axis=1, pct=True)
        put(("rankscore", "decile", f"f{name}"), (q >= 0.9).mul(every5, axis=0), 1)
        put(("rankscore", "decile", f"f{name}"), (q <= 0.1).mul(every5, axis=0), -1)

    nif = mh.load("idx1d", ["^NSEI"]).set_index("ts").c.reindex(C.index).ffill()
    deep = (nif / nif.rolling(250, min_periods=100).max() - 1 <= -0.15).rolling(60, min_periods=1).max() > 0
    over = nif > nif.rolling(20).mean()
    floor = deep & over & ~over.shift(1, fill_value=False)
    gi = pd.DataFrame({g: (1 + r[m].mean(axis=1).fillna(0)).cumprod() for g, m in groups.items()})
    fall = gi / gi.rolling(250, min_periods=100).max() - 1
    worst, best = (pd.DataFrame(False, C.index, C.columns) for _ in range(2))
    days = list(C.index[floor])
    for d in days:
        o = fall.loc[d].sort_values()
        for t, gs in ((worst, o.index[:3]), (best, o.index[-3:])):
            t.loc[d, [s for g in gs for s in groups[g] if cr.at[d, s] >= 1]] = True
    put(("crashsector", "floor", "fworst3"), worst, 1)
    put(("crashsector", "floor", "fbest3"), best, 1)

    sigs = {}
    base = {x.sym: x for x in xs}
    for key, parts in S.items():
        for f, way in parts:
            for s in f.columns[f.any()]:
                x = base[s]
                i = np.flatnonzero(f[s].reindex(x.index).to_numpy())
                i = i[i < x.n - 2]
                if len(i):
                    sigs.setdefault(key, []).append((x.base + i, np.full(len(i), way)))
    rows = []
    for hold, fams in ((10, ("groupwash",)), (20, ("rankscore",)), (60, ("crashsector",))):
        rows += R.summary(I.score_all(b, {k: v for k, v in sigs.items() if k[0] in fams}, "1d", hold), "1d")
    meta = {"set": "panel", "tf": "1d", "universe": "full", "cost": 0.8, "start": a.start, "end": a.end, "oos_from": a.oos_from, "max_stop_pct": 4.6,
            "stocks_with_data": len(names), "factor_signs": sign, "crash_floor_days": [str(d)[:10] for d in days]}
    json.dump({"meta": meta, "rows": rows}, open(out, "w"))
    print(meta)


if __name__ == "__main__":
    main(sys.argv[1])
