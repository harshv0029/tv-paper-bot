"""B-2318 (31-Dec-2026: 12 of 26 five-minute sweeps missed): the tick's own candles are not downloaded twice."""
import inspect
import time

import pandas as pd

import data_fetch
import main

DF = pd.DataFrame({"Close": [1.0]})


def test_an_evicted_frame_is_served_from_the_pins_for_180_seconds(monkeypatch):
    calls = []
    monkeypatch.setattr(data_fetch.yf, "download", lambda *a, **k: calls.append(a) or pd.DataFrame())
    monkeypatch.setattr(data_fetch, "_DATA_CACHE", {})                  # the sweep pushed everything out
    fresh, old = ("AAA.NS", "5d", "5m"), ("BBB.NS", "5d", "5m")
    tok = data_fetch._PINNED_FRAMES.set(data_fetch.pins_like_cache({fresh: (time.time() - 170, DF), old: (time.time() - 185, DF)}))
    try:
        assert data_fetch.fetch_ohlc(*fresh)["Close"].iloc[0] == 1.0 and calls == []
        try:
            data_fetch.fetch_ohlc(*old)
        except Exception:  # noqa: BLE001 - the stub has no candles
            pass
        assert len(calls) == 1                                           # too old for the cache: fetched again, as before
    finally:
        data_fetch._PINNED_FRAMES.reset(tok)


def test_the_tick_pins_its_frames_and_lets_go():
    src = inspect.getsource(main)
    i = src.index("collect=_tick_pins")
    part = src[i:i + 1800]
    assert "pins_like_cache(_tick_pins)" in part and part.index("_PINNED_FRAMES.set") < part.index("_scan_equity_symbol_sync") < part.index("_PINNED_FRAMES.reset")
    assert "_tick_pins.clear()" in part
