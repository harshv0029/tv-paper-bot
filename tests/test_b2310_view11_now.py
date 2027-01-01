"""B-2310 (user 2026-12-31: "View 11 does not show buy or sell or hold for live market"): the line for this moment, display only."""
import datetime as dt

import pytest

from tests.test_b2281_indicator15 import candles, eng  # noqa: F401 - eng is a fixture
from tests.test_b2297_view11 import view

ALL = [(m, -.01, .5) for m in range(660, 766, 15)]


def at(h, m, day=31):
    return dt.datetime(2026, 12, day, h, m)


def test_a_fresh_sell_has_its_levels_and_goes_stale_after_ten_minutes(eng):  # noqa: F811
    w = view(eng, "S001.NS", candles("weak", "11:00"), ALL, at(11, 16))["now"]
    assert w["say"] == "SELL" and w["stop"] > w["entry"] > w["target"] and w["candle"] == "11:00 to 11:15"
    assert w["stop"] - w["entry"] == pytest.approx(w["entry"] - w["target"], abs=.02)
    w = view(eng, "S001.NS", candles("weak", "11:00"), ALL, at(11, 26))["now"]
    assert w["say"] == "HOLD" and w["running"] == "SELL" and "Too late" in w["why"]


def test_a_missing_market_check_is_said(eng):  # noqa: F811
    w = view(eng, "S001.NS", candles("weak", "11:00"), [], at(11, 16))["now"]
    assert w["say"] == "CANNOT JUDGE" and "entry" not in w


def test_hold_gives_the_reason(eng):  # noqa: F811
    w = view(eng, "S001.NS", candles("weak", "11:00"), [(660, .01, .1)], at(11, 16))["now"]
    assert w["say"] == "HOLD" and "NIFTY is above its open" in w["why"] and "10%" in w["why"]
    w = view(eng, "S001.NS", candles("weak", "10:00"), [], at(10, 16))["now"]
    assert w["say"] == "HOLD" and "11:15" in w["why"]
    assert "No more signals" in view(eng, "^NSEI", candles("dip", "14:45"), [], at(15, 1))["now"]["why"]


def test_buy_index_and_commodity(eng):  # noqa: F811
    w = view(eng, "S002.NS", candles("dip", "13:15"), now=at(13, 31))["now"]
    assert w["say"] == "BUY" and w["stop"] < w["entry"] < w["target"]
    assert view(eng, "^NSEI", candles("dip", "13:15"), now=at(13, 31))["now"]["say"] == "HOLD"
    w = view(eng, "^NSEI", candles("weak", "11:00"), ALL, at(11, 16))["now"]
    assert w["say"] == "SELL" and w["target"] is None


def test_closed_and_late_prices(eng):  # noqa: F811
    f = candles("weak", "11:00")
    assert view(eng, "S001.NS", f, ALL, at(15, 40))["now"]["say"] == "CLOSED"
    assert view(eng, "S001.NS", f, ALL, at(8, 0))["now"]["say"] == "CLOSED"
    w = view(eng, "S001.NS", f, ALL, at(12, 0))["now"]
    assert w["say"] == "CANNOT JUDGE" and "45 minutes late" in w["why"]
