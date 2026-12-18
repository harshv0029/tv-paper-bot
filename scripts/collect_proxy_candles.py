"""B-2044 (user 2026-12-18 "more sample, better pfnet n hold time"): records our own 5m / 15m / 1h bars for the research
proxies (gold GC=F, silver SI=F, crude CL=F, natural gas NG=F, Brent BZ=F, NIFTY ^NSEI, SENSEX ^BSESN), one cumulative
gzip CSV per symbol and interval at docs/intraday/proxy/<iv>/<sym>.csv.gz (cols ts,o,h,l,c,v; ts = UTC ISO).
Yahoo keeps only ~60 days of 5m/15m and ~730 days of 1h; recording every trading day lets the MCX and index category
sweeps (scripts/mcx_category_sweep.py fetch -> merge_recorded) test on a history that grows past those caps.
Idempotent: merges and de-duplicates on ts. Research data only; runs on GitHub Actions (no Render / Upstash traffic).
Env: PERIOD_5M / PERIOD_15M / PERIOD_1H (default: backfill 60d/60d/730d when the file is missing, else 5d), SYMS (comma list)."""
import os
import sys

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
DIR = os.path.join(ROOT, "docs", "intraday", "proxy")
DEFAULT_SYMS = ("GC=F", "SI=F", "CL=F", "NG=F", "BZ=F", "^NSEI", "^BSESN")
BACKFILL = {"5m": "60d", "15m": "60d", "1h": "730d"}


def to_rows(df):
    """Yahoo OHLCV frame -> recorder rows (UTC ts)."""
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["Close"])
    idx = pd.DatetimeIndex(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return pd.DataFrame({"ts": [t.strftime("%Y-%m-%dT%H:%M:%SZ") for t in idx],
                         "o": df["Open"].round(4).to_numpy(), "h": df["High"].round(4).to_numpy(),
                         "l": df["Low"].round(4).to_numpy(), "c": df["Close"].round(4).to_numpy(),
                         "v": df["Volume"].fillna(0).astype("int64").to_numpy()})


def merge_write(path, rows):
    """Append rows to the cumulative file, de-duplicated on ts (newest wins), sorted. Returns the row count."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        rows = pd.concat([pd.read_csv(path), rows], ignore_index=True)
    rows = rows.drop_duplicates("ts", keep="last").sort_values("ts")
    rows.to_csv(path, index=False, compression="gzip")
    return len(rows)


def main_run():
    import yfinance as yf
    import mcx_category_sweep as m
    syms = [s for s in (os.environ.get("SYMS") or ",".join(DEFAULT_SYMS)).split(",") if s]
    for iv in ("5m", "15m", "1h"):
        for sym in syms:
            path = m.recorded_path(sym, iv, DIR)
            per = os.environ.get(f"PERIOD_{iv.upper()}") or ("5d" if os.path.exists(path) else BACKFILL[iv])
            try:
                df = yf.download(sym, period=per, interval=iv, auto_adjust=True, progress=False)
            except Exception as e:
                print("fail", sym, iv, e, flush=True); continue
            if df is None or df.empty:
                print("empty", sym, iv, flush=True); continue
            print(sym, iv, per, merge_write(path, to_rows(df)), "rows", flush=True)


if __name__ == "__main__":
    main_run()
