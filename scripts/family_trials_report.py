"""B-1890 part (1), REPORT ONLY (never read by any entry, sizing or ranking code): per strategy family, how many variants
were tried, the best PFnet, and the deflated Sharpe ratio (AFML Eq 52-53; Bailey & Lopez de Prado 2014).
The deflated Sharpe ratio needs, for the best variant, the mean, standard deviation, skew and kurtosis of its per-trade
returns, and the variance of the Sharpe ratio over the family's variants. A variant that lacks them is counted as
missing and the family's DSR is left blank with the reason; it is never estimated from PFnet and win rate.
A backtest makes a variant usable by storing on Metrics: ret_mean_pct, ret_std_pct, ret_skew, ret_kurt (kurtosis with
normal = 3), over the same trades as n_trades.
Usage: python3 scripts/family_trials_report.py [--csv FILE] [--top N]"""
import argparse
import collections
import csv
import math
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

_N = statistics.NormalDist()
EULER_GAMMA = 0.5772156649015329
NEEDED = ("ret_mean_pct", "ret_std_pct", "ret_skew", "ret_kurt")
MIN_TRADES = 30  # B-1890 (6): nothing is ranked on fewer than 30 trades
COLS = ["family", "variants_tried", "with_metrics", "distinct_results", "pfnet_gt_1", "best_pfnet", "best_n", "best_tag",
        "dsr", "dsr_status"]


def expected_max_sharpe(var_sr: float, n_trials: int) -> float:
    """Eq 53: SR*, the best per-trade Sharpe ratio expected from n_trials worthless variants."""
    if n_trials < 2:
        return 0.0
    return math.sqrt(var_sr) * ((1 - EULER_GAMMA) * _N.inv_cdf(1 - 1 / n_trials)
                                + EULER_GAMMA * _N.inv_cdf(1 - 1 / (n_trials * math.e)))


def deflated_sharpe(sr: float, n_obs: int, skew: float, kurt: float, var_sr: float, n_trials: int):
    """Eq 52 at SR* of Eq 53: probability that the true Sharpe ratio is above what luck alone gives. None = undefined."""
    den = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if n_obs < 2 or den <= 0:
        return None
    return _N.cdf((sr - expected_max_sharpe(var_sr, n_trials)) * math.sqrt(n_obs - 1) / math.sqrt(den))


def _stats(m):
    v = [getattr(m, k, None) for k in NEEDED]
    return None if any(x is None or not math.isfinite(x) for x in v) or v[1] <= 0 else v


def report(registry) -> list:
    fams = collections.defaultdict(list)
    for s in registry:
        p = s.name.split("__")
        fams[p[0] if len(p) >= 6 else "(legacy) " + s.name].append(s)
    out = []
    for fam, rows in fams.items():
        ok = [s for s in rows if s.metrics is not None and s.metrics.pfnet is not None]
        ranked = [s for s in ok if (s.metrics.n_trades or 0) >= MIN_TRADES]
        best = max(ranked, key=lambda s: (s.metrics.pfnet, s.name), default=None)
        dsr = None
        lacking = sum(_stats(s.metrics) is None for s in ranked)
        if best is None:
            status = f"no variant with {MIN_TRADES}+ trades"
        elif lacking:
            status = f"not computable: {lacking} of {len(ranked)} variants lack {', '.join(NEEDED)}"
        elif len(ranked) < 2:
            status = "not computable: one variant only, no variance across trials"
        else:
            srs = [_stats(s.metrics)[0] / _stats(s.metrics)[1] for s in ranked]
            mean, std, skew, kurt = _stats(best.metrics)
            dsr = deflated_sharpe(mean / std, best.metrics.n_trades, skew, kurt, statistics.variance(srs), len(rows))
            status = "ok" if dsr is not None else "undefined for these skew / kurtosis values"
        out.append({"family": fam, "variants_tried": len(rows), "with_metrics": len(ok),
                    "distinct_results": len({(s.metrics.pfnet, s.metrics.n_trades) for s in ok}),
                    "pfnet_gt_1": sum(s.metrics.pfnet > 1.0 for s in ok),
                    "best_pfnet": None if best is None else round(best.metrics.pfnet, 3),
                    "best_n": None if best is None else best.metrics.n_trades,
                    "best_tag": None if best is None else best.name,
                    "dsr": None if dsr is None else round(dsr, 4), "dsr_status": status})
    return sorted(out, key=lambda r: (-r["variants_tried"], r["family"]))


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("--csv")
    a.add_argument("--top", type=int, default=25)
    a = a.parse_args(argv)
    import strategy_registry as sr
    rows = report(sr.REGISTRY)
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, COLS)
            w.writeheader()
            w.writerows(rows)
    print(f"{len(rows)} families, {sum(r['variants_tried'] for r in rows)} variants tried; deflated Sharpe ratio available for "
          f"{sum(r['dsr'] is not None for r in rows)} families")
    print("Report only. variants_tried counts registered tags; the number of truly independent trials is not known.")
    for r in rows[:a.top]:
        print(f"{r['family'][:28]:28} tried {r['variants_tried']:6} above1 {r['pfnet_gt_1']:6} best {r['best_pfnet']} "
              f"(n {r['best_n']}) dsr {r['dsr'] if r['dsr'] is not None else '-'}")
    why = collections.Counter(r["dsr_status"].split(":")[0] for r in rows)
    print("DSR status:", dict(why), "| missing fields:", ", ".join(NEEDED))


if __name__ == "__main__":
    main()
