"""B-787 / B-1070: why the O'Neil replay through main.py and the research simulator count different trades on some stocks.
Input = the shard file of a CROSSCHECK=1 run of scripts/oneil_replay.py. For each stock / tag pair it reports: compare the entry
signals, ATR and trades of both, name the cause of every signal main.py does not take, and re-run the research simulator on
main.py's signals.
    STORE_BARS=DIR CROSSCHECK=1 python3 scripts/run_on_store.py run oneil_replay.py          -> docs/oneil_replay_s0.json
    STORE_BARS=DIR python3 docs/research/oneil_crosscheck_20261223.py SHARD.json OUT.json"""
import collections
import json
import os
import re
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import main as app  # noqa: E402
import oneil_replay as rp  # noqa: E402
import oneil_research as orx  # noqa: E402
import run_on_store as ros  # noqa: E402
import yfinance  # noqa: E402

yfinance.download = ros.yf_download
notes = json.load(open(sys.argv[1]))["crosscheck_notes"]
pairs = [re.match(r"(\S+) (\S+): research n=(\d+) vs replay n=(\d+)", x).groups() for x in notes]
cfg, live = rp.CFG["1w"], app.ONEIL_CFG["1w"]
data = rp.load_data(sorted({p[1] for p in pairs}), "1w", cfg)
cause, outcome = collections.Counter(), collections.Counter()
for tag, sym, _a, _b in pairs:
    sp, df = rp.parse_tag(tag), data[sym]
    o, h, l, c, v = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close", "Volume"))
    n, rs, side = len(c), np.full(len(c), np.nan), 1 if sp["dir"] == "long" else -1
    sig = np.asarray(orx.entry_signals(o, h, l, c, v, rs, cfg)[(sp["family"], sp["variant"], sp["dir"], sp["chase"], "none")], bool).copy()
    sig[n - 1] = False
    act = np.array([t < n - 1 and bool(app.oneil_signal_at(sp["family"], sp["dir"], "1w", t, o, h, l, c, v, rs, sp["chase"], None)) for t in range(n)])
    first = live["yr"] if sp["family"] == "oneil_newhigh" else max(live["base"], live["smalt"])
    for t in np.flatnonzero(act != sig):
        empty = t >= live["vol"] and not np.mean(v[t - live["vol"]:t]) > 0
        cause["taken only by main.py" if act[t] else "average volume of the look-back is zero" if empty else
              "first bars after the look-back fills" if t <= first else "other"] += 1
    atr = orx.atr_arr(h, l, c)
    outcome["ATR equal" if np.nanmax(np.abs(atr - app.oneil_atr14(h, l, c))) < 1e-9 else "ATR differs"] += 1
    ref = orx.simulate(act, o, h, l, c, atr, sp["hold"], sp["mode"], sp["val"], side, .008, cfg["swing"])
    got = rp.replay_symbol(df, None, sp, .008, 0.0, True)
    outcome["same trades on main.py's signals" if len(ref) == len(got) and all(abs(x[0] - y["net"]) < 1e-9 for x, y in zip(ref, got))
            else "trades still differ"] += 1
res = {"pairs": len(pairs), "signals_that_differ": dict(cause), "per_pair": dict(outcome)}
json.dump(res, open(sys.argv[2], "w"), indent=1)
print(res)
