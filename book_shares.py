"""B-2368 (user 2027-01-02: "if pfnet greater than 1 then it must be wired for respective category too"): the three buy rules of books 14 and 24 on shares,
held over days. The lists are those of oi_washout.py (bar_lists, setup_lists) on yesterday's finished daily candles; main.py's swing engine buys at
today's live price, sizes, places and protects them as every other swing buy. Stop 4 x ATR14 (fixed), sold after 20 sessions, the entry day being the first.
Replay on the 250 real-money shares: docs/research/books_17_25/sharerep.py. The three short rules lose at share costs and trade stock futures only."""
from __future__ import annotations

import pandas as pd

import book_rules as R
import oi_washout as W

ATR_N, ATR_K, HOLD = 14, 4.0, 20
SWING = {   # tag -> (list of oi_washout, what the order log says)
    "book24_share__rejectionday__long__1d__atr4d0_h20__v1": "rejection_long",
    "book24_share__failednewlow_downtrend__long__1d__atr4d0_h20__v1": "newlow_long",
    "book14_share__twobar_lo5__long__1d__atr4d0_h20__v1": "twobar_long",
    **R.SHARE}                                                            # B-2376: books 26 to 68
STATE = {"key": None, "lists": {}}


def frame(symbol, df, prev: str):
    """Finished daily candles up to the session `prev`, or None when that one is missing."""
    if df is None or not len(df):
        return None
    day = df["Date"].astype(str).str[:10]
    d = df[(day <= prev).to_numpy()].tail(R.MIN_DAYS + 45)
    if len(d) < 60 or str(d["Date"].iloc[-1])[:10] != prev:
        return None
    c = d["Close"].to_numpy(float)
    return pd.DataFrame({"sym": symbol, "ts": pd.to_datetime(d["Date"].astype(str).str[:10]), "o": d["Open"].to_numpy(float), "h": d["High"].to_numpy(float),
                         "l": d["Low"].to_numpy(float), "c": c, "adj": c, "v": d["Volume"].to_numpy(float) if "Volume" in d else float("nan")})


def atr(d) -> float:
    pc = d["c"].shift()
    return float(pd.concat([d["h"] - d["l"], (d["h"] - pc).abs(), (d["l"] - pc).abs()], axis=1).max(axis=1).tail(ATR_N).mean())


def lists(frames: dict, prev: str) -> dict:
    """{tag: [(symbol, atr, why)]} for the session after `prev`."""
    got = {s: d for s, d in ((s, frame(s, df, prev)) for s, df in frames.items()) if d is not None}
    if not got:
        return {t: [] for t in SWING}
    rows, cash = {s: {"sym": s, "atr": atr(d)} for s, d in got.items()}, pd.concat(got.values(), ignore_index=True)
    found = {**W.bar_lists(rows, cash, prev), **W.setup_lists(rows, cash, prev), **{k: [] for k in R.SHARE.values()}}
    try:
        found.update(R.lists(rows, cash, prev, set(R.SHARE.values())))
    except Exception as e:  # noqa: BLE001 - the three older rules do not need a year of candles
        print(f"[BOOK SHARES] books 26 to 68 not judged for {prev}: {type(e).__name__}: {str(e)[:160]}")
    return {t: [(r["sym"], r["atr"], "; " + r["why"]) for r in found[k] if r["atr"] > 0] for t, k in SWING.items()}


def todays(frames: dict, prev: str, today: str) -> dict:
    """lists() once per set of candles: a share whose candle comes late is looked at on a later pass."""
    have = tuple(sorted(s for s, df in frames.items() if df is not None and len(df) and (df["Date"].astype(str).str[:10] == prev).any()))
    if STATE["key"] != (today, have):
        STATE.update(key=(today, have), lists=lists(frames, prev))
    return STATE["lists"]


def stop_price(px: float, a: float) -> float:
    return px - ATR_K * a


SAY = {"rejection_long": "wide day that opened and closed at its top", "newlow_long": "a new low failed in a falling share", "twobar_long": "two-bar reversal at the 5-day low", **{k: R.SAY[k] for k in R.SHARE.values()}}
