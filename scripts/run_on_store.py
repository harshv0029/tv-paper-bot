#!/usr/bin/env python3
"""Run any research harness of scripts/ on the shared market-data store instead of Yahoo (B-2084, B-2186).

    python3 scripts/run_on_store.py build 1d 1h 5m idx1d            # once: per-symbol arrays in --bars DIR
    python3 scripts/run_on_store.py run elder_pyramid_research.py --family adds --interval 1h --out out

`--only REGEX` keeps only the variants whose name matches; `--live-list` replays just the stocks the bot scans.
`run` replaces main.fetch_ohlc by a reader of the stored bars and then runs the harness unchanged, so the rules, the cost and
the tags stay the harness's own. 4h is resampled from 1h by the harness itself; 15m is resampled from 5m when only 5m is built.
Daily calls honour the period asked for (5y, 10y ...); intraday calls get every stored bar (longer than Yahoo's 60d / 730d).
A symbol the store does not hold raises, as a failed Yahoo fetch does. Research only: never imported by the live bot."""
import json
import os
import re
import runpy
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
BARS = os.environ.get("STORE_BARS", os.path.join(ROOT, ".market_data_cache", "bars"))
COLS = ("Open", "High", "Low", "Close", "Volume")
_OPEN = {}


def build(dataset, out=None, start=None):
    import market_history as mh
    out = out or BARS
    os.makedirs(out, exist_ok=True)
    d = mh.load(dataset, None, start)
    d = d.dropna(subset=["o", "h", "l", "c"])
    sym = d["sym"].astype("category")
    code = sym.cat.codes.to_numpy()
    ts = d["ts"]
    ts = ts.dt.tz_localize(None) if ts.dt.tz is not None else ts          # wall-clock IST
    ts = ts.to_numpy("datetime64[ns]").astype("int64")
    order = np.lexsort((ts, code))
    code, ts = code[order], ts[order]
    names = list(sym.cat.categories)
    lo = np.searchsorted(code, np.arange(len(names)), "left")
    hi = np.searchsorted(code, np.arange(len(names)), "right")
    np.save(os.path.join(out, f"{dataset}_ts.npy"), ts)
    np.save(os.path.join(out, f"{dataset}_v.npy"), np.column_stack([d[k].to_numpy(float)[order] for k in "ohlcv"]))
    if "adj" in d:
        np.save(os.path.join(out, f"{dataset}_adj.npy"), d["adj"].fillna(d["c"]).to_numpy(float)[order])
    with open(os.path.join(out, f"{dataset}.json"), "w") as f:
        json.dump({s: [int(a), int(b)] for s, a, b in zip(names, lo, hi)}, f)
    print(dataset, "symbols", len(names), "bars", len(ts), pd.Timestamp(ts.min()), pd.Timestamp(ts.max()), flush=True)


def _dataset(dataset):
    if dataset not in _OPEN:
        p = os.path.join(BARS, f"{dataset}.json")
        if not os.path.exists(p):
            _OPEN[dataset] = None
        else:
            _OPEN[dataset] = (json.load(open(p)), np.load(os.path.join(BARS, f"{dataset}_ts.npy"), mmap_mode="r"),
                              np.load(os.path.join(BARS, f"{dataset}_v.npy"), mmap_mode="r"))
    return _OPEN[dataset]


def bars(symbol, dataset, dividend_adjusted=False):
    d = _dataset(dataset)
    if d is None or symbol not in d[0]:
        return None
    a, b = d[0][symbol]
    idx = pd.DatetimeIndex(np.array(d[1][a:b]).astype("datetime64[ns]"))
    df = pd.DataFrame(np.array(d[2][a:b]), columns=COLS, index=idx)
    if dividend_adjusted:
        adj = np.load(os.path.join(BARS, f"{dataset}_adj.npy"), mmap_mode="r")[a:b]
        k = np.where(df["Close"] > 0, adj / df["Close"], 1.0)
        for c in ("Open", "High", "Low", "Close"):
            df[c] = df[c] * k
    return df


def since(period, last):
    p = str(period or "max").lower()
    for unit, kw in (("mo", "months"), ("y", "years"), ("d", "days")):
        if p.endswith(unit) and p[:-len(unit)].isdigit():
            return last - pd.DateOffset(**{kw: int(p[:-len(unit)])})
    return None


def fetch_ohlc(symbol, period="5y", interval="1d"):
    if interval == "1d":
        df = bars(symbol, "1d")
        if df is None:
            df = bars(symbol, "idx1d")
        if df is not None:
            cut = since(period, df.index[-1])
            df = df[df.index >= cut] if cut is not None else df
    else:
        df = bars(symbol, {"60m": "1h"}.get(interval, interval))
        if df is None and interval == "15m" and _dataset("15m") is None:
            df = bars(symbol, "5m")
            if df is not None:
                df = df.resample("15min").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
                df = df.dropna(subset=["Open"])
        if df is not None:
            df = df.tz_localize("Asia/Kolkata")
    if df is None or not len(df):
        raise ValueError(f"No stored data for {symbol} {interval}")
    return df.rename_axis("Date").reset_index()


def yf_download(tickers, period="5y", interval="1d", auto_adjust=True, **kw):
    """yfinance.download: (ticker, field) columns for a list, plain fields for one symbol. Weekly = Monday-labelled weeks of the
    daily bars, like Yahoo's 1wk. Intraday = every stored bar, whatever the period."""
    many = not isinstance(tickers, str)
    got = {}
    for s in (tickers if many else [tickers]):
        if interval not in ("1d", "1wk"):
            try:
                got[s] = fetch_ohlc(s, period, interval).set_index("Date")
            except ValueError:
                pass
            continue
        for ds in ("1d", "idx1d"):
            df = bars(s, ds, auto_adjust)
            if df is not None:
                break
        if df is None or not len(df):
            continue
        cut = since(period, df.index[-1])
        df = df[df.index >= cut] if cut is not None else df
        if interval == "1wk":
            wk = df.index.normalize() - pd.to_timedelta(df.index.dayofweek, unit="D")
            df = df.groupby(wk).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
        got[s] = df
    if not got:
        return pd.DataFrame(columns=list(COLS))
    out = pd.concat(got, axis=1).sort_index() if many else got[tickers]
    out.index.name = "Date" if interval in ("1d", "1wk") else "Datetime"  # the names yfinance gives
    return out


def run(script, argv):
    import data_fetch
    import yfinance
    import main
    main.fetch_ohlc = fetch_ohlc
    data_fetch.fetch_ohlc = fetch_ohlc
    yfinance.download = yf_download
    path = script if os.path.exists(script) else os.path.join(ROOT, "scripts", script)
    only = None
    argv = list(argv)
    if "--only" in argv and "variant_specs" in open(path, encoding="utf-8").read():  # else the script has its own --only
        k = argv.index("--only")
        only = re.compile(argv[k + 1])
        del argv[k:k + 2]
    if "--live-list" in argv:                  # the stocks the bot itself scans, instead of every NSE stock
        argv.remove("--live-list")
        names = [x for x in main.NSE_FULL_UNIVERSE if x.endswith(".NS")]
        main._load_nse_universe_from_file = lambda *a, **k: list(names)
    sys.argv = [path] + argv
    if only is not None:                       # just the variants whose name matches (harnesses with a variant_specs table)
        import importlib
        mod = importlib.import_module(os.path.basename(path)[:-3])
        specs = mod.variant_specs
        mod.variant_specs = lambda *a, **k: [x for x in specs(*a, **k) if only.search(x[0])]
        return mod.main(argv)
    runpy.run_path(path, run_name="__main__")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("build", "run"):
        sys.exit(__doc__)
    if sys.argv[1] == "build":
        for ds in sys.argv[2:]:
            build(ds)
    else:
        run(sys.argv[2], sys.argv[3:])
