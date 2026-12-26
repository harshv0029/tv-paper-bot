"""B-2206: a daily frame downloaded before today's bar existed is asked again the same day (MCX and index)."""
import datetime as dt

import pandas as pd

import main


def _frame(*days):
    return pd.DataFrame({"Close": range(len(days))}, index=pd.to_datetime(list(days)))


def test_daily_frame_is_asked_again_until_todays_bar_is_there(monkeypatch):
    monkeypatch.setattr(main, "_DATA_CACHE", {})
    cache, calls = {}, []
    frames = [_frame("2026-12-22", "2026-12-23"), _frame("2026-12-22", "2026-12-23", "2026-12-24")]

    def at(h, m):
        now = dt.datetime(2026, 12, 24, h, m)
        step = main._ip_refetch_min(cache, "NG=F", "1d", now, 1440)
        return main._ip_frame_cached(cache, "NG=F", "1d", now, *main._ip_bar_bucket(now, step, 540),
                                     lambda s, tf: calls.append(now) or frames[min(len(calls) - 1, 1)], ("k",))

    assert len(at(9, 3)) == 2 and len(calls) == 1
    at(9, 10)
    assert len(calls) == 1                      # same quarter of an hour: no new download
    assert len(at(9, 18)) == 3 and len(calls) == 2
    n = len(calls)
    for m in (35, 50, 59):
        at(10, m)
    assert len(calls) <= n + 1                  # today's bar is known: hourly only


def test_intraday_bars_keep_their_own_step():
    assert main._ip_refetch_min({}, "NG=F", "15m", dt.datetime(2026, 12, 24, 9, 3), 15) == 15
    assert main._ip_refetch_min({}, "NG=F", "4h", dt.datetime(2026, 12, 24, 9, 3), 240) == 240
