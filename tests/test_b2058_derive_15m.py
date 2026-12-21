"""B-2058 (5m sweep over its 300 s budget; prefetch 119-150 s): the bar-sweep prefetch builds 15m frames from the
5m download instead of a second Yahoo download, with bars anchored like Yahoo's (09:15, 09:30, ...)."""
from unittest.mock import patch

import pandas as pd

import data_fetch
import main


def _five_min(n=9, start="2026-12-21 09:15"):
    idx = pd.date_range(start, periods=n, freq="5min", tz="Asia/Kolkata")
    return pd.DataFrame({"Date": idx, "Open": range(100, 100 + n), "High": [x + 2 for x in range(100, 100 + n)],
                         "Low": [x - 1 for x in range(100, 100 + n)], "Close": [x + 1 for x in range(100, 100 + n)],
                         "Volume": [10] * n})


def test_resample_matches_15m_bar_rules():
    out = data_fetch.resample_from_5m(_five_min(8), "15m")  # 09:15..09:50 -> 09:15, 09:30, 09:45 (forming, 2 bars)
    assert [t.strftime("%H:%M") for t in out["Date"]] == ["09:15", "09:30", "09:45"]
    first = out.iloc[0]
    assert (first["Open"], first["High"], first["Low"], first["Close"], first["Volume"]) == (100, 104, 99, 103, 30)
    last = out.iloc[-1]
    assert (last["Open"], last["Close"], last["Volume"]) == (106, 108, 20)


def test_resample_skips_overnight_gap():
    two_days = pd.concat([_five_min(3, "2026-12-18 15:15"), _five_min(3, "2026-12-21 09:15")], ignore_index=True)
    out = data_fetch.resample_from_5m(two_days, "15m")
    assert [t.strftime("%m-%d %H:%M") for t in out["Date"]] == ["12-18 15:15", "12-21 09:15"]


def test_prefetch_downloads_5m_only_and_pins_derived_15m():
    calls = []

    def fake(symbol, period, interval):
        calls.append(interval)
        return _five_min(6)
    pinned = {}
    with patch.object(main, "fetch_ohlc", side_effect=fake):
        st = main._prefetch_tick_ohlc_impl(["AAA.NS", "BBB.NS"], intervals=["5m", "15m"], collect=pinned, timeout=30)
    assert calls == ["5m", "5m"]
    assert ("AAA.NS", "5d", "15m") in pinned and len(pinned[("AAA.NS", "5d", "15m")][1]) == 2
    assert st["ok"] == 4 and st["failed"] == 0
    assert data_fetch.cache_entry_time("AAA.NS", "5d", "15m") is not None


def test_switch_off_downloads_both():
    calls = []
    with patch.object(main, "BAR_PREFETCH_DERIVE_15M", False), \
         patch.object(main, "fetch_ohlc", side_effect=lambda s, p, i: calls.append(i) or _five_min(3)):
        main._prefetch_tick_ohlc_impl(["AAA.NS"], intervals=["5m", "15m"], timeout=30)
    assert sorted(calls) == ["15m", "5m"]
