"""B-1787 (user 2026-12-01): India VIX line chart on View 6 with 1D/1W/1M/3M/1Y ranges. Display only.
Run: pytest tests/test_b1787_india_vix_chart.py"""
import json
import pathlib

import pandas as pd

import main

HTML = (pathlib.Path(__file__).resolve().parent.parent / "static" / "trade-view6.html").read_text()


def _df(vals):
    idx = pd.date_range("2026-12-01 03:45", periods=len(vals), freq="5min", tz="UTC")
    return pd.DataFrame({"Close": vals}, index=idx)


def test_yahoo_points_in_ist_and_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_VIX_CACHE", {})
    monkeypatch.setattr(main.yf, "download", lambda *a, **k: calls.append(k) or _df([14.0, 14.5, 14.7]))
    j = main.india_vix_history(range="1w")
    assert j["points"][0] == ["2026-12-01 09:15", 14.0] and j["last"] == 14.7 and j["change_pct"] == 5.0
    assert calls[0]["period"] == "5d" and calls[0]["interval"] == "15m"
    main.india_vix_history(range="1w")
    assert len(calls) == 1  # cached
    assert main.india_vix_history(range="bogus")["range"] == "1d"


def test_day_falls_back_to_the_tape(monkeypatch):
    monkeypatch.setattr(main, "_VIX_CACHE", {})
    monkeypatch.setattr(main.yf, "download", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(main, "_vix_tape_points", lambda day, conn=None: [[day + " 09:15", 13.1], [day + " 09:16", 13.3]])
    j = main.india_vix_history(range="1d")
    assert j["source"].startswith("fno_tape") and j["last"] == 13.3 and j["error"] is None
    j = main.india_vix_history(range="1m")
    assert j["points"] == [] and "no VIX data" in j["error"]


def test_tape_reader(tmp_path, monkeypatch):
    import sqlite3
    c = sqlite3.connect(tmp_path / "t.db")
    main._fno_tape_ensure(c)
    for m, v in (("09:15", 13.0), ("09:16", None), ("09:17", 13.4)):
        c.execute("INSERT INTO fno_tape (day, minute, payload) VALUES (?,?,?)",
                  ("2026-12-01", m, json.dumps({"vix": {"last": v}})))
    assert main._vix_tape_points("2026-12-01", conn=c) == [["2026-12-01 09:15", 13.0], ["2026-12-01 09:17", 13.4]]


def test_page_has_chart_and_range_buttons():
    assert 'id="vixsvg"' in HTML and "/india-vix-history?range=" in HTML
    for k in ("1d", "1w", "1m", "3m", "1y"):
        assert f'["{k}",' in HTML
    assert "loadIndices, loadPaper, loadReal, loadVix"  # B-1857 added loadReal in HTML
