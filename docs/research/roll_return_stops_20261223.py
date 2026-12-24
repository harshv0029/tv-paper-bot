"""B-2151, second step: buy the stock futures with the highest roll return on the first session of each month, with the bot's own stops and
exits (55 pairs), against buying every stock future that day. fut.pkl = futures_series_20261223.build(min_days=30), so newly listed
futures count as they do live. usage: python3 docs/research/roll_return_stops_20261223.py fut.pkl out.json"""
import json
import os
import pickle
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "scripts"), os.path.join(os.getcwd(), "docs", "research")]
import futures_ideas_20261223 as F  # noqa: E402
import idea_replay as I  # noqa: E402
import store_replay as R  # noqa: E402


def main(pkl, out):
    fut = {s: g for s, g in pickle.load(open(pkl, "rb")).items() if s not in F.INDEX}
    b, xs = F.joined(fut)
    G = pd.DataFrame({x.sym: pd.Series((np.log(x.g.s1 / x.g.s2) * 365 / (x.g.e2 - x.g.e1).dt.days).to_numpy(), x.g.date) for x in xs}).sort_index()
    G = G.where(G.abs() < 1)
    first = pd.Series(G.index, G.index).groupby(G.index.to_period("M")).first()
    sigs = {}
    for name, z in (("f1day", G), ("f3day", G.rolling(3, min_periods=2).median())):
        r = z.rank(axis=1, ascending=False)
        for n in (5, 10, 20):
            m = (r <= n).loc[first]
            for x in xs:
                d = m.index[m[x.sym]]
                i = np.flatnonzero(x.g.date.isin(d))
                i = i[i < x.n - 2]
                if len(i):
                    sigs.setdefault(("rollreturn", "highest", f"{name}_n{n}"), []).append((x.base + i, np.ones(len(i), int)))
    for x in xs:
        i = np.flatnonzero(x.g.date.isin(first))
        i = i[i < x.n - 2]
        sigs.setdefault(("rollreturn", "control", "fall"), []).append((x.base + i, np.ones(len(i), int)))
    res = {str(c): R.summary(I.score_all(b, sigs, "1d", 20, cost=c, say=lambda *a, **k: None), "1d") for c in (0.10, 0.35)}
    json.dump({"runs": res}, open(out, "w"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
