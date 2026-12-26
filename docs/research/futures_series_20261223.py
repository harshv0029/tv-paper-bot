"""Roll-aware daily futures series from the store (fno_nse 2021-2026), for the B-2118, B-2131, B-2149 to B-2153, B-2161 and B-2166 tests.
Front = the nearest contract with more than 3 calendar days left. Every day's move is measured inside one contract (against that
contract's own previous settlement), so a roll never shows up as a price change. OHLC are re-based on the joined settlement series.
build() -> {symbol: DataFrame(date, o h l c, vol, oi, doi, s1 s2 s3 (settlements), e1 e2 e3 (expiries), v2 (next-month volume), lot, bad)}"""
import pandas as pd

import fut_combos
import market_history as mh


def build(first=2021, last=2026, min_days=250):
    parts = []
    for y in range(first, last + 1):
        d = mh.load("fno_nse", None, f"{y}-01-01", f"{y}-12-31")
        d = d[d.typ.isin(["STF", "IDF"])][["date", "sym", "exp", "o", "h", "l", "c", "settle", "vol", "oi", "doi", "lot"]].copy()
        parts.append(d)
    return fut_combos.series(pd.concat(parts), min_days)
