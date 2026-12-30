"""Market history collector: fills the research store read by market_history.py. Runs on GitHub Actions only
(.github/workflows/market-history.yml). Touches no live service: no broker, bot host or bot datastore.

Usage: python scripts/market_history_collect.py --dataset 1d|idx1d|1h|15m|5m|1m|fno_nse|fno_bse|sto_nse [--budget-min 280]

HONEST LIMITS
  * Yahoo cannot give 5 years of intraday: 1h goes back 730 days, 15m / 5m 60 days, 1m ~30 days (7 days a request).
    Longer intraday depth accrues only from the first run onward, and a gap longer than those caps is lost for good.
  * Daily goes back to DAILY_START (2016) for names listed today. Delisted names are absent (survivorship bias).
  * Real historical option prices exist here only as end-of-day records from the exchange bhavcopy, not intraday. The
    exchange hosts may refuse GitHub's addresses; that is recorded per host in the manifest and is never worked around.
  * SENSEX options trade on BSE and are not in NSE's file; fno_bse tries BSE's own file (2024 onward).

NEVER LOSE DATA
  * Every write is a union with the stored file. A failed or empty fetch adds nothing. An unreadable stored file, a stored
    file shorter than its manifest says, or a merge that would shrink stops the write of that file and fails the run.
  * Upload goes to <name>.tmp first, its size is checked, only then is the old asset replaced. If the job dies between the
    two steps, the next run renames the .tmp back.
  * Resumable: the manifest holds each symbol's last good fetch (or each F&O date's result), saved at every checkpoint.
"""
import argparse
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import market_history as mh  # noqa: E402

DAILY_START = os.environ.get("DAILY_START") or "2016-01-01"
FNO_START = {"fno_nse": os.environ.get("FNO_START") or "2021-01-01", "fno_bse": "2024-01-01",
             "sto_nse": os.environ.get("FNO_START") or "2021-01-01"}
INDICES = ["^NSEI", "^NSEBANK", "^BSESN", "^INDIAVIX", "NIFTY_FIN_SERVICE.NS", "NIFTY_MID_SELECT.NS", "^NSEMDCP50",
           "^CRSLDX", "^CNXIT", "^CNXAUTO", "^CNXPHARMA", "^CNXFMCG", "^CNXMETAL", "^CNXREALTY", "^CNXENERGY",
           "^CNXPSUBANK", "^CNXINFRA", "^CNXMEDIA"]
PROXIES = ["GC=F", "SI=F", "CL=F", "BZ=F", "NG=F", "HG=F", "ALI=F", "INR=X", "^GSPC", "^VIX", "^TNX"]
# dataset: (batch size, full-history windows, incremental period, longest gap in days the incremental period closes)
YAHOO = {"1d": (100, [{"start": DAILY_START}], "3mo", 80), "idx1d": (20, [{"start": "2000-01-01"}], "3mo", 80),
         "1h": (50, [{"period": "730d"}], "1mo", 25), "15m": (50, [{"period": "60d"}], "1mo", 25),
         "5m": (50, [{"period": "60d"}], "1mo", 25), "1m": (25, None, "5d", 4)}
FLUSH_ROWS = 3_000_000
DEAD_AFTER = 4  # a symbol Yahoo never returned this many times is retried every 5th day only


class RefusedWrite(RuntimeError):
    """A stored file is protected instead of overwritten."""


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def asof_day():
    """IST date whose close a fetch made now has seen (before 09:00 IST = still the previous day)."""
    return (now_utc() + dt.timedelta(hours=5, minutes=30) - dt.timedelta(hours=9)).date()


# ------------------------------------------------------------------------------------------------- release store
def _gh(*args, timeout=1800):
    r = None
    for i in range(3):
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0:
            return r.stdout
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"gh {' '.join(args[:3])} failed: {r.stderr.strip()[:300]}")


class ReleaseStore:
    def __init__(self, repo=mh.REPO, tag=mh.TAG, gh=_gh):
        self.repo, self.tag, self.gh = repo, tag, gh
        self.rid = gh("api", f"repos/{repo}/releases/tags/{tag}", "--jq", ".id").strip()

    def assets(self):
        out = self.gh("api", "--paginate", f"repos/{self.repo}/releases/{self.rid}/assets?per_page=100", "--jq",
                      '.[] | select(.state == "uploaded") | [.id, .size, .name] | @tsv')
        rows = [ln.split("\t") for ln in out.splitlines() if ln.strip()]
        return {n: (i, int(s)) for i, s, n in rows}

    def _rename(self, aid, name):
        self.gh("api", "-X", "PATCH", f"repos/{self.repo}/releases/assets/{aid}", "-f", f"name={name}")

    def get(self, name, dest):
        """False only when the asset truly does not exist; any other failure raises."""
        a = self.assets()
        if name not in a and name + ".tmp" in a:  # an earlier run died between delete and rename
            self._rename(a[name + ".tmp"][0], name)
            a = self.assets()
        if name not in a:
            return False
        self.gh("release", "download", self.tag, "-R", self.repo, "-p", name, "-O", dest, "--clobber")
        if os.path.getsize(dest) != a[name][1]:
            raise RefusedWrite(f"{name}: incomplete download")
        return True

    def put(self, path, name):
        tmp = os.path.join(os.path.dirname(path), name + ".tmp")
        shutil.copyfile(path, tmp)
        try:
            self.gh("release", "upload", self.tag, tmp, "-R", self.repo, "--clobber")
        finally:
            os.remove(tmp)
        a = self.assets()
        if a.get(name + ".tmp", (0, -1))[1] != os.path.getsize(path):
            raise RefusedWrite(f"{name}: uploaded size differs, old asset kept")
        if name in a:
            self.gh("api", "-X", "DELETE", f"repos/{self.repo}/releases/assets/{a[name][0]}")
        self._rename(a[name + ".tmp"][0], name)


class Book:
    """One dataset's stored files + manifest, cached in a work dir during the run."""

    def __init__(self, dataset, store, work):
        self.ds, self.store, self.work = dataset, store, work
        os.makedirs(work, exist_ok=True)
        self.local, self.errors = {}, []
        p = os.path.join(work, mh.manifest_name(dataset))
        self.m = {"dataset": dataset, "parts": {}, "progress": {}}
        if store.get(mh.manifest_name(dataset), p):
            with open(p) as f:
                self.m = json.load(f)

    def part(self, part):
        """Stored rows of a partition (None when it does not exist yet). Refuses anything that looks damaged."""
        name = mh.asset_name(self.ds, part)
        path = os.path.join(self.work, name)
        if part not in self.local:
            self.local[part] = self.store.get(name, path)
        known = self.m["parts"].get(part, {}).get("rows", 0)
        if not self.local[part]:
            if known:
                raise RefusedWrite(f"{name}: manifest says {known} rows but the asset is missing")
            return None
        try:
            df = mh.read_part(path, self.ds)
        except Exception as e:  # noqa: BLE001
            raise RefusedWrite(f"{name}: stored file unreadable ({e})") from e
        if len(df) < known:
            raise RefusedWrite(f"{name}: stored file has {len(df)} rows, manifest says {known}")
        return df

    def write(self, part, rows):
        name = mh.asset_name(self.ds, part)
        path = os.path.join(self.work, name)
        old = self.part(part)
        df = mh.merge(old, rows, self.ds)
        mh.write_part(path, df)
        if len(mh.read_part(path, self.ds)) != len(df):
            raise RefusedWrite(f"{name}: written file does not read back")
        self.store.put(path, name)
        self.local[part] = True
        d = mh.dates_of(self.ds, df)
        self.m["parts"][part] = {"rows": len(df), "bytes": os.path.getsize(path), "first": d.min(), "last": d.max(),
                                 "symbols": int(df["sym"].nunique()), "sha256": mh.sha256(path)}
        print(f"  {name}: {0 if old is None else len(old)} -> {len(df)} rows", flush=True)

    def flush(self, frames, progress):
        """Merges staged frames into their files. `progress` is recorded only if every file was written."""
        ok = True
        if frames:
            new = pd.concat(frames, ignore_index=True)
            for part, g in new.groupby(mh.part_of(self.ds, mh.dates_of(self.ds, new))):
                try:
                    self.write(part, g)
                except Exception as e:  # noqa: BLE001 - protect this file, keep saving the others
                    ok = False
                    self.errors.append(str(e)[:300])
                    self.local.pop(part, None)
                    print("::error::" + str(e)[:300], flush=True)
        if ok:
            self.m["progress"].update(progress)
        self.save()

    def save(self):
        self.m["updated_utc"] = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
        p = os.path.join(self.work, mh.manifest_name(self.ds))
        with open(p, "w") as f:
            json.dump(self.m, f, separators=(",", ":"))
        self.store.put(p, mh.manifest_name(self.ds))


# ------------------------------------------------------------------------------------------------- Yahoo bars
def normalise(df, sym, dataset, asof=None):
    """One symbol's Yahoo frame -> store rows, or None when there is no usable bar."""
    if df is None or df.empty or "Close" not in df:
        return None
    df = df[df["Close"].notna() & (df["Close"] != 0)]
    if df.empty:
        return None
    asof = int((asof or asof_day()).strftime("%Y%m%d"))
    idx = pd.DatetimeIndex(df.index)
    px = {k: df[n].round(4).to_numpy() for k, n in (("o", "Open"), ("h", "High"), ("l", "Low"), ("c", "Close"))}
    vol = df["Volume"].fillna(0).astype("int64").to_numpy()
    if dataset in mh.INTRADAY:
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        return pd.DataFrame({"sym": sym, "ts": idx.as_unit("s").asi8, **px, "v": vol, "asof": asof})

    def col(name, default):
        return df[name].fillna(default).round(6).to_numpy() if name in df else default
    adj = df["Adj Close"].fillna(df["Close"]).round(4).to_numpy() if "Adj Close" in df else px["c"]
    return pd.DataFrame({"sym": sym, "date": idx.strftime("%Y-%m-%d"), **px, "adj": adj, "v": vol,
                         "div": col("Dividends", 0.0), "split": col("Stock Splits", 0.0), "asof": asof})


def yahoo_fetch(syms, interval, **window):
    """{symbol: frame}; symbols missing from the first answer are asked for once more."""
    import yfinance as yf
    out = {}
    for attempt in range(2):
        todo = [s for s in syms if s not in out]
        if not todo:
            break
        if attempt:
            time.sleep(8)
        try:
            d = yf.download(todo, interval=interval, group_by="ticker", auto_adjust=False, actions=interval == "1d",
                            progress=False, threads=8, **window)
        except Exception as e:  # noqa: BLE001
            print("  fetch error", str(e)[:200], flush=True)
            continue
        if d is None or d.empty:
            continue
        for s in todo:
            f = d[s] if isinstance(d.columns, pd.MultiIndex) and s in d.columns.get_level_values(0) else (
                d if len(todo) == 1 and not isinstance(d.columns, pd.MultiIndex) else None)
            if f is not None and f["Close"].notna().any():
                out[s] = f
    return out


def full_windows(dataset):
    if dataset != "1m":
        return YAHOO[dataset][1]
    end = now_utc().date() + dt.timedelta(days=1)  # Yahoo: at most 7 days a request, inside the last 30 days
    return [{"start": str(end - dt.timedelta(days=7 * (i + 1))), "end": str(end - dt.timedelta(days=7 * i))}
            for i in reversed(range(4))]


def rebased_symbols(stored, new):
    """Daily symbols whose stored close / adjusted close no longer matches Yahoo (a split or dividend since)."""
    old = stored[stored["asof"] > stored["date"].str.replace("-", "").astype("int64")]  # skip bars taken the same day
    j = old.merge(new, on=["sym", "date"], suffixes=("", "_n"))
    off = pd.Series(False, index=j.index)
    for c in ("c", "adj"):
        off |= (j[c] - j[c + "_n"]).abs() > 0.006 + 2e-4 * j[c].abs()
    return set(j.loc[off, "sym"])


def plan(dataset, syms, progress, today):
    """(symbols needing only recent bars, symbols needing full history, rarely answered symbols due a retry)."""
    inc, full, dead = [], [], []
    for s in syms:
        p = progress.get(s, {})
        if p.get("ok"):
            gap = (today - dt.date.fromisoformat(p["ok"])).days
            (inc if gap <= YAHOO[dataset][3] else full).append(s)
        elif p.get("fails", 0) < DEAD_AFTER:
            full.append(s)
        elif today.toordinal() % 5 == 0:
            dead.append(s)
    return inc, full, dead


def recent_period(dataset, batch, progress, today):
    """5 days is enough for intraday bars when the last run was within 4 days; daily keeps 3 months to spot rebasing."""
    if dataset in mh.INTRADAY and all((today - dt.date.fromisoformat(progress[s]["ok"])).days <= 4 for s in batch):
        return "5d"
    return YAHOO[dataset][2]


def symbols_for(dataset, store, work):
    with open(os.path.join(ROOT, "docs", "nse_universe.json")) as f:  # the file main._load_nse_universe_from_file reads
        universe = json.load(f)["symbols"]
    if dataset == "1d":
        return universe
    if dataset == "idx1d":
        return INDICES + PROXIES
    if dataset == "1m":
        stocks = [s + ".NS" for s in Book("fno_nse", store, work).m.get("stock_futures", [])]
        if not stocks:
            with open(os.path.join(ROOT, "docs", "nifty200_universe.json")) as f:
                stocks = json.load(f)["symbols"]
        return INDICES + stocks
    return INDICES + PROXIES + universe


def collect_yahoo(book, syms, fetch=yahoo_fetch, deadline=float("inf"), pause=1.0):
    ds, size = book.ds, YAHOO[book.ds][0]
    interval = "1d" if ds == "idx1d" else ds
    daily = ds in ("1d", "idx1d")
    today = asof_day()
    syms = list(dict.fromkeys(syms))
    inc, full, dead = plan(ds, syms, book.m["progress"], today)
    print(f"{ds}: {len(inc)} incremental, {len(full)} full history, {len(dead)} retry", flush=True)
    stored = None
    if daily and inc:
        parts = ["all"] if ds == "idx1d" else [str(today.year - 1), str(today.year)]
        have = [f for f in (book.part(p) for p in parts) if f is not None]
        stored = pd.concat(have, ignore_index=True) if have else None
    jobs = [(mode, g[i:i + size]) for mode, g in (("inc", inc), ("full", full), ("dead", dead))
            for i in range(0, len(g), size)]
    frames, prog, staged, empties, got, held, status = [], {}, 0, 0, 0, [], "ok"

    def rows_of(batch, windows):
        out = {}
        for w in windows:
            for s, f in fetch(batch, interval, **w).items():
                r = normalise(f, s, ds, today)
                if r is not None:
                    out.setdefault(s, []).append(r)
        return {s: pd.concat(v, ignore_index=True) for s, v in out.items()}

    for n, (mode, batch) in enumerate(jobs):
        if time.time() > deadline:
            status = "partial: time budget reached, the next run resumes"
            break
        rows = rows_of(batch, [{"period": recent_period(ds, batch, book.m["progress"], today)}] if mode == "inc" else full_windows(ds))
        if mode == "inc" and stored is not None and rows:
            redo = sorted(rebased_symbols(stored[stored["sym"].isin(rows)], pd.concat(rows.values())))
            again = rows_of(redo, full_windows(ds)) if redo else {}
            for s in redo:
                # Mixing old-scale and new-scale rows would put a false jump in the series: take the whole rebased
                # history or leave the stored rows alone and try again next run.
                first = stored.loc[stored["sym"] == s, "date"].min()
                if s in again and again[s]["date"].min() <= first:
                    rows[s] = again[s]
                else:
                    rows.pop(s)
                    held.append(s)
        for s in batch:
            if s in rows:
                frames.append(rows[s])
                staged += len(rows[s])
                got += 1
                prog[s] = {"ok": str(today)}
            elif s not in held:
                p = dict(book.m["progress"].get(s, {}))
                p["fails"] = p.get("fails", 0) + 1
                prog[s] = p
        empties = 0 if rows or mode == "dead" else empties + 1
        print(f"  batch {n + 1}/{len(jobs)} {mode}: {len(rows)}/{len(batch)} symbols", flush=True)
        if empties >= 4 and fetch(["^NSEI", "RELIANCE.NS"], interval, period="5d"):
            empties = 0  # Yahoo is answering; these symbols simply have no data
        if empties >= 4:
            status = "failed: Yahoo returned nothing for 4 batches in a row (rate limit?)"
            # an outage says nothing about these symbols: do not count it against them
            prog = {s: p for s, p in prog.items() if p.get("ok") == str(today)}
            break
        if staged >= FLUSH_ROWS:
            finish_splits(book, frames)
            book.flush(frames, prog)
            frames, prog, staged = [], {}, 0
        time.sleep(pause)
    book.m["status"] = status
    book.m["report"] = {"asked": len(syms), "answered": got, "rebase_pending": held[:200]}
    finish_splits(book, frames)
    book.flush(frames, prog)
    return status


def finish_splits(book, frames):
    """The 1d manifest carries every split so the reader can rescale intraday bars recorded before it."""
    if book.ds != "1d" or not frames:
        return
    have = {(s, d): r for s, d, r in book.m.get("splits", [])}
    for f in frames:
        for s, d, r in f.loc[f["split"] > 0, ["sym", "date", "split"]].itertuples(index=False):
            have[(s, d)] = float(r)
    book.m["splits"] = [[s, d, r] for (s, d), r in sorted(have.items())]


# ------------------------------------------------------------------------------------------------- F&O bhavcopy
_OLD = {"SYMBOL": "sym", "STRIKE_PR": "strike", "OPTION_TYP": "cp", "OPEN": "o", "HIGH": "h", "LOW": "l", "CLOSE": "c",
        "SETTLE_PR": "settle", "CONTRACTS": "vol", "OPEN_INT": "oi", "CHG_IN_OI": "doi"}
_NEW = {"TckrSymb": "sym", "StrkPric": "strike", "OptnTp": "cp", "OpnPric": "o", "HghPric": "h", "LwPric": "l",
        "ClsPric": "c", "SttlmPric": "settle", "TtlTradgVol": "vol", "OpnIntrst": "oi", "ChngInOpnIntrst": "doi",
        "UndrlygPric": "und", "NewBrdLotQty": "lot"}
_OLD_TYP = {"FUTIDX": "IDF", "OPTIDX": "IDO", "FUTSTK": "STF", "OPTSTK": "STO"}
STO_BAND, STO_EXPIRIES = 0.25, 2  # B-2252: what a stock option test can use; the rest of the file is never traded


def parse_fno(raw, dataset="fno_nse"):
    """Exchange F&O file (zip or csv bytes, old or UDiFF) -> store rows: index options, index futures, stock futures; for
    "sto_nse" the stock options instead."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(next(n for n in z.namelist() if n.lower().endswith(".csv")))
    d = pd.read_csv(io.BytesIO(raw), low_memory=False, skipinitialspace=True)
    d.columns = [str(c).strip() for c in d.columns]
    if "INSTRUMENT" in d.columns:
        out = d.rename(columns=_OLD)
        out["typ"] = d["INSTRUMENT"].astype(str).str.strip().map(_OLD_TYP)
        out["date"] = pd.to_datetime(d["TIMESTAMP"].astype(str).str.title(), format="%d-%b-%Y").dt.strftime("%Y-%m-%d")
        out["exp"] = pd.to_datetime(d["EXPIRY_DT"].astype(str).str.title(), format="%d-%b-%Y").dt.strftime("%Y-%m-%d")
        out["und"], out["lot"], out["fmt"] = float("nan"), float("nan"), "old"
    elif "FinInstrmTp" in d.columns:
        out = d.rename(columns=_NEW)
        out["typ"] = d["FinInstrmTp"].astype(str).str.strip()
        out["date"] = pd.to_datetime(d["TradDt"]).dt.strftime("%Y-%m-%d")
        out["exp"] = pd.to_datetime(d["XpryDt"]).dt.strftime("%Y-%m-%d")
        out["fmt"] = "udiff"
    else:
        raise ValueError(f"not an F&O bhavcopy: {list(d.columns)[:4]}")
    out["sym"] = out["sym"].astype(str).str.strip()
    out = near_stock_options(out) if dataset == "sto_nse" else out[out["typ"].isin(["IDF", "IDO", "STF"])].copy()
    out["cp"] = out["cp"].astype(object).where(out["cp"].isin(["CE", "PE"]), "")
    out["strike"] = pd.to_numeric(out["strike"], errors="coerce").fillna(0.0)
    out.loc[out["cp"] == "", "strike"] = 0.0
    return out[mh.DATASETS["fno_nse"]["cols"]].drop_duplicates(mh.DATASETS["fno_nse"]["key"], keep="last")


def near_stock_options(d):
    """The STO rows of one day's file: two nearest expiries, strike within STO_BAND of the stock's nearest future, and
    traded that day or with open interest (an untraded strike is still needed to mark a position)."""
    f = d[(d["typ"] == "STF") & (pd.to_numeric(d["c"], errors="coerce") > 0)].sort_values("exp").drop_duplicates("sym")
    o = d[d["typ"] == "STO"].copy()
    px = o["sym"].map(f.set_index("sym")["c"].astype(float))
    rank = o.groupby("sym")["exp"].rank(method="dense")
    k, vol, oi = (pd.to_numeric(o[c], errors="coerce").fillna(0.0) for c in ("strike", "vol", "oi"))
    return o[(rank <= STO_EXPIRIES) & ((k / px - 1.0).abs() <= STO_BAND) & ((vol > 0) | (oi > 0))].copy()


NSE_HOSTS = ("nsearchives.nseindia.com", "archives.nseindia.com")
UDIFF_FROM = dt.date(2024, 7, 8)


def fno_paths(dataset, day):
    """[(hosts, path)] in the order to try. NSE changed format on 2024-07-08; 2024 dates try both."""
    if dataset == "fno_bse":
        return [(("www.bseindia.com",), f"download/Bhavcopy/Derivative/BhavCopy_BSE_FO_0_0_0_{day:%Y%m%d}_F_0000.CSV")]
    mon = day.strftime("%b").upper()
    old = (NSE_HOSTS, f"content/historical/DERIVATIVES/{day:%Y}/{mon}/fo{day:%d}{mon}{day:%Y}bhav.csv.zip")
    new = (NSE_HOSTS, f"content/fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip")
    if day >= UDIFF_FROM:
        return [new, old] if day.year == 2024 else [new]
    return [old, new] if day.year == 2024 else [old]


def http_get(url):
    """(status, body); status 0 = no answer."""
    import requests
    try:
        r = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"})
        return r.status_code, r.content
    except requests.RequestException:
        return 0, b""


def collect_fno(book, get=http_get, deadline=float("inf"), pause=1.2, every=60, today=None, start=None):
    today = today or asof_day()
    start = dt.date.fromisoformat(start or FNO_START[book.ds])
    prog, days = book.m["progress"], []
    for i in range((today - start).days + 1):  # newest first; weekends too (Muhurat / special sessions)
        p = prog.get(str(today - dt.timedelta(days=i)))
        if not (isinstance(p, dict) and p.get("s") in ("ok", "none")) and not (p and p.get("n", 0) >= 5):
            days.append(today - dt.timedelta(days=i))
    print(f"{book.ds}: {len(days)} dates to ask for", flush=True)
    hosts, refused, frames, done, status, bad_run = {}, {}, [], {}, "ok", 0
    asked = 0
    for day in days:
        if time.time() > deadline:
            status = "partial: time budget reached, the next run resumes"
            break
        codes, rows = [], None
        for hs, path in fno_paths(book.ds, day):
            for h in hs:
                if refused.get(h, 0) >= 5:
                    continue
                code, body = get(f"https://{h}/{path}")
                asked += 1
                time.sleep(pause)
                if code == 200:
                    try:
                        rows = parse_fno(body, book.ds)
                        if rows.empty or set(rows["date"]) != {str(day)}:
                            rows, code = None, "bad_file"
                    except Exception:  # noqa: BLE001 - an HTML page or broken zip served with 200
                        code = "bad_file"
                refused[h] = 0 if code in (200, 404) else refused.get(h, 0) + (code != "bad_file")
                hosts.setdefault(h, {})
                hosts[h][str(code)] = hosts[h].get(str(code), 0) + 1
                codes.append(code)
                if code in (200, 404):
                    break  # the hosts mirror each other: only a refusal or a bad file is worth the second one
            if rows is not None:
                break
        if rows is not None:
            frames.append(rows)
            done[str(day)] = {"s": "ok", "n": len(rows)}
            bad_run = 0
        elif not codes:
            status = "blocked: every host refused 5 requests in a row"
            break
        elif "bad_file" not in codes and codes.count(404) >= len(fno_paths(book.ds, day)):
            if (today - day).days > 10 or day.weekday() >= 5:
                done[str(day)] = {"s": "none"}
            bad_run = 0
        elif "bad_file" in codes:
            if day.weekday() < 5:
                bad_run += 1
            done[str(day)] = {"s": "bad", "n": (prog.get(str(day)) or {}).get("n", 0) + 1}
            if bad_run >= 15:  # that many weekdays in a row is a block page, not holidays: do not count it
                status = "blocked: 15 weekdays in a row answered with a non-bhavcopy page"
                done = {k: v for k, v in done.items() if v["s"] != "bad"}
                break
        if len(done) >= every:
            book.m["hosts_last_run"] = hosts
            keep_stock_futures(book, frames)
            book.flush(frames, done)
            frames, done = [], {}
    if not hosts and days:
        status = "partial: no request made"
    book.m.update(status=status, hosts_last_run=hosts)
    book.m["report"] = {"requests": asked, "dates_ok": sum(1 for v in prog.values() if v.get("s") == "ok")
                        + sum(1 for v in done.values() if v["s"] == "ok")}
    keep_stock_futures(book, frames)
    book.flush(frames, done)
    return status


def keep_stock_futures(book, frames):
    """Newest day's stock-futures names = the F&O stock list the 1m dataset uses."""
    for f in frames:
        day = f["date"].iloc[0]
        names = sorted(f.loc[f["typ"] == "STF", "sym"].unique())
        if names and day >= book.m.get("stock_futures_day", ""):
            book.m["stock_futures"], book.m["stock_futures_day"] = names, day


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True, choices=list(mh.DATASETS))
    ap.add_argument("--budget-min", type=float, default=280)
    ap.add_argument("--work", default="market_data_work")
    a = ap.parse_args(argv)
    deadline = time.time() + a.budget_min * 60
    store = ReleaseStore()
    book = Book(a.dataset, store, a.work)
    if a.dataset in FNO_START:
        status = collect_fno(book, deadline=deadline)
    else:
        status = collect_yahoo(book, symbols_for(a.dataset, store, a.work), deadline=deadline)
    parts = book.m["parts"].values()
    line = (f"{a.dataset}: {status}; {sum(p['rows'] for p in parts)} rows, {sum(p['bytes'] for p in parts) / 1e6:.0f} MB, "
            f"{min((p['first'] for p in parts), default='-')} .. {max((p['last'] for p in parts), default='-')}; "
            f"report {json.dumps(book.m.get('report'))}; hosts {json.dumps(book.m.get('hosts_last_run', {}))}")
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"- {line}\n" + "".join(f"  - ERROR {e}\n" for e in book.errors))
    if status.startswith("blocked"):
        print(f"::warning::{a.dataset} {status}")  # best effort by design: recorded in the manifest, not a red run
    return 1 if book.errors or status.startswith("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
