"""B-2299: how often waiting was right for NIFTY. All days since 2008 on which neither daily rule (market_day.events_daily) was due; a blind buy or sell at
the open, out at the close, 0.05% cost. Hold score = 100 less the better side's share of winning days."""
import sys

sys.path.insert(0, ".")
import market_day as M  # noqa: E402
import market_history as mh  # noqa: E402

d = mh.load("idx1d", ["^NSEI", "^INDIAVIX"], start="2008-01-01")
d = d.assign(day=d.ts.astype(str).str[:10])
n, v = (d[d.sym.astype(str) == s].drop_duplicates("day", keep="last").set_index("day") for s in ("^NSEI", "^INDIAVIX"))
days = [x for x in n.index if x in v.index]
res = {"all": [0, 0, 0], "2024 on": [0, 0, 0]}
for i in range(4, len(days)):
    w = days[i - 4:i]
    if M.events_daily(n.c[w].tolist(), v.c[w].tolist()) & {"both_up3", "vix_drop"} or not n.o[days[i]] > 0:
        continue
    mv = 100 * (n.c[days[i]] / n.o[days[i]] - 1)
    for k in ["all"] + (["2024 on"] if days[i] >= "2024" else []):
        r = res[k]
        r[0] += 1
        r[1] += mv > .05
        r[2] += mv < -.05
for k, (t, b, s) in res.items():
    print(k, "days", t, "blind buy won", round(100 * b / t, 1), "blind sell won", round(100 * s / t, 1), "hold score", round(100 - 100 * max(b, s) / t, 1))
