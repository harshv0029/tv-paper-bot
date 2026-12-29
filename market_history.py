"""Research market-data store: reader + shared file format (research only; never imported by the live bot, never an entry/SL source).

Bulk data lives as assets of ONE GitHub Release (tag `market-data-v1`), never in git: .git is already ~1.9 GB and Render
clones it. .github/workflows/market-history.yml + scripts/market_history_collect.py write it; this file reads it.

    import market_history as mh
    mh.coverage()                                             # dataset, first / last date, rows
    d = mh.load("1d", start="2021-01-01")                      # whole universe: load ONCE, then groupby("sym")
    n = mh.load("15m", ["^NSEI", "RELIANCE"], start="2026-11-01")
    o = mh.load("fno_nse", "NIFTY", "2023-01-01", "2023-01-31")  # EOD option + future settle, close, OI, volume

Datasets
  1d       daily bars, full NSE universe        idx1d    daily indices, India VIX, commodity proxies
  1h 15m 5m  full universe + indices + proxies   1m       F&O stocks + indices
  fno_nse  NSE F&O EOD (index options + futures, stock futures)   fno_bse  same from BSE (SENSEX / BANKEX options)
  sto_nse  NSE stock options EOD (B-2252): two nearest expiries, strikes within 25% of the stock's future, traded or open
Bars: sym, ts, o, h, l, c, v (+ adj, div, split for daily). Daily ts is a plain date; intraday ts is tz-aware IST.
`c` is Yahoo's Close: split-adjusted, NOT dividend-adjusted. `adj` is also dividend-adjusted.
fno: date, sym, typ (IDF/IDO/STF/STO), exp, strike, cp, o, h, l, c, settle, vol, oi, doi, und, lot, fmt. `settle` is the
real EOD price to back an implied volatility out of (IV is not in the exchange file). `und` (spot) and `lot` exist only
in the newer UDiFF files; for older dates take the spot from idx1d. `vol` is copied as published in each format
(`fmt` = old / udiff): compare volumes across the format change only after checking the unit.

Limits: the universe is today's listed names, so delisted stocks are missing (survivorship bias). Bars recorded in
docs/intraday (5m from 2026-07-16, proxies) are added wherever the store has no bar. A bar recorded before a later split
is rescaled at read time (`asof` = the day it was fetched) from the split list the 1d dataset keeps.
"""
import glob
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("MARKET_DATA_REPO", "harshv0029/tv-paper-bot")
TAG = "market-data-v1"
CACHE = os.environ.get("MARKET_DATA_CACHE", os.path.join(ROOT, ".market_data_cache"))
ARCHIVE = os.path.join(ROOT, "docs", "intraday")
MANIFEST_TTL_S = 6 * 3600

_DAY = ["sym", "date", "o", "h", "l", "c", "adj", "v", "div", "split", "asof"]
_BAR = ["sym", "ts", "o", "h", "l", "c", "v", "asof"]
_FNO = ["date", "sym", "typ", "exp", "strike", "cp", "o", "h", "l", "c", "settle", "vol", "oi", "doi", "und", "lot", "fmt"]
_FNO_KEY = ["date", "sym", "typ", "exp", "strike", "cp"]
_TEXT = {"sym", "date", "typ", "exp", "cp", "fmt"}


def _spec(cols, key, part):
    return {"cols": cols, "key": key, "part": part}


DATASETS = {
    "1d": _spec(_DAY, ["sym", "date"], "year"),
    "idx1d": _spec(_DAY, ["sym", "date"], "all"),
    "1h": _spec(_BAR, ["sym", "ts"], "month"),
    "15m": _spec(_BAR, ["sym", "ts"], "month"),
    "5m": _spec(_BAR, ["sym", "ts"], "month"),
    "1m": _spec(_BAR, ["sym", "ts"], "month"),
    "fno_nse": _spec(_FNO, _FNO_KEY, "year"),
    "fno_bse": _spec(_FNO, _FNO_KEY, "year"),
    "sto_nse": _spec(_FNO, _FNO_KEY, "month"),  # B-2252
}
INTRADAY = ("1h", "15m", "5m", "1m")


# ------------------------------------------------------------------------------------------------- file format
def asset_name(dataset, part):
    return f"{dataset}__{part}.csv.gz"


def manifest_name(dataset):
    return f"manifest__{dataset}.json"


def dates_of(dataset, df):
    """YYYY-MM-DD (IST for intraday) of every row."""
    if dataset in INTRADAY:
        return pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d")
    return df["date"]


def part_of(dataset, dates):
    kind = DATASETS[dataset]["part"]
    if kind == "all":
        return pd.Series("all", index=dates.index)
    return dates.str[:4 if kind == "year" else 7]


def read_part(path, dataset):
    """Reads a stored file. Raises on a truncated / corrupt gzip or a wrong header, so it can never pass for empty data."""
    cols = DATASETS[dataset]["cols"]
    nums = [c for c in cols if c not in _TEXT]
    df = pd.read_csv(path, compression="gzip", dtype={c: "category" for c in cols if c in _TEXT},
                     keep_default_na=False, na_values={c: [""] for c in nums})
    if list(df.columns) != cols:
        raise ValueError(f"{path}: unexpected columns {list(df.columns)}")
    for c in cols:
        if c in _TEXT:
            df[c] = df[c].astype(object)
    return df


def write_part(path, df):
    tmp = path + ".part"
    with open(tmp, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", compresslevel=6, mtime=0) as gz:
        df.to_csv(gz, index=False)
    os.replace(tmp, path)


def merge(old, new, dataset):
    """Union of the stored and fetched rows, one row per key, newest wins. Raises rather than lose a stored key."""
    spec = DATASETS[dataset]
    frames = [f[spec["cols"]] for f in (old, new) if f is not None and len(f)]
    if not frames:
        return pd.DataFrame(columns=spec["cols"])
    out = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    out = out.drop_duplicates(spec["key"], keep="last").sort_values(spec["key"], kind="stable").reset_index(drop=True)
    if old is not None and len(out) < len(old):
        raise ValueError(f"{dataset}: merge would shrink {len(old)} -> {len(out)} rows")
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------- download
_fetched = set()  # assets downloaded by this process (a manifest can lag its files for a moment during a collector run)


def _download(name, dest):
    """Release asset -> dest, atomically. The repo is public, so plain https works; gh is the fallback."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f"{dest}.{os.getpid()}.dl"
    try:
        # <name>.tmp exists alone only if the collector died between its delete and rename steps
        for cand in (name, name + ".tmp"):
            try:
                url = f"https://github.com/{REPO}/releases/download/{TAG}/{cand}"
                with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
                    for b in iter(lambda: r.read(1 << 20), b""):
                        f.write(b)
                os.replace(tmp, dest)
                return True
            except Exception as e:  # noqa: BLE001
                err = e
        try:
            r = subprocess.run(["gh", "release", "download", TAG, "-R", REPO, "-p", name, "-O", tmp, "--clobber"],
                               capture_output=True, text=True, timeout=900)
            if r.returncode == 0:
                os.replace(tmp, dest)
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        print(f"market_history: {name} not downloaded ({err})", file=sys.stderr)
        return False
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def manifest(dataset, refresh=False):
    """The dataset's manifest ({} when the store cannot be reached and nothing is cached)."""
    path = os.path.join(CACHE, manifest_name(dataset))
    if refresh or not os.path.exists(path) or time.time() - os.path.getmtime(path) > MANIFEST_TTL_S:
        _download(manifest_name(dataset), path)
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _part_path(dataset, part, info):
    name = asset_name(dataset, part)
    path = os.path.join(CACHE, name)
    if os.path.exists(path) and (name in _fetched or sha256(path) == info.get("sha256")):
        return path
    if _download(name, path):
        _fetched.add(name)
        return path
    if os.path.exists(path):
        print(f"market_history: using the older cached {name}", file=sys.stderr)
        return path
    raise RuntimeError(f"market_history: {name} is in the manifest but could not be downloaded")


# ------------------------------------------------------------------------------------------------- load
def _archive(dataset, wanted, start, end):
    """Bars already committed under docs/intraday, in the store's schema."""
    out = []
    if dataset == "5m":
        for p in sorted(glob.glob(os.path.join(ARCHIVE, "5m", "*.csv.gz"))):
            day = os.path.basename(p)[:10]
            if (start and day < start) or (end and day > end):
                continue
            d = pd.read_csv(p)
            if wanted:
                d = d[d["sym"].isin(wanted)]
            d["ts"] = pd.to_datetime(d["ts"]).dt.tz_localize("Asia/Kolkata")
            out.append(d)
    if dataset in INTRADAY:
        for p in sorted(glob.glob(os.path.join(ARCHIVE, "proxy", dataset, "*.csv.gz"))):
            stem = os.path.basename(p)[:-7]
            sym = "^" + stem[1:] if stem.startswith("_") else re.sub(r"_F$", "=F", stem)
            if wanted and sym not in wanted:
                continue
            d = pd.read_csv(p)
            d["ts"] = pd.to_datetime(d["ts"], utc=True)
            d["sym"] = sym
            out.append(d)
    out = [d for d in out if len(d)]
    if not out:
        return None
    for d in out:
        d["asof"] = d["ts"].dt.tz_convert("Asia/Kolkata").dt.strftime("%Y%m%d").astype("int64")
        d["ts"] = d["ts"].dt.tz_convert("UTC").dt.as_unit("s").astype("int64")
    return pd.concat(out, ignore_index=True)[_BAR].drop_duplicates(["sym", "ts"], keep="last")


def adjust_splits(df, dates, splits):
    """Rescales bars that were fetched before a later split (asof < ex-date) onto the post-split price scale."""
    present = set(df["sym"].unique())
    first = df["asof"].min() if len(df) else 0
    for sym, ex, ratio in splits:
        if sym not in present or not ratio or int(ex.replace("-", "")) <= first:
            continue
        hit = (df["sym"] == sym) & (df["asof"] < int(ex.replace("-", ""))) & (dates < ex)
        if hit.any():
            for c in ("o", "h", "l", "c"):
                df.loc[hit, c] = df.loc[hit, c] / ratio
            df["v"] = df["v"].astype("float64")
            df.loc[hit, "v"] = df.loc[hit, "v"] * ratio
    return df


def load(dataset, symbol=None, start=None, end=None):
    """Rows of `dataset` for one symbol, a list, or everything (None), start..end inclusive ('YYYY-MM-DD').
    An NSE stock may be given with or without .NS. Each call re-reads the files: load many symbols in one call."""
    spec = DATASETS[dataset]
    start, end = (str(x)[:10] if x is not None else None for x in (start, end))
    wanted = None
    if symbol is not None:
        wanted = {symbol} if isinstance(symbol, str) else set(symbol)
        if dataset not in ("fno_nse", "fno_bse", "sto_nse"):
            wanted |= {s + ".NS" for s in wanted if re.fullmatch(r"[A-Z0-9&\-]+", s)}
    m = manifest(dataset)
    frames = []
    for part, info in sorted(m.get("parts", {}).items()):
        if (start and info["last"] < start) or (end and info["first"] > end):
            continue
        d = read_part(_part_path(dataset, part, info), dataset)
        frames.append(d[d["sym"].isin(wanted)] if wanted else d)
    if not m:
        print(f"market_history: no store manifest for {dataset}; committed archive only", file=sys.stderr)
    old = _archive(dataset, wanted, start, end)
    df = merge(old, pd.concat(frames, ignore_index=True) if frames else None, dataset)
    dates = dates_of(dataset, df) if len(df) else pd.Series(dtype=object)
    keep = pd.Series(True, index=df.index)
    if start:
        keep &= dates >= start
    if end:
        keep &= dates <= end
    df, dates = df[keep].reset_index(drop=True), dates[keep].reset_index(drop=True)
    if dataset.startswith("fno"):
        for c in ("date", "exp"):
            df[c] = pd.to_datetime(df[c])
        return df
    if dataset in INTRADAY:
        if len(df):
            df = adjust_splits(df, dates, manifest("1d").get("splits", []))
        df["ts"] = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
        return df[[c for c in spec["cols"] if c != "asof"]]
    df = df.rename(columns={"date": "ts"})
    df["ts"] = pd.to_datetime(df["ts"])
    return df[[c for c in df.columns if c != "asof"]]


def coverage(refresh=True):
    """Prints and returns what the store holds."""
    rows = []
    for ds in DATASETS:
        m = manifest(ds, refresh=refresh)
        parts = m.get("parts", {}).values()
        rows.append({"dataset": ds, "first": min((p["first"] for p in parts), default="-"),
                     "last": max((p["last"] for p in parts), default="-"), "rows": sum(p["rows"] for p in parts),
                     "mb": round(sum(p["bytes"] for p in parts) / 1e6, 1), "files": len(parts),
                     "status": m.get("status", "not stored yet"), "updated_utc": m.get("updated_utc", "-")})
    out = pd.DataFrame(rows)
    print(out.to_string(index=False))
    return out


if __name__ == "__main__":
    coverage()
