"""B-2245: the daily pattern rules that are wired live (docs/pattern_live_cells.json, most of them with a 6 ATR stop the account cannot
size), each with every stop and exit of the bot: same signal, one position a stock, next open, 0.8% cost, the 250 stocks the bot scans.
`fit` in the result = only trades whose stop is close enough for the account to buy at least Rs 4,720. RESEARCH ONLY.
usage: python3 scripts/pattern_tight_stop_replay.py --universe live --out r.json [--part 0/4] [--grid base]"""
import json
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import combo_stop_replay as K  # noqa: E402

PART = [0, 1]


def cells():
    """(family, variant, hold, rule key) of every wired long rule on shares, once per rule and hold."""
    seen = {}
    for tag, key, hold, _atr, *_ in json.load(open(os.path.join(ROOT, "docs", "pattern_live_cells.json")))["cells"]:
        if "_etf__" not in tag:
            seen.setdefault((key.replace("__", "_"), int(hold)), tag.split("__")[:2])
    return [(f, v, h, k) for (k, h), (f, v) in sorted(seen.items())]


def rule(key):
    def f(df):
        s = K.signals(df)
        a, _, b = key.partition("&")
        zero = np.zeros(len(df), bool)
        if a not in s or (b and b not in s):
            return {"long": zero, "short": zero}
        return {"long": s[a][0] & K.C.near(s[b][0]) if b else s[a][0], "short": zero}
    return f


def rules(_tf):
    for i, (fam, var, hold, key) in enumerate(cells()):
        if i % PART[1] == PART[0]:
            yield fam, var, {}, hold, rule(key)


if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--part" in argv:
        i = argv.index("--part")
        PART[:] = [int(x) for x in argv[i + 1].split("/")]
        del argv[i:i + 2]
    K.R.rules = rules
    K.R.main(["--tf", "1d", *argv])
