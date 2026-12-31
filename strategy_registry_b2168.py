"""Results of the stored-data replays of 23-Dec-2026: scripts/store_replay.py, scripts/idea_replay.py and the scripts of the same day in
docs/research. Research rows, entry_fn=None, never wired from here; viability is derived at read time.
One registry row per rule, direction and candle size = its best stop / exit cell (50+ trades where it has one); the evidence says how many
cells were run, their median and how many ended above 1.00. Every single cell, pass or fail, is in store_replay_20261223_cells.csv.gz.
The before / after figures of these runs count every trade in one half; since B-1890 the replay leaves out trades open at the cutoff or
opened within one hold after it. On 9,827 cells re-run both ways the pooled numbers are identical and the halves move by 0.01 in the
middle; 69 cells turn above 1.00 in both halves and 54 stop being so.
The two filter tests on the wired book rules (B-2119, B-2121) keep their full table in b2119_b2121_filters_20261223.csv.gz.
The runs of the night of 23 / 24-Dec-2026 have their own pair of files, ..._20261224_best.json and ..._20261224_cells.csv.gz.
    python3 strategy_registry_b2168.py --write <result.json> ...              rebuilds the files of 23-Dec
    python3 strategy_registry_b2168.py --write-20261224 <result.json> ...     those of 24-Dec"""
import csv
import gzip
import io
import json
import os
import statistics
import sys

import fut_combos

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
_BEST, _CELLS = os.path.join(_DIR, "store_replay_20261223_best.json"), os.path.join(_DIR, "store_replay_20261223_cells.csv.gz")
DAYS = {"20261223": (_BEST, _CELLS), "20261224": tuple(p.replace("20261223", "20261224") for p in (_BEST, _CELLS)),
        "20261224b": tuple(p.replace("20261223", "20261224b") for p in (_BEST, _CELLS)),  # runs that ended during 24-Dec
        "20261225": tuple(p.replace("20261223", "20261225") for p in (_BEST, _CELLS))}  # and in the night of 24 / 25-Dec
ROW_NIGHT = {"bookexit": "B-505", "trademgmt_entry": "B-561", "stopoffset": "B-1614", "minervini_vcp": "B-791", "gap_and_go": "B-421", "power_play": "B-421",
             "order_block_delta": "B-421", "brk20_min_rr": "B-1151", "oneil_pivot": "B-831", "oneil_leaders": "B-831", "oneil_cup_handle": "B-831",
             "starc": "B-1295", "gap": "B-1295", "minervini_vcp_port": "B-1534", "order_block_port": "B-1534", "volume_profile_port": "B-1534"}  # set 20261225; the rest = pattern cells
ROW_OF = {"pfovl": "B-2188", "lunar": "B-926", "month": "B-943", "base": "B-944", "consol": "B-1599", "bars": "B-1599", "gaps": "B-1536", "osc": "B-1665", "chan_tsm": "B-1586", "chan_vwma": "B-1587", "brk20": "B-1667",
          "dip_month": "B-1668", "brk20_month": "B-1668", "flag": "B-617", "flag_ema": "B-617", "dip_struct": "B-1585", "brk20_struct": "B-1585", "minervini_vcp_port": "B-1534", "order_block_port": "B-1534",
          "volume_profile_port": "B-1534", "chan_kalman": "B-1502", "rs80": "B-1583", "near52": "B-1583", "above200": "B-1583", "golden": "B-1583",
          "oneil_pivot": "B-489", "oneil_flatbase": "B-489", "oneil_newhigh": "B-489", "oneil_rsscreen": "B-489", "vol14": "B-1583", "mktturn": "B-1583", "goodnews": "B-1892", "badnews": "B-1892",
          "dow_swing": "B-2122", "breadth_ma": "B-2133", "murphy_brk": "B-2126", "volcontrast": "B-2141", "failreset": "B-2144", "gapforce": "B-2110",
          "rangeborder": "B-2111", "widening": "B-2111", "trendline": "B-2124", "speedline": "B-2125", "bulltrap": "B-2127", "headshoulders": "B-2127",
          "newlisting": "B-2135", "splitrun": "B-2139", "handlefault": "B-2140", "listingage": "B-2143", "basecount": "B-2146", "undercut": "B-2148",
          "twotf": "B-2163", "groupwash": "B-2142", "rankscore": "B-2154", "crashsector": "B-2162", "herrick": "B-2118", "rollreturn": "B-2151"}
ROW_OF.update({e: "B-2194" for e in ("washout", "brk55oi", "zigzag10", "rsi20", "flush4", "roll10", *(f"idx{x}" for x in ("washout", "brk20", "flush4", "rsi20", "zigzag10")))})
DEFAULT_ROW = "B-2168"
SOURCES = {r: f"scripts/store_replay.py ({r})" for r in {*ROW_OF.values(), *ROW_NIGHT.values(), "B-605", "B-1485", DEFAULT_ROW, "B-474 to B-500"}}
KEEP = ("chan_alexander__zigzag_mr__long__1d__atr1d0_exitfixed_hold30_vix20_x0d1__v1",      # zigzag_vix_paper.py
        "rollreturn__highest_mr__long__1d__atr4d0_exitfixed_f1day_hold20_n10_c0d35__v1")    # oi_washout.py: cells that trade on paper
PLAN = {KEEP[1]: "PAPER ONLY. ACTIVE paper plan in View 8 (oi_washout.py, B-2151): the 10 stock futures with the highest roll return on the first session of a month, "
                 "bought the next trading day, stop 4 ATR, out near the close of the 20th trading day, one open trade per stock. "}
for _t, _r in fut_combos.RULES.items():  # B-2194: these trade on paper under their own tag, no cost suffix
    PLAN[_t] = (f"PAPER ONLY. ACTIVE paper plan in View {_r['view']} (oi_washout.py, B-2194), stop {_r['atr_k']:g} ATR from entry, out near the close of trading day "
                f"{_r['hold']}, one open trade per symbol. ")
KEEP += tuple(fut_combos.RULES)
COLS = ("tag", "run", "n", "pfnet", "pfgross", "win_pct", "avg_net_pct", "avg_held_bars", "avg_held_hours", "avg_stop_pct", "ret_per_day_pct", "early_n", "early_pf",
        "later_n", "later_pf", "liquid_n", "liquid_pf")
DAYS["20261228"] = tuple(p.replace("20261223", "20261228") for p in (_BEST, _CELLS))  # B-2164: officer and auditor exits, first dated list
SOURCES["B-2164"], ROW_OF["officer_exit"] = "scripts/store_replay.py --families officer_exit (B-2164)", "B-2164"


def _cells(files):
    """(run descriptions, rows) of result files; a file may hold several runs ({"runs": {name: rows}})."""
    runs, rows, seen = [], [], set()
    for f in files:
        d = json.load(open(f))
        raw = d.get("raw")  # the combination scripts keep their full rows here, next to their own summary
        d = d if raw is None else {"runs": raw} if isinstance(raw, dict) else {"meta": d["meta"], "rows": raw}
        for name, some in (d.get("runs") or {"": d.get("rows")}).items():
            m = d.get("meta") or {}
            fut = bool(name)
            cost = ("own" if name.endswith("_charges") else float(name.rsplit("_", 1)[-1])) if fut else m["cost"]
            uni = (f"{'index' if 'index' in name else 'stock'} futures" if fut else
                   {"full": "full NSE file", "live": "the bot's live list", "index": "indices"}[m["universe"]] + f", {m['stocks_with_data']} symbols")
            runs.append({"universe": uni, "cost": cost, "from": m.get("from") or m.get("start") or "2021-01", "to": m.get("to") or m.get("end") or "2026-12-21",
                         "later_from": m.get("oos_from") or "2024-01-01", "suffix": f"_c{str(cost).replace('.', 'd')}" + ("_idx" if "index" in name else "") if fut else
                         {"full": "", "live": "", "index": "_idx"}[m["universe"]]})
            for r in some:
                x = r["metrics"]
                if r["tag"].startswith(("baseline__", "control__")) or not x["n"]:
                    continue
                p = r["tag"].split("__")
                if not (r["tag"] in fut_combos.RULES and cost in ("own", 0.1)):
                    p[4] += runs[-1]["suffix"]
                tag = "__".join(p)
                if tag in seen:
                    continue
                seen.add(tag)
                hi = x.get("t_high") or {"n": 0, "pfnet": None}
                rows.append([tag, len(runs) - 1, *(x.get(c) for c in COLS[2:11]), x["is"]["n"], x["is"]["pfnet"], x["oos"]["n"], x["oos"]["pfnet"], hi["n"], hi["pfnet"]])
    return runs, rows


def write(files, day="20261223"):
    best_file, cells_file = DAYS[day]
    runs, rows = _cells(files)
    groups = {}
    for r in rows:
        p = r[0].split("__")
        full = p[4] + (runs[r[1]]["suffix"] if r[0] in fut_combos.RULES else "")  # a cell under its own paper tag stays in its rule's group
        rule = "_".join(q for q in full.split("_") if not q.startswith(("atr", "exit", "pct", "tgt", "mh", "xm", *(("hold",) if p[0].startswith("idx") else ()))))
        groups.setdefault((p[0], p[1], p[2], p[3], rule), []).append(r)
    best = []
    for g in groups.values():
        some = [r for r in g if r[2] >= 50 and r[3] is not None and r[3] < 99]
        top = max(some, key=lambda r: r[3]) if some else max(g, key=lambda r: r[2])
        pf = [r[3] for r in some] or [0.0]
        both = sum((r[12] or 0) > 1 and (r[14] or 0) > 1 and r[11] >= 15 and r[13] >= 15 for r in some)
        best += [r + [len(g), round(statistics.median(pf), 3), sum(x > 1 for x in pf), both] for r in g if r is top or r[0] in KEEP]
    with open(best_file, "w") as f:
        f.write(json.dumps({"runs": runs})[:-1] + ', "rows": [\n' + ",\n".join(json.dumps(r, separators=(",", ":")) for r in sorted(best)) + "\n]}\n")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLS)
    w.writerows([[r[0], runs[r[1]]["universe"], *r[2:]] for r in sorted(rows)])
    with open(cells_file, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", filename="", mtime=0) as gz:
        gz.write(buf.getvalue().encode())
    return len(best), len(rows)


def build():
    return [x for day in DAYS for x in _build_day(day)]


def _build_day(day):
    import strategy_registry as sr
    try:
        with open(DAYS[day][0]) as f:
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
        ref = f"stored-data replay {day[:4]}-{day[4:6]}-{day[6:8]} ({tf}, {k['from']} to {k['to']}, {k['universe']})"
        cost = "the bot's own futures and option charges" if k["cost"] == "own" else f"{k['cost']}% cost"
        split = (f"before {k['later_from']} {r['early_pf']} (n {r['early_n']}), after {r['later_pf']} (n {r['later_n']}); stocks over Rs 10 crore a day {r['liquid_pf']} (n {r['liquid_n']})"
                 if r["early_n"] or r["later_n"] else "the run kept no split by period or traded value")
        out.append(sr.StrategyDef(
            name=r["tag"], asset_class=sr.AssetClass.EQUITY_INTRADAY if intraday else sr.AssetClass.EQUITY_SWING, timeframe=tf,
            categories=(sr.TradeCategory.FUTURES if fut else sr.TradeCategory.SHORT_SELL if side == "short" else sr.TradeCategory.BUY if intraday else sr.TradeCategory.SWING,),
            status=sr.StrategyStatus.RESEARCH, entry_fn=None,
            metrics=sr.Metrics(pfnet=pf, pfgross=pg, win_rate_pct=r["win_pct"], n_trades=r["n"], avg_held_hrs=r["avg_held_bars"] * sr.market_hours_per_bar(tf) if r["avg_held_bars"] else r["avg_held_hours"], avg_held_bars=r["avg_held_bars"],
                               avg_held_raw_unit=f"{tf} bars", universe=k["universe"], run_ref=ref),
            source=SOURCES["B-605" if "scalein" in r["tag"] else "B-1534" if fam.endswith("_port") else "B-1295" if fam in ("starc", "gap") and side == "short" else
                           "B-1485" if fam in ("starc", "gap") else ROW_NIGHT.get(fam, "B-1485")] if day == "20261225" else SOURCES["B-2194" if "fb2194" in r["tag"] else "B-474 to B-500" if fam.startswith("oneil_") and ("_flt" in r["tag"] or "_xm" in r["tag"] or fam not in ROW_OF) else ROW_OF.get(fam, DEFAULT_ROW)],
            evidence=(f"{ref}: {'the cell traded on paper, one' if r['tag'] in KEEP else 'best'} of {cells} stop / exit cells, PFnet {r['pfnet']} at {cost}, avg net {r['avg_net_pct']}%/trade, {r['ret_per_day_pct']}% a day, win "
                      f"{r['win_pct']}%, n={r['n']}; {split}"),
            notes=(f"{PLAN.get(r['tag'], '')}median PFnet of its cells {med}, above 1.00: {above}, above 1.00 in both periods: {both}. The best of many cells flatters: read the median. Research only, "
                   "no real entry; stops and exits are main.book789_stop / book789_exit_reason. All cells: docs/backtest_data/store_replay_" + day + "_cells.csv.gz")))
    return out


if __name__ == "__main__":
    print(write(sys.argv[2:], sys.argv[1][8:] or "20261223") if sys.argv[1:] and sys.argv[1].startswith("--write") else "usage: python3 strategy_registry_b2168.py --write <result.json> ...")
