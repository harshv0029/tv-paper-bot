#!/usr/bin/env python3
"""B-1722 / B-1723 / B-1724 / B-1726 / B-1681 / B-1751: what the recorded View 6 paper trades say about the entry filters and
the exits. Real premiums only (NSE snapshots), net = the premium SEEN at the exit - entry - 0.8%.

Only finished trades are compared. A fixed "price 15 minutes later" would be wrong here: a contract's price is recorded only while
some variant still holds it, so the losers vanish from the sample (970 of 1,982 entries had one, and they look far too good).
  filters  one trade per contract, 5 minutes and exit rule; the groups share the same exit rule (trail 2%, or 5%)
  exits    the same entry taken by two variants that differ in the exit: paired difference
  rules    how often each skip reason stops a contract (scan log)
usage: b1722_v6_paper_study.py <fno_momo_paper_trades.json> <india_vix.csv> <fno_momo_scan_log.json> [out.json]"""
import collections
import csv
import datetime as dt
import json
import re
import statistics
import sys

COST = 0.8


def ist(ts):
    return dt.datetime.utcfromtimestamp(ts + 19800)


def stats(v):
    """n, days, mean net %, win %, PFnet, and PFnet with the best day left out."""
    x = [a for a, _ in v]
    pf = lambda z: round(sum(a for a in z if a > 0) / -sum(a for a in z if a < 0), 3) if any(a < 0 for a in z) else None
    by = collections.defaultdict(float)
    for a, d in v:
        by[d] += a
    best = max(by, key=by.get)
    return {"n": len(x), "days": len(by), "mean": round(sum(x) / len(x), 2), "win": round(100 * sum(a > 0 for a in x) / len(x)),
            "pfnet": pf(x), "pfnet_no_best_day": pf([a for a, d in v if d != best]) if len(by) > 1 else None}


def band(x, cuts):
    if x is None:
        return "not known"
    return next((f"<= {c}" for c in cuts if x <= c), f"> {cuts[-1]}")


def exit_of(tag):
    m = re.search(r"trail\d+(?:p\d+|d\d+)?(?:_tgt\d+)?(?:_hold\d+)?", tag.split("__")[4])
    return m.group(0) if m else "other"


def main(argv):
    rows = [r for r in json.load(open(argv[1]))["rows"] if r["status"] == "closed" and r["observed_exit_price"] and r["entry_price"]
            and r["close_reason"] != "stale_quote_exit"]
    vix, prev = {}, None
    for r in csv.reader(open(argv[2])):
        try:
            c = float(r[1])
        except (ValueError, IndexError):
            continue
        vix[r[0][:10]] = (prev, (c / prev - 1) * 100 if prev else None)
        prev = c
    for r in rows:
        r["net"] = (float(r["observed_exit_price"]) / float(r["entry_price"]) - 1) * 100 - COST
        r["x"], r["d"], r["slot"] = exit_of(r["tag"]), str(ist(r["opened_ts"]).date()), (r["contract"], int(r["opened_ts"] // 300))
        r["m"] = json.loads(r["entry_meta"] or "{}")
    med = collections.defaultdict(list)
    for r in rows:
        iv = (r["m"].get("metrics") or {}).get("iv_pct")
        if iv:
            med[(r["underlying"], r["d"])].append(iv)
    out = {"closed_trades": len(rows), "filters": {}, "exits_all": {}, "exits_paired": {}, "skips": {}}
    for label, pat in (("trail 2%", "trail2"), ("trail 5%", "trail5")):
        one = {}
        for r in rows:
            if re.match(pat + r"(_|$)", r["x"]):
                one.setdefault(r["slot"], r)
        g = collections.defaultdict(list)
        for r in one.values():
            m, ce = r["m"].get("metrics") or {}, r["option_type"] == "CE"
            iv, ix = m.get("iv_pct"), r["m"].get("index_pct")
            lvl, chg = vix.get(r["d"], (None, None))
            for k, v in (("all", "all"), ("IV / day median IV of the index", band(iv / statistics.median(med[(r["underlying"], r["d"])]) if iv else None, (0.9, 1.0, 1.1, 1.25))),
                         ("open interest build-up", m.get("oi_build")), ("abs delta", band(abs(m["delta"]) if m.get("delta") else None, (0.3, 0.4, 0.5, 0.6))),
                         ("theta a day / premium", band(m.get("theta_frac"), (0.05, 0.15, 0.4))), ("days to expiry", band(m.get("days_to_expiry"), (1, 3, 7))),
                         ("premium", band(float(r["entry_price"]), (100, 200, 400))), ("VIX close the day before", band(lvl, (12, 13, 14, 15))),
                         ("VIX that day", None if chg is None else ("up " if chg > 0 else "down ") + r["option_type"]),
                         ("index move with the option", band(None if ix is None else (ix if ce else -ix), (0.3, 0.6, 1.0)))):
                g[(k, str(v))].append((r["net"], r["d"]))
        for (k, v), x in sorted(g.items()):
            out["filters"].setdefault(label, {}).setdefault(k, {})[v] = stats(x)
    by, slots = collections.defaultdict(list), collections.defaultdict(dict)
    for r in rows:
        if r["x"] not in slots[r["slot"]]:
            slots[r["slot"]][r["x"]] = r
            by[r["x"]].append((r["net"], r["d"]))
    out["exits_all"] = {k: stats(v) for k, v in by.items() if len(v) >= 30}
    for k in out["exits_all"]:
        for base in ("trail2_hold15", "trail5_hold15"):
            p = [(s[k]["net"], s[base]["net"]) for s in slots.values() if k in s and base in s and k != base]
            if len(p) >= 30:
                diff = [a - b for a, b in p]
                out["exits_paired"][f"{k} against {base}"] = {"pairs": len(p), "mean": round(sum(a for a, _ in p) / len(p), 2),
                                                                "base_mean": round(sum(b for _, b in p) / len(p), 2), "difference": round(sum(diff) / len(diff), 2)}
    c = collections.Counter()
    for r in json.load(open(argv[3]))["rows"]:
        for q in json.loads(r["checked"] or "[]") if str(r["checked"] or "").startswith("[") else []:
            c[q.get("skip") or "passed"] += q.get("n", 1)  # B-2248: grouped rows carry a count
    n = sum(c.values()) or 1
    out["skips"] = {k: [v, round(100 * v / n, 2)] for k, v in c.most_common()}
    if len(argv) > 4:
        json.dump(out, open(argv[4], "w"), indent=1)
    for a, b in out["filters"].items():
        print("\n===", a)
        for k, x in b.items():
            print(k)
            for v, s in x.items():
                print(f"   {v:16} {s}")
    for t in ("exits_all", "exits_paired", "skips"):
        print("\n===", t)
        for k, v in sorted(out[t].items(), key=lambda z: -(z[1].get("mean") if isinstance(z[1], dict) else z[1][0])):
            print("  ", k, v)


if __name__ == "__main__":
    main(sys.argv)
