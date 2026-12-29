"""scripts/run_on_store.py: stored bars served in the shape of main.fetch_ohlc and yfinance.download."""
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import run_on_store as r  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    def put(ds, idx, adj=None):
        n = len(idx)
        c = 100 + np.arange(n, dtype=float)
        np.save(tmp_path / f"{ds}_ts.npy", idx.to_numpy("datetime64[ns]").astype("int64"))
        np.save(tmp_path / f"{ds}_v.npy", np.column_stack([c - 1, c + 1, c - 2, c, c * 10]))
        if adj is not None:
            np.save(tmp_path / f"{ds}_adj.npy", c * adj)
        (tmp_path / f"{ds}.json").write_text(json.dumps({"A.NS": [0, n]}))
    put("1d", pd.date_range("2024-01-01", periods=600, freq="B"), adj=0.5)
    put("5m", pd.date_range("2026-12-01 09:15", periods=9, freq="5min"))
    monkeypatch.setattr(r, "BARS", str(tmp_path))
    monkeypatch.setattr(r, "_OPEN", {})


def test_fetch_ohlc_shape_period_and_missing_symbol(store):
    d = r.fetch_ohlc("A.NS", "1y", "1d")
    assert list(d.columns) == ["Date", "Open", "High", "Low", "Close", "Volume"]
    assert d["Date"].iloc[0] >= d["Date"].iloc[-1] - pd.DateOffset(years=1) and d["Close"].iloc[-1] == 699
    with pytest.raises(ValueError):
        r.fetch_ohlc("B.NS", "1y", "1d")


def test_15m_is_built_from_5m_and_carries_ist(store):
    d = r.fetch_ohlc("A.NS", "60d", "15m")
    assert len(d) == 3 and str(d["Date"].dt.tz) == "Asia/Kolkata"
    assert d["Open"].iloc[1] == 102 and d["Close"].iloc[1] == 105 and d["High"].iloc[1] == 106 and d["Volume"].iloc[1] == 3120


def test_yf_download_weekly_dividend_adjusted(store):
    d = r.yf_download(["A.NS", "B.NS"], period="max", interval="1wk")
    assert d.index.name == "Date"  # scripts that call reset_index() need the name yfinance gives
    w = d["A.NS"]
    assert "B.NS" not in d.columns.get_level_values(0) and (w.index.dayofweek == 0).all()
    assert w["Close"].iloc[0] == pytest.approx(104 * 0.5) and w["Open"].iloc[0] == pytest.approx(99 * 0.5)
    assert r.yf_download("A.NS", period="max", interval="1d")["Close"].iloc[0] == pytest.approx(50)
