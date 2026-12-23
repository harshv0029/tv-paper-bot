"""B-2187: result of the news trades by finding day (1st, 2nd, 3rd+ trading day in a row with confirmed news on the stock).
Input: a saved /news-monitor answer. Finding day = the IST day a confirmed news trade / variant opened, or a confirmed
verdict was logged; one-publisher (solo) variants count under the day of the stock's confirmed run, else day 0.
Usage: python3 scripts/b2187_news_day_study.py news.json"""
import collections
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import main  # noqa: E402


def run_days(days):
    out, prev, n = {}, None, 0
    for d in sorted(days):
        n = n + 1 if prev and main._news_next_trading_day(prev) == d else 1
        out[d], prev = n, d
    return out


def study(d):
    found = collections.defaultdict(set)
    ist = main._news_ist_day
    for t in d["news_trades"]:
        found[t["symbol"]].add(ist(t["opened_ts"]))
    for t in d["news_variant_trades"]:
        if "confident_solo" not in t["tag"]:
            found[t["symbol"]].add(ist(t["opened_ts"]))
    for e in d["events"]:
        if e["actionable"]:
            found[e["symbol"]].add(e["day"])
    runs = {s: run_days(x) for s, x in found.items()}
    res = {}
    for name, rows in (("trades", d["news_trades"]), ("variants", d["news_variant_trades"])):
        g = collections.defaultdict(list)
        for t in rows:
            n = runs.get(t["symbol"], {}).get(ist(t["opened_ts"]), 0)
            g[min(n, 3)].append(t)
        res[name] = {}
        for n, ts in sorted(g.items()):
            p = [t["pnl_pct"] for t in ts if t["status"] == "closed" and t["pnl_pct"] is not None]
            w, lo = sum(x for x in p if x > 0), -sum(x for x in p if x <= 0)
            res[name][n] = {"closed": len(p), "open": len(ts) - len(p), "stocks": len({t["symbol"] for t in ts}), "avg_net_pct": round(sum(p) / len(p), 3) if p else None,
                            "sum_net_pct": round(sum(p), 2), "wins": sum(x > 0 for x in p), "pfnet": round(w / lo, 3) if lo else None}
    res["runs"] = {s: r for s, r in runs.items() if max(r.values()) > 1}
    return res


if __name__ == "__main__":
    out = study(json.load(open(sys.argv[1])))
    print(json.dumps(out, indent=1, default=str))
