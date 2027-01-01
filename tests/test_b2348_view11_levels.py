"""B-2348 (user 1-Jan-2027: "View 11 ... I want SL and target both and max hold time to be mentioned below each buy or sell signal")."""
import datetime as dt
import pathlib

import pytest

import indicator15 as I
import indicator15_chart as V
from tests.test_b2281_indicator15 import candles, eng  # noqa: F401 - eng is a fixture
from tests.test_b2297_view11 import view

ALL = [(m, -.01, .5) for m in range(660, 766, 15)]


def at(h, m):
    return dt.datetime(2026, 12, 31, h, m)


@pytest.mark.parametrize("sym,kind,frame,out,hold,guide", [
    ("S001.NS", "SELL", ("weak", "15:15", "09:15"), "14:45", 210, False), ("^NSEI", "SELL", ("weak", "15:15", "09:15"), "15:15", 240, True),
    ("GC=F", "SELL", ("weak", "15:15", "09:00"), "23:00", 705, True)])
def test_every_signal_has_stop_target_and_longest_hold(eng, sym, kind, frame, out, hold, guide):  # noqa: F811
    a = next(q for q in view(eng, sym, candles(frame[0], frame[1], open_min=frame[2]), ALL)["signals"] if q["side"] == kind)
    assert a["out_by"] == out and a["hold_min"] == hold and a["guide"] is guide                      # signal at the 11:15 close
    assert a["stop"] > a["entry"] > a["goal"] and a["stop"] - a["entry"] == pytest.approx(a["entry"] - a["goal"], abs=.02)
    assert (a["target"] is None) is guide                                                         # the guide never enters the results


def test_a_signal_still_waiting_for_its_candle_has_them_too(eng):  # noqa: F811
    r = view(eng, "S002.NS", candles("dip", "13:15"), now=at(13, 31))
    a, w = r["signals"][-1], r["now"]
    assert a["result"] == "waiting" and "entry" not in a and a["stop"] < a["about"] < a["goal"] and a["out_by"] == "15:00" and a["hold_min"] == 90
    assert w["say"] == "BUY" and w["goal"] == w["target"] and w["out_by"] == "15:00" and w["guide"] is False


def test_index_box_says_guide_and_the_running_line_its_end(eng):  # noqa: F811
    w = view(eng, "^NSEI", candles("weak", "11:00"), ALL, at(11, 16))["now"]
    assert w["target"] is None and w["goal"] < w["entry"] and w["guide"] and w["out_by"] == "15:15"
    w = view(eng, "S001.NS", candles("weak", "11:15"), ALL[:1], at(11, 31))["now"]
    assert w["say"] == "HOLD" and "out by 14:45" in w["why"]


def test_hold_ends_where_the_backtest_and_the_bot_end():
    assert V._last("share", "BUY") + 15 == I.OUT_MIN[I.T_BUY] and V._last("commodity", "SELL") + 15 == I.OUT_MIN[I.T_MCX]


def test_page_writes_them_under_the_signal():
    t = (pathlib.Path(V.__file__).parent / "static" / "trade-view11.html").read_text()
    assert 'id="tags"' in t and "SL ${num(a.stop)}" in t and "Hold max" in t and "<th>Max hold</th>" in t and "Target (guide)" in t
