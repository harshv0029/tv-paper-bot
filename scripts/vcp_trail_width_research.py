#!/usr/bin/env python3
"""B-791: the live Minervini VCP cell (main.py's own entry and exit functions) with a wider trailing stop. The live exit trails 2 x the
ATR at entry under the best close (MINERVINI_ATR_STOP_MULT); this replays the same trades with 2, 3, 4 and 6. Research only: the live
value is changed in this process alone.  python3 scripts/run_on_store.py run vcp_trail_width_research.py --out out.json"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import confidence_threshold_sweep as ct  # noqa: E402

MULTS = (2.0, 3.0, 4.0, 6.0)


def replay(m, frames, spec, mults=MULTS):
    entry, exit_ = getattr(m, spec.entry_fn), getattr(m, spec.exit_fn)
    acc, live = {k: ct.Acc() for k in mults}, m.MINERVINI_ATR_STOP_MULT
    try:
        for sym, df in frames.items():
            memo = {}

            def once(sub):
                if len(sub) not in memo:
                    memo[len(sub)] = entry(sub)
                return memo[len(sub)]
            cfg = m.NSE_STOCK_PARAM_OVERRIDES.get(sym, m.NSE_STOCK_DEFAULT_PARAMS)
            for k in mults:
                m.MINERVINI_ATR_STOP_MULT = k
                res = ct.replay_symbol(sym, df, spec, (0,), cfg["risk_pct"], ct.CAPITAL_INR, ct.DEFAULT_COST_MODEL, once, exit_,
                                       m._trend_confidence, m._moving_average, capital_tranches=m.CAPITAL_TRANCHES)
                for t in res[0]:
                    acc[k].add(t)
    finally:
        m.MINERVINI_ATR_STOP_MULT = live
    return acc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    sys.path.insert(0, ".")
    import main as m
    syms = sorted(m._load_nse_universe_from_file())
    frames = {s: d for s, d in ct.fetch_universe(syms, ct.PERIOD, ct.INTERVAL).items() if len(d) >= 100}
    out = {"universe": len(syms), "fetched": len(frames), "period": ct.PERIOD, "rows": []}
    for key in ("minervini_vcp_long", "minervini_vcp_short"):
        spec = ct.STRATEGIES[key]
        for k, acc in replay(m, frames, spec).items():
            row = {"tag": f"minervini_vcp__livetrail__{spec.direction}__1d__atr{('%g' % k).replace('.', 'd')}__v1",
                   **ct.metrics_from_sums(acc.total),
                   "exits": {r: ct.metrics_from_sums(v) for r, v in acc.by_reason.items()}}
            out["rows"].append(row)
            print(row["tag"], row["n"], row["pf_net"], row["win_rate_pct"], row["avg_held_days"], flush=True)
        json.dump(out, open(a.out, "w"), default=str)


if __name__ == "__main__":
    main()
