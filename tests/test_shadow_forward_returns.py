"""B-547 / B-558: forward returns of logged signals."""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import shadow_forward_returns as f  # noqa: E402


def bars():
    idx = pd.DatetimeIndex([d + pd.Timedelta(minutes=555 + 5 * k) for d in pd.date_range("2026-12-01", periods=6, freq="B") for k in range(3)])
    c = [100.0 + i // 3 for i in range(len(idx))]
    return pd.DataFrame({"Open": c, "High": [x + 2 for x in c], "Low": [x - 1 for x in c], "Close": c}, index=idx)


def test_entry_is_the_next_bar_and_short_is_the_mirror():
    ts = pd.Timestamp("2026-12-01 09:16", tz="Asia/Kolkata").timestamp()
    a, b = f.forward(bars(), ts, "long"), f.forward(bars(), ts, "short")
    assert a["entry"] == 100 and a["net1"] == pytest.approx(0.01 - f.COST) and a["net5"] == pytest.approx(0.05 - f.COST)
    assert a["net10"] is None and b["net1"] == pytest.approx(-0.01 - f.COST)
    assert a["mfe"] == pytest.approx(0.07) and a["mae"] == pytest.approx(-0.01) and (b["mfe"], b["mae"]) == (-a["mae"], -a["mfe"])
    assert f.forward(bars(), pd.Timestamp("2027-02-01", tz="Asia/Kolkata").timestamp(), "long") is None


def test_unique_keeps_the_taken_row():
    r = {"day": "d", "strategy_tag": "t", "symbol": "s", "direction": "long"}
    out = f.unique([{**r, "ts": 1, "taken": 0}, {**r, "ts": 2, "taken": 1}, {**r, "ts": 3, "taken": 0}, {**r, "symbol": "x", "ts": 1, "taken": 0}])
    assert len(out) == 2 and [x["taken"] for x in out if x["symbol"] == "s"] == [1]
