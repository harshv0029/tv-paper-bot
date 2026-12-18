#!/usr/bin/env python3
"""B-2043: write docs/index_intraday_cells.json, the NIFTY / SENSEX engine's wired cells.

Source (user 2026-12-18 "Yes / Same to same / As done for nifty 200 symbols", default `--source stocks`): NIFTY 50
(^NSEI) and SENSEX (^BSESN) are treated exactly like the Nifty 200 stock symbols. The cell list = every tag the stock
engines wire (main._STRATEGY_TAG_TO_REGISTRY_NAME -> strategy_registry row with is_wired(): pooled PFnet > 1.00 strict on
the stock universe, at the product cost; equity rows only) whose signal function runs on an index series
(index_intraday.stock_resolved), in the tag's own direction, on both symbols. A wired tag that cannot run is counted
under `unsupported` with its reason (index_intraday.stock_unsupported_reason), never dropped silently. Each cell names
its stock registry row (`registry_name`): the real entry gate is that row's View 1 verdict, derived at read time (no
viability flag is stored here). Cells are ordered by the stock strategy's return per day (book cells: the replay's
pooled ret/day, strategy_registry_book789.RET_PER_DAY; others: (sum net win - sum net loss) / n / max(held days, 1)).
The B-2043 S1 index-only retest (`--retest <index_category_sweep_<RUN_ID>.json>`) never gates wiring: its pooled numbers
are attached as information (`index_retest`) where the same signal + exit key exists.

`--source both` (the default since user 2026-12-18 "Wire them if they cross the pfnet") = the stock cells PLUS the
S1 index-backtest cells, pick() over DEFAULT_SWEEP (pooled PFnet > 1, one leg per signal + index = best ret/day).
`--source sweep` keeps the S1 behaviour (pooled PFnet > 1 over NIFTY + SENSEX alone, best ret/day per signal), pick().

usage: python3 scripts/gen_index_intraday_cells.py [--source both|stocks|sweep] [results.json] [--retest f] [--top-k K]
       [--out docs/index_intraday_cells.json]
"""
import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SYMS = {"nifty": "^NSEI", "sensex": "^BSESN"}
DEFAULT_SWEEP = os.path.join("docs", "backtest_data", "index_category_sweep_50216120166.json")
KEEP = ("tag", "family", "variant", "sym", "symbol", "dir", "tf", "category", "atr_k", "exit", "pooled_pfnet",
        "pfnet", "n", "win_pct", "ret_per_day_pct", "avg_held_hrs", "view1_viable")


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pooled_holds(cells: dict) -> dict:
    """pooled_key -> n-weighted average hold (hours) across its per-symbol cells."""
    acc = {}
    for c in cells.values():
        k, n, h = c.get("pooled_key"), int(c.get("n") or 0), _f(c.get("avg_held_hrs"))
        if not k or n <= 0 or h is None:
            continue
        a = acc.setdefault(k, [0.0, 0])
        a[0] += h * n
        a[1] += n
    return {k: round(s / n, 3) for k, (s, n) in acc.items() if n}


def pick(compact: dict) -> list:
    cells = compact.get("cells") or {}
    pooled = compact.get("pooled_gt1") or {}
    holds = pooled_holds(cells)
    best = {}
    for tag, c in cells.items():
        if c.get("sym") not in SYMS or c.get("symbol") != SYMS[c["sym"]]:
            continue
        pf = _f(c.get("pooled_pfnet"))
        if not c.get("pooled_gt1") or pf is None or pf <= 1.0:
            continue
        key = (c["family"], c["variant"], c["sym"], c["dir"], c["tf"])
        rpd = _f(c.get("ret_per_day_pct")) or 0.0
        if key not in best or rpd > best[key][0]:
            best[key] = (rpd, dict(c, tag=tag))
    rows = []
    for _rpd, c in best.values():
        r = {k: c.get(k) for k in KEEP}
        g = pooled.get(c.get("pooled_key")) or {}
        r.update(pooled_tag=c.get("pooled_key"), pooled_n=int(g.get("n") or 0),
                 sum_win_pct=g.get("sum_win"), sum_loss_pct=g.get("sum_loss"),
                 pooled_avg_held_hrs=holds.get(c.get("pooled_key")))
        rows.append(r)
    rows.sort(key=lambda r: (-(_f(r.get("ret_per_day_pct")) or 0.0), r["tag"]))
    return rows


STOCK_KEEP = ("tag", "family", "variant", "sym", "symbol", "dir", "tf", "category", "atr_k", "exit", "pooled_pfnet",
              "registry_name", "stock_tag", "stock_category", "source_family", "n", "win_pct", "avg_held_hrs",
              "ret_per_day_pct", "index_retest")
HRS_PER_DAY = 6.25  # strategy_registry.TRADING_HOURS_PER_DAY
AVG_NET_RE = re.compile(r"avg net (-?\d+(?:\.\d+)?)\s*%")


def stock_rpd(d, book_rpd: dict):
    """Return per day (%) of a stock registry row: the book replay's pooled ret/day, else avg net / held days."""
    if d.name in book_rpd:
        return round(float(book_rpd[d.name]), 4)
    m = d.metrics
    w, lo, n = _f(m.sum_net_win_pct), _f(m.sum_net_loss_pct), int(m.n_trades or 0)
    days = max((_f(m.avg_held_hrs) or 0.0) / HRS_PER_DAY, 1.0)
    if w is not None and lo is not None and n > 0:
        return round((w - abs(lo)) / n / days, 4)
    g = AVG_NET_RE.search(str(getattr(d, "evidence", "") or ""))  # the run's own "avg net X% per trade" line
    return round(float(g.group(1)) / days, 4) if g else None


def stock_wired(main_mod) -> list:
    """[(stock tag, registry row)] for every tag the stock engines wire: equity registry rows with is_wired()."""
    import strategy_registry as sr
    eq = (sr.AssetClass.EQUITY_INTRADAY, sr.AssetClass.EQUITY_SWING)
    out = []
    own = set(getattr(main_mod, "_IDX_IP_REAL_CELLS", {}) or {})  # this engine's own index cells are not stock tags
    for tag, rn in main_mod._STRATEGY_TAG_TO_REGISTRY_NAME.items():
        if tag in own:
            continue
        d = main_mod._registry_entry(rn)
        if d is None or d.metrics is None or d.asset_class not in eq or not d.is_wired():
            continue
        out.append((tag, d))
    return out


def _retest_index(compact: dict) -> dict:
    pooled = (compact or {}).get("pooled_gt1") or {}
    return {k: {"pooled_n": int(v.get("n") or 0), "sum_win": v.get("sum_win"), "sum_loss": v.get("sum_loss")}
            for k, v in pooled.items()}


def stock_cells(main_mod, retest: dict | None = None, top_k: int | None = None, log=print):
    """(rows, unsupported) for --source stocks. top_k caps each (source family, dir, tf) to its best K by return per day
    (load guard); None = no cap."""
    import strategy_registry as sr
    import index_intraday as ii
    try:
        import strategy_registry_book789 as bk
        book_rpd = dict(bk.RET_PER_DAY)
    except Exception:  # noqa: BLE001
        book_rpd = {}
    res = ii.stock_resolved(main_mod)
    rtx = _retest_index(retest)
    sw = ii.sweep()
    rows, unsupported = [], collections.Counter()
    for tag, d in stock_wired(main_mod):
        r = res.get(tag)
        if r is None:
            unsupported[ii.stock_unsupported_reason(main_mod, tag)] += 1
            continue
        m = d.metrics
        cats = [getattr(c, "value", str(c)) for c in d.categories]
        for sym, symbol in SYMS.items():
            key = sw.pooled_key(r["source"], tag.split("__")[1], r["dir"], r["tf"], r["atr_k"], r["exit"])
            rows.append({
                "tag": ii.index_tag(tag, sym), "family": r["family"], "variant": r["variant"], "sym": sym,
                "symbol": symbol, "dir": r["dir"], "tf": r["tf"], "category": "buy" if r["dir"] == "long" else "short",
                "atr_k": r["atr_k"], "exit": r["exit"], "pooled_pfnet": round(float(sr.effective_pfnet(d)), 4),
                "registry_name": d.name, "stock_tag": tag, "stock_category": "/".join(cats),
                "source_family": r["source"], "n": int(m.n_trades or 0), "win_pct": m.win_rate_pct,
                "avg_held_hrs": m.avg_held_hrs, "ret_per_day_pct": stock_rpd(d, book_rpd),
                "index_retest": rtx.get(key)})
    rows.sort(key=lambda x: (-(x["ret_per_day_pct"] if x["ret_per_day_pct"] is not None else -1e9), x["tag"]))
    if top_k:
        seen, kept = collections.Counter(), []
        for x in rows:
            g = (x["source_family"], x["dir"], x["tf"], x["sym"])
            if seen[g] < top_k:
                seen[g] += 1
                kept.append(x)
            else:
                unsupported[f"load guard: beyond top {top_k} per (family, dir, tf) by return per day"] += 1
        rows = kept
    log(f"stock-wired tags: {len(res)} resolvable; unsupported: {dict(unsupported)}")
    return [{k: x.get(k) for k in STOCK_KEEP} for x in rows], dict(unsupported)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="?")
    ap.add_argument("--source", choices=("both", "stocks", "sweep"), default="both")
    ap.add_argument("--retest")
    ap.add_argument("--top-k", type=int, default=None)
    ap.add_argument("--out", default=os.path.join("docs", "index_intraday_cells.json"))
    a = ap.parse_args(argv)
    if a.source == "sweep":
        with open(a.results) as f:
            compact = json.load(f)
        rows = pick(compact)
        doc = {"source": os.path.basename(a.results),
               "rule": "pooled PFnet > 1.00 (strict); nifty/sensex; best ret/day per signal; same-day exit",
               "cells": rows}
    else:
        import main as main_mod
        retest = None
        if a.retest:
            with open(a.retest) as f:
                retest = json.load(f)
        rows, unsupported = stock_cells(main_mod, retest, a.top_k)
        n_sweep = 0
        if a.source == "both":
            with open(a.results or DEFAULT_SWEEP) as f:
                have = {r["tag"] for r in rows}
                extra = [{k: v for k, v in r.items() if "view1" not in k}  # never store a viability flag
                         for r in pick(json.load(f)) if r["tag"] not in have]
            n_sweep = len(extra)
            rows = rows + extra
        doc = {"source": "stock_wired",
               "rule": ("same as the Nifty 200 stocks: every stock-wired tag (registry pooled PFnet > 1.00 strict on the "
                        "stock universe) whose signal runs on the index, its own direction; real entry = the stock "
                        "registry row's View 1 verdict (registry_name); ordered by return per day; same-day exit"
                        + ("; PLUS the index-backtest cells with pooled PFnet > 1.00 (one per signal + index, best ret/day), "
                           "judged on their own per-index registry row" if a.source == "both" else "")),
               "retest_info": os.path.basename(a.retest) if a.retest else None,
               "sweep_cells": n_sweep, "sweep_source": (os.path.basename(a.results or DEFAULT_SWEEP)
                                                         if a.source == "both" else None),
               "top_k": a.top_k, "unsupported": unsupported, "cells": rows}
    with open(a.out, "w") as f:
        if a.source == "sweep":
            json.dump(doc, f, indent=1)
        else:  # ~7k cells: one compact line per cell (file size; still diffable per cell)
            head = {k: v for k, v in doc.items() if k != "cells"}
            f.write(json.dumps(head, indent=1)[:-2] + ',\n "cells": [\n')
            f.write(",\n".join(json.dumps(c, separators=(",", ":")) for c in doc["cells"]))
            f.write("\n ]\n}")
        f.write("\n")
    print(f"wired {len(rows)} NIFTY/SENSEX cells -> {a.out}")
    return rows


if __name__ == "__main__":
    main()
