"""B-2190 step 1c: the 107 pair rules of scripts/combo_lab.py that were above 1.00 without any stop, tested with one ("SL is must have", user
2026-12-23): same signal (rule A today, rule B within the last candles), all stops and exits of the bot (ATR 0.5 / 1 / 1.5 / 2.5 / 4 x 11
exits), one position a stock, next open, full NSE list, 0.8% cost. RESEARCH ONLY. The tag gets "_mr" like every replay with the bot's exits.
usage: python3 scripts/combo_stop_replay.py --out r.json [--limit 50]     (other options: scripts/b1599_port_replay.py)"""
import os
import re
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
os.environ.setdefault("UNI", "n200")   # pattern_lab reads it at import; the stocks come from store_replay
import b1599_port_replay as R  # noqa: E402
import combo_lab as C  # noqa: E402
import pattern_lab as P  # noqa: E402

LIST = os.path.join(ROOT, "docs", "backtest_data", "combo_stop_rules_20261224.txt")
_SIG = {}


def signals(df):
    """Long and short masks of every base rule for this stock, worked out once."""
    if id(df) not in _SIG:
        _SIG[id(df)] = (df, {a.replace("__", "_"): (np.asarray(v[0], bool), np.asarray(v[1], bool)) for a, v in P.all_signals(df).items()})
    return _SIG[id(df)][1]


def pair(var, sigs):
    var = re.sub(r"_pool$", "", var)
    for cut in [m.start() for m in re.finditer("_x_", var)]:
        a, b = var[:cut], var[cut + 3:]
        if a in sigs and b in sigs:
            return a, b
    raise KeyError(var)


def rule(var):
    def f(df):
        s = signals(df)
        a, b = pair(var, s)
        return {"long": s[a][0] & C.near(s[b][0]), "short": np.zeros(len(df), bool)}
    return f


def rules(tf):
    for tag in open(LIST).read().split():
        _f, var, _d, _tf, p, _v = tag.split("__")
        yield "combo", var, {}, int(p.split("_h")[1]), rule(var)


if __name__ == "__main__":
    R.rules = rules
    R.main(["--tf", "1d", *sys.argv[1:]])
