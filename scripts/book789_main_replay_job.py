"""B-1886: main.py-calling full-universe replay of the books 7/8/9 families (book789.py, re-exported by main.py).

Calls ONLY main.book789_precompute / main.book789_stop / main.book789_exit_reason. Universe =
main._load_nse_universe_from_file() (full NSE list), cost = main.ROUND_TRIP_COST_PCT per round trip, entry at the next
bar open, one position per symbol PER DIRECTION (separate long and short walks, like the buy and short engines), BOTH
directions, every family x variant x param x ATR k (1.5/2.5/4.0) x exit (fixed / tgt2r / trail = the trailing-stop set),
IS/OOS 70/30 by entry time. Same data guard as the other main replays (>= 160 bars, no open <= 0, no |ret| > 40%).
ltcm_relval needs ^NSEI for the same tf (downloaded once; missing = that family has no trades, said in the output).

Env: TF = job: 5m | 15m | 1h | 4h | 1d, optionally sharded "<tf>_s<k>of<N>". SYMBOL_LIMIT caps the universe;
SYNTHETIC=1 = offline smoke (NOT a result). Dispatch via .github/workflows/sector-rotation-backtest.yml
(script=scripts/book789_main_replay_job.py, tf=<job>, results=docs/backtest_data/book789_main_replay_<job>.json).
4h = 1h bars resampled to two IST sessions per day (09:15-12:15, 12:15-15:30).
Output rows: {tag, family, variant, direction, tf, param, atr, exit, hold_bars, metrics{n, pfnet, ..., is, oos,
ret_per_day_pct}}.
"""
import json
import os
import re
import sys
import time
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import book789 as B  # noqa: E402  (constants and tag grammar only; the trade logic is called through main)

BOOKSET = os.environ.get("BOOKSET", "789")  # B-1893: "1012" = books 10/11/12 families (book1012.py), same grid
if BOOKSET == "1012":
    import book1012 as B  # noqa: E402,F811
PRE_FN = "book1012_precompute" if BOOKSET == "1012" else "book789_precompute"
BENCH_FAMS = getattr(B, "BENCH_FAMILIES", ("ltcm_relval",))

IS_FRAC = 0.7
PERIOD = {"1d": "5y", "4h": "730d", "1h": "730d", "15m": "60d", "5m": "60d", "1m": "29d"}  # 1m: Yahoo keeps ~30 days
FETCH = {"4h": "1h"}
BAR_HOURS = {"1d": 6.25, "4h": 3.125, "1h": 1.0, "15m": 0.25, "5m": 5 / 60, "1m": 1 / 60}
MIN_BARS = 160


def parse_job(job):
    m_ = re.fullmatch(r"(1m|5m|15m|1h|4h|1d)(_x)?(?:_s(\d+)of(\d+))?", job or "")
    if not m_:
        raise SystemExit(f"unknown job {job!r}")
    return m_.group(1), int(m_.group(3) or 0), int(m_.group(4) or 1)


def grid(job):
    """B-1905: (k, exit) pairs. "<tf>_x" = only the extended pairs not in the original 3 x 3 grid; 1m (never run before)
    = the whole extended grid; otherwise the original grid."""
    tf = parse_job(job)[0]
    full = [(k, ex) for k in B.ATR_KS_EXT for ex in B.EXITS_EXT]
    if "_x" in job:
        return [(k, ex) for k, ex in full if not (k in B.ATR_KS and ex in B.EXITS)]
    if tf == "1m":
        return full
    return [(k, ex) for k in B.ATR_KS for ex in B.EXITS]


def to_4h(df):
    if df.empty:
        return df
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    idx = idx.tz_convert("Asia/Kolkata")
    d = df.copy()
    d.index = idx
    key = idx.normalize() + pd.to_timedelta(np.where(idx.hour * 60 + idx.minute < 12 * 60 + 15, 9 * 60 + 15,
                                                     12 * 60 + 15), unit="m")
    g = d.groupby(key)
    return pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                         "Close": g["Close"].last(), "Volume": g["Volume"].sum()})


def cells():
    for fam, (variants, pname, pvals) in B.FAMILIES.items():
        for var in variants:
            for pv in pvals:
                yield fam, var, pname, pv


def walk(m, bars, pre, k, side, hold, exit_mode):
    o = bars["Open"]
    n = len(o)
    cand = np.flatnonzero(pre["sig"] == side)
    out, busy = [], -1
    d = "long" if side == 1 else "short"
    for i in cand:
        if i <= busy or i >= n - 2 or pre["eod"][i] or o[i + 1] <= 0:
            continue
        e = int(i) + 1
        ep = float(o[e])
        atr = float(pre["atr"][i])
        stop = m.book789_stop(ep, atr, k, d)
        if stop is None:
            continue
        st = {"stop": stop, "risk": abs(ep - stop), "best": ep, "k_atr": k * atr}
        res, xi = None, None
        for j in range(e, min(n, e + hold)):
            res = m.book789_exit_reason(bars, d, e, ep, st, hold, j, pre, exit_mode)
            if res is not None:
                xi = j
                break
        if res is None:
            xi = n - 1
            res = ("data_end", float(bars["Close"][xi]))
        reason, px = res
        g = (px / ep - 1) if side == 1 else (1 - px / ep)
        out.append((e, xi, g, reason))
        busy = xi
    return out


class Agg:
    """Streaming per-tag stats (no per-trade list: the full universe gives tens of millions of trades)."""

    def __init__(self):
        self.d = {}

    def add(self, key, bucket, reason, net, gross, held):
        for b in ("all", bucket):
            for r in ("*", reason):
                a = self.d.setdefault((key, b, r), [0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0])
                a[0] += 1
                a[1] += net > 0
                a[2 if net > 0 else 3] += net
                a[4 if gross > 0 else 5] += gross
                a[6] += net
                a[7] += gross
                a[8] += held

    @staticmethod
    def _pf(p, q):
        return round(p / -q, 4) if q < 0 else (None if p == 0 else 99.0)

    def metrics(self, key, bucket, reason="*"):
        a = self.d.get((key, bucket, reason))
        if not a:
            return {"n": 0, "win_pct": 0.0, "pfnet": None, "pfgross": None, "avg_net_pct": 0.0, "avg_gross_pct": 0.0,
                    "avg_held_bars": 0.0}
        n = a[0]
        return {"n": n, "win_pct": round(100.0 * a[1] / n, 2), "pfnet": self._pf(a[2], a[3]),
                "pfgross": self._pf(a[4], a[5]), "avg_net_pct": round(100.0 * a[6] / n, 4),
                "avg_gross_pct": round(100.0 * a[7] / n, 4), "avg_held_bars": round(a[8] / n, 2)}

    def reasons(self, key):
        return sorted({r for (k, b, r) in self.d if k == key and b == "all" and r != "*"})


def symbol_rows(m, df, interval, bench, agg, cutoff, pairs):
    cost = m.ROUND_TRIP_COST_PCT / 100.0
    ts = pd.DatetimeIndex(df.index).asi8
    bars = {k: df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")}
    hold = B.HOLD[interval]
    for fam, var, pname, pv in cells():
        pre = getattr(m, PRE_FN)(df, interval, fam, var, pv, bench=bench if fam in BENCH_FAMS else None)
        for k, ex in pairs:
            for side in (1, -1):
                key = B.tag(fam, var, "long" if side == 1 else "short", interval, pname, pv, k, ex)
                for e, xi, g, reason in walk(m, bars, pre, k, side, hold, ex):
                    agg.add(key, "is" if ts[e] < cutoff else "oos", reason, g - cost, g, xi - e + 1)


def keep_frame(df):
    if len(df) < MIN_BARS:
        return False
    o, c = df["Open"].to_numpy(float), df["Close"].to_numpy(float)
    h, lo = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    if (o <= 0).any() or (lo <= 0).any() or (np.abs(c[1:] / c[:-1] - 1) > 0.4).any():
        return False
    # B-1910: no NSE bar trades > 40% from the prior close (circuit bands <= 20%), so an open, high or low that far
    # away is a bad print (Yahoo 1h IITL.NS Sep-2024: a mis-scaled bar gave one +4800% trade that alone carried 4h
    # dp_flash_fade from PFnet ~0.4 to ~4). Same bound as the close check above; drops the frame, never a tuning knob.
    pc = c[:-1]
    return not any((np.abs(x[1:] / pc - 1) > 0.4).any() for x in (o, h, lo))


def cell_metrics(agg, key, bar_hours):
    mt = agg.metrics(key, "all")
    mt["avg_held_hours"] = round(mt["avg_held_bars"] * bar_hours, 3)
    days = max(mt["avg_held_hours"] / 6.25, 1.0)
    mt["ret_per_day_pct"] = round(mt["avg_net_pct"] / days, 4)
    mt["exit_reasons"] = {r: agg.metrics(key, "all", r) for r in agg.reasons(key)}
    mt["is"], mt["oos"] = agg.metrics(key, "is"), agg.metrics(key, "oos")
    return mt


def synthetic_frames(interval, count):
    frames = {}
    step = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 60}.get(interval)
    for s in range(count):
        rng = np.random.default_rng(100 + s)
        if step:
            idx = []
            for d in pd.bdate_range("2026-03-02", periods=40 if step < 60 else 200):
                t0 = pd.Timestamp(d.date()).tz_localize("Asia/Kolkata") + pd.Timedelta(hours=9, minutes=15)
                idx += [t0 + pd.Timedelta(minutes=step * q) for q in range(int(375 / step))]
        else:
            idx = list(pd.bdate_range("2021-01-04", periods=1200))
        n = len(idx)
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
        o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.001, n))
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.003, n)))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.003, n)))
        df = pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": rng.integers(1e4, 1e6, n)},
                          index=pd.DatetimeIndex(idx))
        frames[f"SYN{s}.NS"] = to_4h(df) if interval == "4h" else df
    return frames


def _clean(d, s, multi):
    df = d[s] if multi else d
    if isinstance(df.columns, pd.MultiIndex):
        df = df.droplevel(0, axis=1) if s in df.columns.get_level_values(0) else df.droplevel(1, axis=1)
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna()


def fetch_bench(interval):
    if os.environ.get("SYNTHETIC") == "1":
        fr = synthetic_frames(interval, 1)
        return next(iter(fr.values()))["Close"]
    import yfinance as yf
    try:
        d = _download_1m(yf, ["^NSEI"]) if interval == "1m" else yf.download(
            "^NSEI", period=PERIOD[interval], interval=FETCH.get(interval, interval), auto_adjust=True, progress=False)
        df = _clean(d, "^NSEI", False)
        return (to_4h(df) if interval == "4h" else df)["Close"]
    except Exception as e:
        print("bench fail", e, flush=True)
        return None


def iter_frames(m, interval, shard, nsh, limit):
    if os.environ.get("SYNTHETIC") == "1":
        yield from synthetic_frames(interval, limit or 4).items()
        return
    import yfinance as yf
    syms = sorted(set(m._load_nse_universe_from_file()))
    if limit:
        syms = syms[:limit]
    syms = syms[shard::nsh]
    for b0 in range(0, len(syms), 100):
        batch = syms[b0:b0 + 100]
        try:
            d = _download_1m(yf, batch) if interval == "1m" else yf.download(
                batch, period=PERIOD[interval], interval=FETCH.get(interval, interval), group_by="ticker",
                auto_adjust=True, progress=False, threads=True)
        except Exception as e:
            print("batch fail", b0, e, flush=True)
            continue
        for s in batch:
            try:
                df = _clean(d, s, len(batch) > 1)
            except Exception:
                continue
            yield s, (to_4h(df) if interval == "4h" else df)
        print("batch", b0, "of", len(syms), flush=True)


def _download_1m(yf, syms):
    """Yahoo serves 1m bars for the last ~30 days, at most 8 days per request: 4 windows of 7 days, concatenated."""
    end = pd.Timestamp.now(tz="UTC").normalize() + pd.Timedelta(days=1)
    parts = []
    for w in range(4, 0, -1):
        a, b = end - pd.Timedelta(days=7 * w), end - pd.Timedelta(days=7 * (w - 1))
        try:
            parts.append(yf.download(syms if len(syms) > 1 else syms[0], start=a, end=b, interval="1m",
                                     group_by="ticker", auto_adjust=True, progress=False, threads=True))
        except Exception as e:
            print("1m window fail", w, e, flush=True)
    parts = [p for p in parts if p is not None and len(p)]
    if not parts:
        raise RuntimeError("no 1m data")
    d = pd.concat(parts).sort_index()
    return d[~d.index.duplicated(keep="last")]


def run_job(m, job, frames_iter, bench):
    interval, shard, nsh = parse_job(job)
    pairs = grid(job)
    agg, kept, seen = Agg(), 0, 0
    if bench is not None and len(bench):
        bi = pd.DatetimeIndex(bench.index).asi8
        cutoff = int(bi[0] + IS_FRAC * (bi[-1] - bi[0]))
    else:  # no bench: IS/OOS by the configured lookback (period end = now)
        days = {"5y": 1826, "730d": 730, "60d": 60, "29d": 29}[PERIOD[interval]]
        now = pd.Timestamp.now(tz="UTC")
        cutoff = int((now - pd.Timedelta(days=days * (1 - IS_FRAC))).value)
    for _s, df in frames_iter:
        seen += 1
        if not keep_frame(df):
            continue
        kept += 1
        symbol_rows(m, df, interval, bench, agg, cutoff, pairs)
    rows = []
    for fam, var, pname, pv in cells():
        for k, ex in pairs:
            for d in ("long", "short"):
                t = B.tag(fam, var, d, interval, pname, pv, k, ex)
                rows.append({"tag": t, "family": fam, "variant": var, "direction": d, "tf": interval,
                             "param": {pname: pv}, "atr": k, "exit": ex, "hold_bars": B.HOLD[interval],
                             "metrics": cell_metrics(agg, t, BAR_HOURS[interval])})
    return {"job": job, "tf": interval, "shard": shard, "nshards": nsh, "symbols_seen": seen, "symbols_kept": kept,
            "bench_ok": bench is not None,
            "is_oos_cutoff_utc": str(pd.Timestamp(cutoff, tz="UTC")) if cutoff else None,
            "cost_round_trip_pct": m.ROUND_TRIP_COST_PCT, "synthetic": os.environ.get("SYNTHETIC") == "1",
            "universe_requested": "main._load_nse_universe_from_file()",
            "functions": [f"main.{PRE_FN}", "main.book789_stop", "main.book789_exit_reason"],
            "note": "B-1886 books 7/8/9 families; entry next open; one position per symbol per direction",
            "rows": rows}


def main_():
    import main as m
    job = os.environ.get("TF", "1d")
    interval, shard, nsh = parse_job(job)
    lim = int(os.environ["SYMBOL_LIMIT"]) if os.environ.get("SYMBOL_LIMIT") else None
    t0 = time.time()
    res = run_job(m, job, iter_frames(m, interval, shard, nsh, lim), fetch_bench(interval))
    res["elapsed_s"] = round(time.time() - t0, 1)
    out_dir = os.environ.get("OUT_DIR", os.path.join(ROOT, "docs", "backtest_data"))
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"book{BOOKSET}_main_replay_{job}.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=0, default=str)
    top = sorted((r for r in res["rows"] if r["metrics"]["n"] >= 30), key=lambda x: -(x["metrics"]["pfnet"] or 0))
    for r in top[:25]:
        mt = r["metrics"]
        print(r["tag"], "n", mt["n"], "pfnet", mt["pfnet"], "oos", mt["oos"]["pfnet"], "rpd", mt["ret_per_day_pct"],
              flush=True)
    print("wrote", path, "kept", res["symbols_kept"], "pass", sum(1 for r in top if (r["metrics"]["pfnet"] or 0) > 1),
          "elapsed_s", res["elapsed_s"])
    return path


if __name__ == "__main__":
    main_()
