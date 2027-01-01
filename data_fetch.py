"""
Market-data fetch + short in-memory caching (yfinance-backed).

Extracted from main.py as part of the docs/PROJECT_STRUCTURE_PLAN.md Phase 1
module split - pure code motion (bodies/docstrings unchanged from their
original main.py definitions), not a logic change.
"""
import contextvars
import threading
import time

import pandas as pd
import yfinance as yf
from fastapi import HTTPException

_DATA_CACHE: dict[tuple, tuple[float, pd.DataFrame]] = {}
_CACHE_TTL_SECONDS = 180  # re-fetch at most every 3 minutes per (symbol, period, interval)
# B-1968 (user 2026-12-14 "Do the revised 1968"): a frame the 5m bar sweep pinned stays valid for that whole sweep. The
# sweep fetches only after its bar closed and stops at the next bar boundary (BAR_SWEEP_BAR_SECONDS = 300), so a pinned
# frame is never more than one bar old. With the 180 s TTL, a 142 s prefetch left ~40 s of scanning before every frame
# expired and each later symbol re-downloaded from Yahoo one at a time (11:20 IST: 36/187 scanned, ran_out_of_bar).
_PINNED_TTL_SECONDS = 300
# Hard ceiling on live entries, independent of TTL (2026-09-08, Render's
# own "exceeded its memory limit" alert - a SECOND OOM after the
# 2026-09-07 fix below, root-caused differently: TTL pruning only removes
# entries that have gone STALE, so at ~2,661 symbols the cache can still
# legitimately hold up to ~2,661 live DataFrames at once if a full
# round-robin sweep completes inside one TTL window - not unbounded
# growth over time, but a real worst-case working set the TTL alone
# doesn't cap. This forces a hard ceiling regardless of TTL timing: once
# over the cap, evict the OLDEST entries first (same "expired-first"
# spirit as the TTL prune) until back under it. ~400 covers the biggest
# batch this app draws in one go (SCHEDULER_ENTRY_SCAN_BATCH_SIZE, plus
# open positions, plus interactive chart/backtest calls) with headroom,
# without still holding a stale-but-not-yet-expired copy of the entire
# watchlist.
_MAX_CACHE_ENTRIES = 400
# B-1419: the scheduler prefetches a tick's symbols from a thread pool, so the
# cache dict is read and pruned by several threads at once. The lock covers
# only dict access, never the network call.
_CACHE_LOCK = threading.RLock()
# B-1422: at most this many Yahoo downloads (fetch + pandas parse) run at once across every caller (swing
# prefetch pool, scan-tick prefetch, 5m-bar sweep). Eight parallel parses starved the event loop's thread of the
# GIL for 16.7 s on 29-Oct 13:51 IST (watchdog), so total download concurrency is capped, not per pool.
_YF_MAX_CONCURRENT = 4
_FETCH_SLOTS = threading.BoundedSemaphore(_YF_MAX_CONCURRENT)
# yfinance >= 1.x keeps per-call download state (multi._DownloadCtx); older
# versions share module globals (shared._DFS) across calls, so serialize there.
_YF_CALL_LOCK = None
try:
    import yfinance.multi as _yf_multi
    if not hasattr(_yf_multi, "_DownloadCtx"):
        _YF_CALL_LOCK = threading.Lock()
except Exception:  # noqa: BLE001
    _YF_CALL_LOCK = threading.Lock()


# B-1419 (live 30-Oct 12:04 IST: sweep ran_out_of_bar, 71/187 scanned): the 5m-bar sweep prefetches ~200 symbols x
# 2 bar sizes (~400 frames) into a cache capped at _MAX_CACHE_ENTRIES (400), shared with the tick, swing and F&O
# fetches. Oldest-first eviction dropped exactly the next symbols the sweep was about to scan, and each inline
# re-download evicted the one after it, so nearly every scanned symbol waited on Yahoo again (~1.2 s/symbol). The
# sweep now pins its own prefetched frames for its own scan: task-scoped (a ContextVar, copied into
# asyncio.to_thread workers), same key and same TTL as the shared cache, released when the sweep ends. Other callers
# never see the pins, so their data freshness is unchanged.
_PINNED_FRAMES: contextvars.ContextVar = contextvars.ContextVar("data_fetch_pinned_frames", default=None)


def cache_entry_time(symbol: str, period: str, interval: str):
    """Fetch time of the shared cache entry for this key, or None."""
    with _CACHE_LOCK:
        hit = _DATA_CACHE.get((symbol, period, interval))
    return hit[0] if hit else None


_DERIVE_MINUTES = {"15m": 15}  # B-2058: bar sizes built from the 5m frame of the same period, not a 2nd Yahoo download


def resample_from_5m(df5: pd.DataFrame, interval: str) -> pd.DataFrame:
    """B-2058: an NSE `interval` frame built from a 5m frame (fetch_ohlc's shape: a Date column, then OHLCV).
    Bars are left-labelled and anchored to midnight, so 15m bars start 09:15, 09:30, ... like Yahoo's; the last
    (forming) bar aggregates the 5m bars seen so far, as Yahoo's forming 15m bar does."""
    minutes = _DERIVE_MINUTES[interval]
    d = df5.set_index("Date")
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    for col in d.columns:
        if col not in agg:
            agg[col] = "sum" if col == "Volume" else "last"
    out = d.resample(f"{minutes}min", label="left", closed="left", origin="start_day").agg(agg)
    out = out.dropna(subset=["Open", "High", "Low", "Close"])
    out.index.name = "Date"
    return out.reset_index()


def put_cache(symbol: str, period: str, interval: str, df: pd.DataFrame, ts: float) -> None:
    """B-2058: store a derived frame under its own key with the source frame's fetch time (same expiry)."""
    with _CACHE_LOCK:
        _DATA_CACHE[(symbol, period, interval)] = (ts, df)


def _prune_multitasking_tasks() -> int:
    """Memory leak fix (live 30-Oct-2026, ~52k dead Thread objects at 1.68 GB RSS): yf.download(threads=True) runs
    through the `multitasking` package, which appends every Thread it makes to the global config["TASKS"] list and
    never removes it. Our calls now pass threads=False; this drops any finished task some other caller left behind.
    Returns how many were dropped. Never raises."""
    try:
        import multitasking as _mt
        tasks = _mt.config.get("TASKS")
        if not tasks:
            return 0
        alive = [t for t in list(tasks) if t.is_alive()]
        n = len(tasks) - len(alive)
        if n:
            tasks[:] = alive
        return n
    except Exception:  # noqa: BLE001
        return 0


def pins_like_cache(collected: dict) -> dict:
    """B-2318: prefetched frames as pins that expire exactly when the shared cache's copy would (180 s, not the sweep's 300 s)."""
    early = _PINNED_TTL_SECONDS - _CACHE_TTL_SECONDS
    return {k: (ts - early, df) for k, (ts, df) in collected.items()}


def fetch_ohlc(symbol: str, period: str, interval: str) -> pd.DataFrame:
    """Fetches OHLC data, cached briefly in memory so a sweep of many strategy
    params against the same symbol/period/interval only hits Yahoo Finance once,
    not once per combination.

    2026-09-07: also prunes any cache entry past its TTL on every call.
    Found live as the root cause of a Render OOM crash (Render's own email
    alert; "all live trades vanished with all closed trades too" on the
    restart that followed) - _DATA_CACHE entries were NEVER removed, only
    ever overwritten by a fresh fetch of the exact same key. A stale entry
    was already useless (the TTL check above never returns it as a hit),
    it just wasn't being freed - so the dict grew for the entire life of
    the process. Harmless at the old ~103-symbol watchlist; got much worse
    once WATCHLIST grew to ~2,644 symbols (2026-09-05/07) - a single
    round-robin rotation alone now touches every one of them, each
    leaving behind a DataFrame that would otherwise sit in memory forever."""
    key = (symbol, period, interval)
    now = time.time()

    pins = _PINNED_FRAMES.get()
    if pins:
        pinned = pins.get(key)
        if pinned and (now - pinned[0]) < _PINNED_TTL_SECONDS:  # B-1968: whole sweep, not the 180 s cache TTL
            return pinned[1].copy()

    with _CACHE_LOCK:
        cached = _DATA_CACHE.get(key)
        if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
            return cached[1].copy()

        # Prune everything past its TTL before adding a new entry - keeps
        # _DATA_CACHE bounded to roughly "what's been fetched in the last TTL
        # window," not "everything ever fetched since the process started."
        expired_keys = [k for k, (ts, _) in _DATA_CACHE.items() if (now - ts) >= _CACHE_TTL_SECONDS]
        for k in expired_keys:
            del _DATA_CACHE[k]

        # Hard cap, on top of the TTL prune above (2026-09-08) - see
        # _MAX_CACHE_ENTRIES' own comment for why TTL pruning alone isn't
        # enough at this watchlist size. Oldest-first eviction, same as a
        # simple LRU by insertion time.
        if len(_DATA_CACHE) >= _MAX_CACHE_ENTRIES:
            oldest_keys = sorted(_DATA_CACHE, key=lambda k: _DATA_CACHE[k][0])
            for k in oldest_keys[: len(_DATA_CACHE) - _MAX_CACHE_ENTRIES + 1]:
                del _DATA_CACHE[k]

    with _FETCH_SLOTS:
        if _YF_CALL_LOCK is not None:
            with _YF_CALL_LOCK:
                df = yf.download(symbol, period=period, interval=interval, progress=False, threads=False)
        else:
            df = yf.download(symbol, period=period, interval=interval, progress=False, threads=False)
    _prune_multitasking_tasks()
    if df.empty:
        raise HTTPException(
            status_code=404,
            detail=f"No data for symbol={symbol!r} period={period!r} interval={interval!r}.",
        )
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.reset_index()
    date_col = "Date" if "Date" in df.columns else "Datetime"
    df = df.rename(columns={date_col: "Date"}).dropna(subset=["Open", "High", "Low", "Close"])
    df = df.reset_index(drop=True)

    with _CACHE_LOCK:
        _DATA_CACHE[key] = (now, df)
    return df.copy()


def get_fx_to_inr(currency: str) -> float:
    """1 unit of `currency` -> this many INR. Live rate (cached like any
    other fetch_ohlc call), not a hardcoded guess - USD/INR moves enough
    that a stale constant would itself become a sizing error."""
    if currency == "INR":
        return 1.0
    if currency == "USD":
        df = fetch_ohlc("INR=X", "5d", "1d")
        return float(df["Close"].iloc[-1])
    raise HTTPException(status_code=400, detail=f"No FX rate wired up for currency={currency!r}")
