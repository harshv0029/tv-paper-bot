"""B-1522: what to do when an option premium is already under the place where its trailing stop should go (B-1459)?
market = sell at once at the market price (the live rule); keep = leave the older, lower stop resting.
Stored 5-minute option candles of our own feed (docs/backtest_data/fo_option_candles, main.py's table, own ~11 days). The stop is looked at
once per finished 5-minute bar, like the live 5-minute pass: 3% under the entry, 1% under the highest price once 1% up.
Both arms get the same entries, so the paired difference is the effect of the rule alone. Entries: every `--every` bars, long only (the
bot only buys options), out at 15:10 IST (MCX legs are not in this data). Only live stretches count: bars with 3+ ticks, next to each
other, no jump over 30% between two bars (a contract that has not traded shows an old price). Research only.
Usage: python3 scripts/option_trail_breach_replay.py [--out F]"""
import argparse
import glob
import gzip
import json
import os
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INIT, ARM, TRAIL, COST = 0.03, 0.01, 0.01, 0.008
INDEX = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX", "NIFTYNXT50")


def trade(bars, i, rule, init=INIT, arm=ARM, trail=TRAIL):
    """(gross return, index of the exit bar, the rule was needed) of one long bought at the open of bar i; bars = [(o, h, l, c)]."""
    e = bars[i][0]
    stop, peak, needed = e * (1 - init), e, False
    for j in range(i, len(bars)):
        o, h, lo, c = bars[j]
        if lo <= stop:
            return min(o, stop) / e - 1, j, needed
        peak = max(peak, h)
        want = max(stop, peak * (1 - trail)) if peak >= e * (1 + arm) else stop
        if want > stop and c <= want:  # the stop cannot rest at or above the price
            needed = True
            if rule == "market":
                return c / e - 1, j, True
        else:
            stop = want
    return bars[-1][3] / e - 1, len(bars) - 1, needed


def stats(r):
    up, down = sum(x for x in r if x > 0), -sum(x for x in r if x < 0)
    return {"n": len(r), "pfnet": round(up / down, 4) if down else None, "avg_net_pct": round(100 * sum(r) / len(r), 4) if r else None}


def stretches(rows):
    """Live stretches of one contract's sorted (ts, o, h, l, c, ticks) bars; the first bar of each is dropped (its open can be old)."""
    out, cur = [], []
    for r in rows:
        if cur and (r[0] - cur[-1][0] > 300 or r[5] < 3 or not 0.7 <= r[1] / cur[-1][4] <= 1.4):
            out.append(cur)
            cur = []
        if r[5] >= 3:
            cur.append(r)
    return [[x[1:5] for x in c[1:]] for c in out + [cur] if len(c) > 3]


def run(files, every=6, last_min=15 * 60 + 10):
    out, days = defaultdict(lambda: {"market": [], "keep": [], "needed": 0, "bars": {"market": 0, "keep": 0}}), defaultdict(list)
    for f in files:
        d = json.loads(gzip.open(f).read())
        by = defaultdict(list)
        for r in d["rows"]:
            m = int((float(r["bucket_start_ts"]) + 19800) % 86400 // 60)
            if 555 <= m < last_min and min(r["open"], r["high"], r["low"], r["close"]) > 0:
                by[(str(r["underlying"]).upper(), r["instrument_token"])].append((float(r["bucket_start_ts"]), r["open"], r["high"], r["low"], r["close"], r.get("tick_count") or 0))
        for (und, _t), rows in by.items():
            rows.sort()
            grp = "index" if und in INDEX else "stock"
            for bars, i in [(b, i) for b in stretches(rows) for i in range(0, len(b) - 1, every)]:
                if bars[i][0] < 5:  # under Rs 5 one price step is over 1%
                    continue
                res = {k: trade(bars, i, k) for k in ("market", "keep")}
                g = out[grp]
                g["needed"] += res["market"][2]
                for k, (x, j, _n) in res.items():
                    g[k].append(x - COST)
                    g["bars"][k] += j - i + 1
                if res["market"][2]:
                    days[(grp, d["day"])].append(res["market"][0] - res["keep"][0])
    rep = {}
    for grp, g in out.items():
        n = len(g["market"])
        rep[grp] = {"market": stats(g["market"]), "keep": stats(g["keep"]), "trades_where_the_rule_acted": g["needed"],
                    "avg_bars": {k: round(v / n, 2) for k, v in g["bars"].items()},
                    "market_minus_keep_pct_when_it_acted": round(100 * sum(a - b for a, b in zip(g["market"], g["keep"])) / max(g["needed"], 1), 4),
                    "by_day_pct": {d: [len(v), round(100 * sum(v) / len(v), 3)] for (gg, d), v in sorted(days.items()) if gg == grp}}
    return rep


def main_cli(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=int, default=6)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    rep = run(sorted(glob.glob(os.path.join(ROOT, "docs", "backtest_data", "fo_option_candles", "*.json.gz"))), a.every)
    if a.out:
        json.dump(rep, open(a.out, "w"), indent=1)
    print(json.dumps(rep, indent=1))
    return rep


if __name__ == "__main__":
    main_cli()
