"""B-2180: judge the book share cells again on the bot's own stocks and rewrite docs/own_list_pfnet.json, which main.py reads to refuse
real entries of cells at PFnet 1.00 or lower (30+ trades). A cell that is above 1.00 in the new file opens again after the next deploy.

    python3 scripts/own_list_pfnet_refresh.py

Run it once a month, after the store's last collection (about 6 minutes; daily bars since 2016, 1h and 4h since January 2024).
It writes raw numbers only and refuses to write when a run is thinner than the file it replaces (stocks missing, trades lost)."""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
FILE = os.path.join(ROOT, "docs", "own_list_pfnet.json")
COST = 0.8
START = {"1d": "2016-01-01", "4h": "2024-01-01", "1h": "2024-01-01"}


def groups(tags):
    """{(cell set, candle): tags} for scripts/store_replay.py."""
    import book1012
    import book789
    out = {}
    for t in tags:
        fam, tf = t.split("__")[0], t.split("__")[3]
        out.setdefault(("1012" if fam in book1012.FAMILIES else "789" if fam in book789.FAMILIES else None, tf), []).append(t)
    if any(k[0] is None or k[1] not in START for k in out):
        raise SystemExit(f"not a book share cell: {[v[0] for k, v in out.items() if k[0] is None or k[1] not in START]}")
    return out


def replay(tags, end):
    """({tag: metrics}, fewest stocks that had data)"""
    import store_replay
    got, stocks = {}, 10 ** 6
    with tempfile.TemporaryDirectory() as d:
        for (name, tf), some in sorted(groups(tags).items()):
            with open(os.path.join(d, "tags"), "w") as f:
                f.write("\n".join(some))
            res = store_replay.main_cli(["--set", name, "--tf", tf, "--dirs", "long", "--universe", "live", "--cost", str(COST), "--start", START[tf],
                                         "--end", end, "--oos-from", "2025-07-01", "--tags", f.name, "--out", os.path.join(d, "out.json")])
            got.update({r["tag"]: r["metrics"] for r in res["rows"]})
            stocks = min(stocks, res["meta"]["stocks_with_data"])
    return got, stocks


def build(old, got, stocks, end, today):
    """The new file. SystemExit instead of a thinner one."""
    if stocks < 0.9 * old["stocks"]:
        raise SystemExit(f"only {stocks} stocks had candles, {old['stocks']} last time: file kept")
    rows, lost = [], []
    for tag, n0, *_ in old["rows"]:
        m = got.get(tag) or {}
        if m.get("pfnet") is None or m["n"] < 0.8 * n0:
            lost.append(tag)
            continue
        rows.append([tag, m["n"], m["pfnet"], START[tag.split("__")[3]], end])
    if lost:
        raise SystemExit(f"{len(lost)} cells lost more than a fifth of their trades, e.g. {lost[0]}: file kept")
    return {"about": old["about"], "run_date": today, "cost_pct": COST, "stocks": max(stocks, old["stocks"]), "cols": old["cols"], "rows": sorted(rows)}


def dump(d, path):
    head = {k: v for k, v in d.items() if k != "rows"}
    text = json.dumps(head)[:-1] + ', "rows": [\n' + ",\n".join(json.dumps(r) for r in d["rows"]) + "\n]}\n"
    json.loads(text)
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def changes(old, new, min_n=30):
    closed = lambda d: {r[0] for r in d["rows"] if r[1] >= min_n and r[2] <= 1.0}  # noqa: E731
    a, b = closed(old), closed(new)
    return sorted(a - b), sorted(b - a)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default="", help="last day to use; default = the store's last day")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    import market_history
    end = a.end or str(market_history.load("idx1d", ["^NSEI"]).ts.max())[:10]
    old = json.load(open(FILE))
    got, stocks = replay([r[0] for r in old["rows"]], end)
    new = build(old, got, stocks, end, (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d"))
    opened, shut = changes(old, new)
    print(f"{len(new['rows'])} cells to {end}: {len(opened)} open again, {len(shut)} newly closed")
    for sign, some in (("opens", opened), ("closes", shut)):
        for t in some:
            print(" ", sign, t)
    if not a.dry_run:
        dump(new, FILE)
        print(f"written: {FILE}. Commit it; it takes effect with the next deploy.")
