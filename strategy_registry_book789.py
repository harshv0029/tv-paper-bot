"""Registers every books 7/8/9 (B-1886) and books 10/11/12 (B-1893) main.py-calling full-universe replay cell, pass or
fail (docs/backtest_data/book789_main_replay_<job>.json, book1012_main_replay_<job>.json; scripts/book789_main_replay_job.py,
scripts/book1012_main_replay_job.py). Research entries (entry_fn=None); viability is derived at read time, never stored.
Sharded jobs (<tf>_s<k>of<N>) are pooled per tag: n and avg_net summed exactly; PFnet / win% / hold are n-weighted
(approximate, said in the evidence) because the job writes no gross win / loss sums."""
import glob
import json
import os
import re

import book789
import strategy_registry as sr

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest_data")
_PAT = re.compile(r"book(789|1012)_main_replay_(1m|5m|15m|1h|4h|1d)(?:_x)?(?:_s\d+of\d+)?\.json$")
_BOOKS = {"789": ("B-1886", "books 7/8/9", "book789.py"), "1012": ("B-1893", "books 10/11/12", "book1012.py")}


def _load():
    cells = {}
    for fn in sorted(glob.glob(os.path.join(_DIR, "book*_main_replay_*.json"))):
        m_ = _PAT.search(os.path.basename(fn))
        if not m_:
            continue
        try:
            d = json.load(open(fn))
        except Exception:
            continue
        if d.get("synthetic"):
            continue
        for r in d.get("rows", []):
            m = r.get("metrics") or {}
            c = cells.setdefault(r["tag"], {"row": r, "book": m_.group(1), "files": [], "parts": []})
            c["files"].append(os.path.basename(fn))
            c["parts"].append(m)
    return cells


def _pool(parts):
    parts = [p for p in parts if int(p.get("n") or 0) > 0]
    n = sum(int(p.get("n") or 0) for p in parts)
    if n <= 0:
        return 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    w = lambda k: sum(float(p.get(k) or 0) * int(p.get("n") or 0) for p in parts) / n  # noqa: E731
    return n, w("pfnet"), w("pfgross"), w("win_pct"), w("avg_net_pct"), w("avg_held_bars"), w("avg_held_hours")


RET_PER_DAY: dict = {}  # B-1896: tag -> pooled (n-weighted) replay ret_per_day_pct, the live ordering key; filled by build()


def _pool_rpd(parts):
    parts = [p for p in parts if int(p.get("n") or 0) > 0 and p.get("ret_per_day_pct") is not None]
    n = sum(int(p["n"]) for p in parts)
    return sum(float(p["ret_per_day_pct"]) * int(p["n"]) for p in parts) / n if n else 0.0


def build():
    out, seen = [], {s.name for s in sr.REGISTRY}
    for tag, c in sorted(_load().items()):
        if tag in seen:
            continue
        try:
            r = c["row"]
            tf, short = r["tf"], r["direction"] == "short"
            intraday = tf in book789.INTRADAY  # B-1896: only 5m / 15m flatten at the session end; 1h+ holds overnight
            cat = sr.TradeCategory.SHORT_SELL if short else (sr.TradeCategory.BUY if intraday else sr.TradeCategory.SWING)
            n, pf, pg, win, avg, bars, _hrs = _pool(c["parts"])
            RET_PER_DAY[tag] = _pool_rpd(c["parts"])
            pfs = [p.get("pfnet") for p in c["parts"] if int(p.get("n") or 0) > 0]
            undefined = n == 0 or any(x is None or x >= 99 for x in pfs)  # no losing trade: fail closed (B-1232 rule)
            if undefined:
                pf, pg = 0.0, 0.0
            hrs = bars * sr.market_hours_per_bar(tf)  # B-1030 convention: bars x market hours of the tf
            bid, label, mod = _BOOKS[c["book"]]
            pooled = len(c["parts"]) > 1
            oos = (c["parts"][0].get("oos") or {}).get("pfnet") if not pooled else None
            ref = f"{bid} {label} main replay ({', '.join(c['files'])})"
            out.append(sr.StrategyDef(
                name=tag, asset_class=(sr.AssetClass.EQUITY_INTRADAY if intraday else sr.AssetClass.EQUITY_SWING),
                categories=(cat,), timeframe=tf, status=sr.StrategyStatus.RESEARCH, entry_fn=None,
                metrics=sr.Metrics(pfnet=round(pf, 4), pfgross=round(pg, 4), win_rate_pct=round(win, 2), n_trades=n,
                                   avg_held_bars=round(bars, 2), avg_held_hrs=round(hrs, 3),
                                   universe="main._load_nse_universe_from_file() (full NSE file)", run_ref=ref),
                source=mod,
                evidence=(f"{ref}: {'PFnet UNDEFINED (no losing trade or no trades; stored 0.0, fail closed); ' if undefined else ''}PFnet {pf:.4f}{' (n-weighted across shards, approx)' if pooled else ''}, gross {pg:.4f}, "
                          f"win {win:.2f}%, n={n}, avg_net {avg:.4f}%, avg_hold {bars:.2f} bars, OOS PFnet {oos}; "
                          f"cost 0.8% round trip, entry next open, ATR stop always set"),
                notes=(f"{bid} research cell (UNWIRED). Wiring = pooled PFnet > 1.00 into View 4, real entry gated by "
                       "View 1 viability. Viability derived at read time."),
            ))
            seen.add(tag)
        except Exception:
            continue
    return out
