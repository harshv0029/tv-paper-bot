"""B-1890 (3), (4), (5), (6), REPORT ONLY: nothing here is read by the bot, no entry, size or ranking changes.
 (3) chance of failure per wired strategy: how likely the next K trades end below break-even if the backtest is true
     (AFML ch. 15, binomial bets). Break-even win rate p* = w / (w + PF (1 - w)); chance = N((p* - w) / sqrt(w (1 - w) (1/K + 1/n))).
     Uses the stored PFnet and win rate at 0.8% cost. It assumes independent trades of two sizes (average win, average loss),
     so the real chance is higher; use it to compare strategies, not as a true probability.
 (4) live results outside the backtest band: closed real trades against the same strategy's backtest. Flag when the number of
     winners has under 2.5% chance, or the average return is more than 2 standard errors away. Not judged while more than
     10% of its closes have no price.
 (5) decision journal: each real trade with its plan (strategy, stop, backtest hold and PFnet) and what happened; losses first.
 (6) a strategy with fewer than 30 trades, in the backtest or live, is listed but never ranked or flagged as good.
Real trades come from the order log in git and, for exit prices the log lacks, --ledger (see rebuild_real_closed_trades.py).
Usage: python3 scripts/real_trade_review.py [--since YYYY-MM-DD] [--log F] [--ledger F] [--csv OUT]"""
import argparse
import csv
import json
import math
import os
import re
import statistics
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."), os.path.dirname(os.path.abspath(__file__))]
import rebuild_real_closed_trades as R  # noqa: E402

_N = statistics.NormalDist()
NEXT_K = 50
MIN_TRADES = 30
PRICED_SHARE = 0.9


def fail_chance(pfnet, win_pct, n, k=NEXT_K):
    """(break-even win rate %, chance % that the next k trades lose money), or None when the run lacks the inputs."""
    if pfnet is None or win_pct is None or not n or not 0 < win_pct < 100 or not 0 < pfnet < 90:
        return None
    w = win_pct / 100.0
    p = w / (w + pfnet * (1 - w))
    return round(100 * p, 2), round(100 * _N.cdf((p - w) / math.sqrt(w * (1 - w) * (1 / k + 1 / n))), 2)


def binom_tail(k, m, w):
    """Smaller of P(X <= k) and P(X >= k) for m trades at win rate w."""
    p = [math.comb(m, i) * w ** i * (1 - w) ** (m - i) for i in range(m + 1)]
    return min(sum(p[:k + 1]), sum(p[k:]))


def band(rets, d):
    """Live net returns (%) of one strategy against its backtest `d` (StrategyDef). None = the backtest lacks the inputs."""
    import strategy_registry as sr
    sums, m = sr.backtest_net_sums(d), d.metrics
    if sums is None or not rets or not 0 < m.win_rate_pct < 100:
        return None
    w, n = m.win_rate_pct / 100.0, m.n_trades
    avg_win, avg_loss = sums[0] / (n * w), sums[1] / (n * (1 - w))
    exp, sd = (sums[0] - sums[1]) / n, (avg_win + avg_loss) * math.sqrt(w * (1 - w))
    live, wins, se = sum(rets) / len(rets), sum(r > 0 for r in rets), sd / math.sqrt(len(rets))
    out = [t for t, bad in (("win count", binom_tail(wins, len(rets), w) < 0.025), ("average return", abs(live - exp) > 2 * se)) if bad]
    return {"live_n": len(rets), "live_wins": wins, "live_avg_pct": round(live, 3), "backtest_avg_pct": round(exp, 3),
            "band_low": round(exp - 2 * se, 3), "band_high": round(exp + 2 * se, 3), "outside": out,
            "verdict": ("OUTSIDE" if out else "inside") + (f", only {len(rets)} trades" if len(rets) < MIN_TRADES else "")}


def wired_rows(registry, wired):
    rows = []
    for d in registry:
        if d.name not in wired or d.metrics is None:
            continue
        m = d.metrics
        f = fail_chance(m.pfnet, m.win_rate_pct, m.n_trades)
        rows.append({"tag": d.name, "pfnet": m.pfnet, "win_pct": m.win_rate_pct, "n": m.n_trades, "breakeven_win_pct": f and f[0],
                     f"fail_next_{NEXT_K}_pct": f and f[1],
                     "ranked": "yes" if f and (m.n_trades or 0) >= MIN_TRADES else "no: under 30 trades" if f else "no: inputs missing"})
    return sorted(rows, key=lambda r: (r["ranked"] != "yes", -(r[f"fail_next_{NEXT_K}_pct"] or 0), r["tag"]))


def planned_stops(events):
    """First resting stop placed after each entry: {symbol: [(time, price), ...]}."""
    out = {}
    for e in R._unique(events):
        if e.get("leg") in ("sl", "short_sl") and e.get("event") == "placed":
            m = re.search(r"trigger Rs([\d.]+)", e.get("new_state") or "")
            if m:
                out.setdefault(e.get("symbol"), []).append((float(e["ts"]), float(m.group(1))))
    return out


def journal(rows, stops, bot):
    out = []
    for r in rows:
        d = bot._registry_entry(r["registry_name"]) if r.get("registry_name") else None
        near = [p for t, p in stops.get(r.get("symbol"), []) if r.get("opened_ts") and 0 <= t - r["opened_ts"] <= 900]
        ep, stop = r.get("entry_price"), near[0] if near else None
        sign = 1 if r["direction"] == "long" else -1
        risk = sign * (ep - stop) if ep and stop else None
        gross = sign * (r["exit_price"] - ep) if ep and r.get("exit_price") else None
        out.append({"exit_day": r["exit_day"], "stock": r.get("kotak_trading_symbol") or r.get("symbol"), "direction": r["direction"], "qty": r["qty"],
                    "entry": ep, "planned_stop": stop, "exit": r.get("exit_price"), "net_pct": r.get("net_ret_pct"),
                    "result_r": round(gross / risk, 2) if gross is not None and risk and risk > 0 else None,
                    "backtest_pfnet": d.metrics.pfnet if d and d.metrics else None, "backtest_hold_hrs": d.metrics.avg_held_hrs if d and d.metrics else None,
                    "held_hrs_clock": round((r["exit_ts"] - r["opened_ts"]) / 3600, 1) if r.get("exit_ts") and r.get("opened_ts") else None,
                    "strategy": r["strategy_tag"], "in_registry": bool(d), "note": r.get("note")})
    return sorted(out, key=lambda x: (x["net_pct"] is None, x["net_pct"] if x["net_pct"] is not None else 0))


def note(j):
    """Post-mortem facts only; a cause nobody recorded is not guessed."""
    n = [j["note"]] if j.get("note") else []
    if j["result_r"] is not None and j["result_r"] < -1.1:
        n.append(f"lost {-j['result_r']}R, more than the planned 1R")
    if j["planned_stop"] is None:
        n.append("no stop placement within 15 min of the entry in the log")
    if not j["in_registry"]:
        n.append("strategy has no registry backtest")
    elif (j["backtest_pfnet"] or 0) <= 1:
        n.append(f"backtest PFnet {j['backtest_pfnet']} at 0.8% cost")
    return "; ".join(n) or "within plan"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-10-27")
    ap.add_argument("--log", default=R.LOG)
    ap.add_argument("--ledger")
    ap.add_argument("--csv", help="chance-of-failure table for every wired strategy")
    a = ap.parse_args(argv)
    import main as bot
    import strategy_registry as sr
    w = wired_rows(sr.REGISTRY, set(bot._STRATEGY_TAG_TO_REGISTRY_NAME.values()))
    if a.csv and w:
        with open(a.csv, "w", newline="") as f:
            c = csv.DictWriter(f, list(w[0]))
            c.writeheader()
            c.writerows(w)
    ranked = [r for r in w if r["ranked"] == "yes"]
    k = f"fail_next_{NEXT_K}_pct"
    print(f"(3) {len(w)} wired strategies, {len(ranked)} ranked; {sum(r[k] >= 50 for r in ranked)} are more likely than not to lose over the next "
          f"{NEXT_K} trades at 0.8% cost, {sum(r[k] < 10 for r in ranked)} have under 10% chance")
    ev = json.load(open(a.log))["rows"]
    rows, _orphans, _still = R.pair(ev, a.since)
    if a.ledger:
        led = json.load(open(a.ledger))
        R.add_ledger(rows, led["rows"] if isinstance(led, dict) else led)
    R.effect(bot, rows)
    by, closes = {}, {}
    for r in rows:
        closes[r["registry_name"]] = closes.get(r["registry_name"], 0) + 1
        if r.get("net_ret_pct") is not None and r["registry_name"]:
            by.setdefault(r["registry_name"], []).append(r["net_ret_pct"])
    print(f"(4) {len(rows)} closed real trades since {a.since}, {sum(len(v) for v in by.values())} priced and in the registry, {len(by)} strategies")
    for name, rets in sorted(by.items(), key=lambda x: -len(x[1])):
        b = band(rets, bot._registry_entry(name))
        if len(rets) < PRICED_SHARE * closes[name]:
            print(f"  {name}: NOT JUDGED, only {len(rets)} of {closes[name]} closes have a price (stop fills carry one, most other exits do not, "
                  f"so the priced ones lean to losses): {sum(x > 0 for x in rets)} won")
            continue
        print(f"  {name}: " + (f"{b['live_wins']} of {b['live_n']} won, average {b['live_avg_pct']}% (backtest {b['backtest_avg_pct']}%, band {b['band_low']} to "
                               f"{b['band_high']}): {b['verdict']} {', '.join(b['outside'])}" if b else f"{len(rets)} trades, backtest inputs missing, no band"))
    j = journal(rows, planned_stops(ev), bot)
    print("(5) decision journal, worst first; result in R = multiples of the planned risk")
    for x in j:
        print(f"  {x['exit_day']} {x['stock']} {x['direction']} {x['qty']} @ {x['entry']}, stop {x['planned_stop']}, out {x['exit']}, net {x['net_pct']}%, "
              f"{x['result_r']}R | {x['strategy']} | {note(x)}")
    return w, by, j


if __name__ == "__main__":
    main()
