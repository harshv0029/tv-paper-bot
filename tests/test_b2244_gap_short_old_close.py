"""B-2244: the same-day gap short must not measure its gap against an old close; it skips a stock only after three failed
fetches in a row (user 2026-12-30). Run: pytest tests/test_b2244_gap_short_old_close.py"""
import pandas as pd

import data_fetch
import main

KEY = ("X.NS", "1y", "1d")


def _run(monkeypatch, tries):
    """`tries` = last day of each daily fetch in turn; None = that fetch fails."""
    d5 = pd.DataFrame({"Date": pd.to_datetime(["2026-12-30 09:15"]).tz_localize("Asia/Kolkata"), "Open": [110.0], "Close": [110.0]})
    said, calls = [], []

    def fetch(s, p, i):
        if i != "1d":
            return d5.copy()
        assert KEY not in data_fetch._DATA_CACHE or not calls, "a retry must not read the cached copy"
        last = tries[len(calls)]
        calls.append(last)
        data_fetch._DATA_CACHE[KEY] = (0, None)
        if last is None:
            raise RuntimeError("feed down")
        return pd.DataFrame({"Date": pd.bdate_range(end=last, periods=120), "Open": 100.0, "High": 101.0, "Low": 99.0,
                             "Close": 100.0, "Volume": 1})
    monkeypatch.setattr(main, "fetch_ohlc", fetch)
    monkeypatch.setattr(main, "chan_gap_entry_signal", lambda *a: {"ok": 1})
    monkeypatch.setattr(main, "_remark", lambda *a, **k: said.append(a[2]))
    try:
        return main._chan_gap_short_candidates(["X.NS"], "2026-12-30")[0], said, len(calls)
    finally:
        data_fetch._DATA_CACHE.pop(KEY, None)


def test_candle_there_is_fetched_once(monkeypatch):
    out, said, n = _run(monkeypatch, ["2026-12-29"])
    assert list(out) == ["X.NS"] and said == [] and n == 1


def test_third_fetch_brings_it(monkeypatch):
    out, said, n = _run(monkeypatch, ["2026-12-28", None, "2026-12-29"])
    assert list(out) == ["X.NS"] and said == [] and n == 3


def test_skipped_after_three_in_a_row(monkeypatch):
    for tries in (["2026-12-28"] * 3, [None] * 3):
        out, said, n = _run(monkeypatch, tries)
        assert out == {} and said == ["skipped_daily_candle_missing"] and n == 3
