"""B-2043 S1: NIFTY 50 / SENSEX category sweep (scripts/index_category_sweep.py): NSE session, entry cutoff close - 20,
same-day flatten close - 10 for every family and timeframe, MCX defaults left untouched."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import mcx_category_sweep as m  # noqa: E402
import index_category_sweep as ix  # noqa: E402

_ATTRS = ("SYMS", "DROPPED_SYMS", "POOL_ONLY_SYMS", "SESSION_OPEN_MIN", "SESSION_END_MIN", "INTRADAY_FLAT_MIN", "ENTRY_CUTOFF_MIN",
          "INTRADAY_TFS", "SAME_DAY_ALL", "UNIVERSE", "RUN_REF", "intraday_bounds")


@pytest.fixture
def profile():
    saved = {k: getattr(m, k) for k in _ATTRS}
    ix.apply_index_profile()
    yield
    for k, v in saved.items():
        setattr(m, k, v)


def _day_idx(freq, start="2025-01-06 09:15", end="2025-01-06 15:29"):
    return pd.date_range(start, end, freq=freq)


def test_5m_flat_at_1515_bar_and_no_entry_from_1510():
    idx = _day_idx("5min")
    flat_i, ok = ix.same_day_bounds(idx, "5m")
    assert idx[flat_i[0]].strftime("%H:%M") == "15:15"          # ends 15:20 = close - 10
    assert not ok[list(idx.strftime("%H:%M")).index("15:10")]   # close - 20
    assert ok[list(idx.strftime("%H:%M")).index("15:05")]


def test_1h_flat_at_1415_bar_and_1d_same_bar():
    idx = _day_idx("1h")
    flat_i, _ok = ix.same_day_bounds(idx, "1h")
    assert idx[flat_i[0]].strftime("%H:%M") == "14:15"          # 15:15 bar ends 16:15 > 15:20
    d = pd.date_range("2025-01-06", periods=5, freq="B")
    flat_d, ok_d = ix.same_day_bounds(d, "1d")
    assert list(flat_d) == [0, 1, 2, 3, 4] and ok_d.all()


def test_profile_sets_nse_session_and_restores_mcx(profile):
    assert m.SYMS == {"nifty": "^NSEI", "sensex": "^BSESN"}
    assert m.SESSION_OPEN_MIN == 555 and m.INTRADAY_FLAT_MIN == 920 and m.ENTRY_CUTOFF_MIN == 910
    assert m.SAME_DAY_ALL is True and "1d" in m.INTRADAY_TFS and m.intraday_bounds is ix.same_day_bounds


def test_mcx_defaults_untouched_without_profile():
    assert m.SAME_DAY_ALL is False and m.INTRADAY_FLAT_MIN == 23 * 60 and "1d" not in m.INTRADAY_TFS


def test_swing_family_flattens_same_day_under_profile(profile):
    idx = pd.DatetimeIndex([t for d in pd.date_range("2025-01-06", periods=30, freq="B")
                            for t in pd.date_range(d + pd.Timedelta("9h15min"), d + pd.Timedelta("15h29min"), freq="15min")])
    rng = np.random.default_rng(5)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.003, len(idx))))
    o = np.r_[c[0], c[:-1]]
    df = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.001, "Low": np.minimum(o, c) * 0.999, "Close": c,
                       "Volume": 1.0}, index=idx)
    flag = np.zeros(len(df), bool)
    flag[np.arange(20, len(df) - 1, 9)] = True

    class Fam:
        name, kind = "swingfam", "swing"
    cells = {}
    wrote, _ = m.run_cells(Fam, "v", ("flag", lambda _d: flag), df, "15m", "nifty", "long", [], cells)
    assert wrote
    for t, cell in cells.items():
        assert cell["category"] == m.category("intraday", "long")
        assert cell["avg_held_hrs"] <= 6.25


def test_compact_keeps_only_pooled_gt1():
    out = {"meta": {}, "summary": {}, "skipped": [],
           "pooled": {"a": {"gt1": True, "pfnet": 1.2}, "b": {"gt1": False, "pfnet": 0.9}},
           "cells": {"x": {"pooled_key": "a"}, "y": {"pooled_key": "b"}}}
    c = ix.compact(out)
    assert list(c["pooled_gt1"]) == ["a"] and list(c["cells"]) == ["x"]
