"""Results of the stored-data replays of 23-Dec-2026: scripts/store_replay.py, scripts/idea_replay.py and the scripts of the same day in
docs/research. Research rows, entry_fn=None, never wired from here; viability is derived at read time.
One registry row per rule, direction and candle size = its best stop / exit cell (50+ trades where it has one); the evidence says how many
cells were run, their median and how many ended above 1.00. Every single cell, pass or fail, is in store_replay_20261223_cells.csv.gz.
The two filter tests on the wired book rules (B-2119, B-2121) keep their full table in b2119_b2121_filters_20261223.csv.gz.
    python3 strategy_registry_b2168.py --write <result.json> ...    rebuilds both files"""
import csv
import gzip
import io
import json
import os
import statistics
import sys

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
_BEST, _CELLS = os.path.join(_DIR, "store_replay_20261223_best.json"), os.path.join(_DIR, "store_replay_20261223_cells.csv.gz")
ROW_OF = {"dow_swing": "B-2122", "breadth_ma": "B-2133", "murphy_brk": "B-2126", "volcontrast": "B-2141", "failreset": "B-2144", "gapforce": "B-2110",
          "rangeborder": "B-2111", "widening": "B-2111", "trendline": "B-2124", "speedline": "B-2125", "bulltrap": "B-2127", "headshoulders": "B-2127",
          "newlisting": "B-2135", "splitrun": "B-2139", "handlefault": "B-2140", "listingage": "B-2143", "basecount": "B-2146", "undercut": "B-2148",
          "twotf": "B-2163", "groupwash": "B-2142", "rankscore": "B-2154", "crashsector": "B-2162", "herrick": "B-2118", "rollreturn": "B-2151"}
DEFAULT_ROW = "B-2168"
SOURCES = {r: f"scripts/store_replay.py ({r})" for r in {*ROW_OF.values(), DEFAULT_ROW}}
KEEP = ("chan_alexander__zigzag_mr__long__1d__atr1d0_exitfixed_hold30_vix20_x0d1__v1",      # zigzag_vix_paper.py
        "rollreturn__highest_mr__long__1d__atr4d0_exitfixed_f1day_hold20_n10_c0d35__v1")    # oi_washout.py: cells that trade on paper
COLS = ("tag", "run", "n", "pfnet", "pfgross", "win_pct", "avg_net_pct", "avg_held_bars", "avg_held_hours", "avg_stop_pct", "ret_per_day_pct", "early_n", "early_pf",
        "later_n", "later_pf", "liquid_n", "liquid_pf")


def _cells(files):
    """(run descriptions, rows) of result files; a file may hold several runs ({"runs": {name: rows}})."""
    runs, rows, seen = [], [], set()
    for f in files:
        d = json.load(open(f))
        for name, some in (d.get("runs") or {"": d.get("rows")}).items():
            m = d.get("meta") or {}
            fut = bool(name)
            cost = float(name.rsplit("_", 1)[-1]) if fut else m["cost"]
            uni = (f"{'index' if 'index' in name else 'stock'} futures" if fut else
                   {"full": "full NSE file", "live": "the bot's live list", "index": "indices"}[m["universe"]] + f", {m['stocks_with_data']} symbols")
            runs.append({"universe": uni, "cost": cost, "from": m.get("from") or m.get("start") or "2021-01", "to": m.get("to") or m.get("end") or "2026-12-21",
                         "later_from": m.get("oos_from") or "2024-01-01", "suffix": f"_c{str(cost).replace('.', 'd')}" + ("_idx" if "index" in name else "") if fut else
                         {"full": "", "live": "", "index": "_idx"}[m["universe"]]})
            for r in some:
                x = r["metrics"]
                if r["tag"].startswith("baseline__") or not x["n"]:
                    continue
                p = r["tag"].split("__")
                p[4] += runs[-1]["suffix"]
                tag = "__".join(p)
                if tag in seen:
                    continue
                seen.add(tag)
                hi = x.get("t_high") or {"n": 0, "pfnet": None}
                rows.append([tag, len(runs) - 1, *(x.get(c) for c in COLS[2:11]), x["is"]["n"], x["is"]["pfnet"], x["oos"]["n"], x["oos"]["pfnet"], hi["n"], hi["pfnet"]])
    return runs, rows


def write(files):
    runs, rows = _cells(files)
    groups = {}
    for r in rows:
        p = r[0].split("__")
        rule = "_".join(q for q in p[4].split("_") if not q.startswith(("atr", "exit")))
        groups.setdefault((p[0], p[1], p[2], p[3], rule), []).append(r)
    best = []
    for g in groups.values():
        some = [r for r in g if r[2] >= 50 and r[3] is not None and r[3] < 99]
        top = max(some, key=lambda r: r[3]) if some else max(g, key=lambda r: r[2])
        pf = [r[3] for r in some] or [0.0]
        both = sum((r[12] or 0) > 1 and (r[14] or 0) > 1 and r[11] >= 15 and r[13] >= 15 for r in some)
        best += [r + [len(g), round(statistics.median(pf), 3), sum(x > 1 for x in pf), both] for r in g if r is top or r[0] in KEEP]
    with open(_BEST, "w") as f:
        f.write(json.dumps({"runs": runs})[:-1] + ', "rows": [\n' + ",\n".join(json.dumps(r, separators=(",", ":")) for r in sorted(best)) + "\n]}\n")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLS)
    w.writerows([[r[0], runs[r[1]]["universe"], *r[2:]] for r in sorted(rows)])
    with open(_CELLS, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", filename="", mtime=0) as gz:
        gz.write(buf.getvalue().encode())
    return len(best), len(rows)


def build():
    import strategy_registry as sr
    try:
        with open(_BEST) as f:
            d = json.load(f)
    except Exception as e:  # noqa: BLE001 - a missing file must not stop the registry
        print(f"[REGISTRY] b2168: {type(e).__name__}: {e}")
        return []
    out, seen = [], {s.name for s in sr.REGISTRY}
    for row in d["rows"]:
        r, (cells, med, above, both) = dict(zip(COLS, row)), row[len(COLS):]
        if r["tag"] in seen:
            continue
        seen.add(r["tag"])
        k = d["runs"][r["run"]]
        fam, _var, side, tf, _params, _v = r["tag"].split("__")
        fut, intraday = "futures" in k["universe"], tf in ("1m", "5m", "15m")
        bad = r["pfnet"] is None or r["pfnet"] >= 99  # no losing (or no winning) trade: undefined, fail closed (B-1232)
        pf, pg = (0.0, 0.0) if bad else (r["pfnet"], r["pfgross"] if r["pfgross"] and r["pfgross"] < 99 else 0.0)
        ref = f"stored-data replay 2026-12-23 ({tf}, {k['from']} to {k['to']}, {k['universe']})"
        out.append(sr.StrategyDef(
            name=r["tag"], asset_class=sr.AssetClass.EQUITY_INTRADAY if intraday else sr.AssetClass.EQUITY_SWING, timeframe=tf,
            categories=(sr.TradeCategory.FUTURES if fut else sr.TradeCategory.SHORT_SELL if side == "short" else sr.TradeCategory.BUY if intraday else sr.TradeCategory.SWING,),
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=pf, pfgross=pg, win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=r["avg_held_bars"] * sr.market_hours_per_bar(tf) if r["avg_held_bars"] else r["avg_held_hours"], avg_held_bars=r["avg_held_bars"],
                               avg_held_raw_unit=f"{tf} bars", universe=k["universe"], run_ref=ref),
            source=SOURCES[ROW_OF.get(fam, DEFAULT_ROW)],
            evidence=(f"{ref}: {'the cell traded on paper, one' if r['tag'] in KEEP else 'best'} of {cells} stop / exit cells, PFnet {r['pfnet']} at {k['cost']}% cost, avg net {r['avg_net_pct']}%/trade, {r['ret_per_day_pct']}% a day, win "
                      f"{r['win_pct']}%, n={r['n']}; before {k['later_from']} {r['early_pf']} (n {r['early_n']}), after {r['later_pf']} (n {r['later_n']}); stocks over Rs 10 crore "
                      f"a day {r['liquid_pf']} (n {r['liquid_n']})"),
            notes=(f"median PFnet of its cells {med}, above 1.00: {above}, above 1.00 in both periods: {both}. The best of many cells flatters: read the median. Research only, "
                   "no real entry; stops and exits are main.book789_stop / book789_exit_reason. All cells: docs/backtest_data/store_replay_20261223_cells.csv.gz")))
    return out


if __name__ == "__main__":
    print(write(sys.argv[2:]) if sys.argv[1:2] == ["--write"] else "usage: python3 strategy_registry_b2168.py --write <result.json> ...")
