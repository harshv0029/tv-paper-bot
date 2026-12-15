"""B-2016: (C) the highest current RSS since boot is recorded with its IST time and the stages in flight;
(B) the long 1h swing pass downloads ONE hourly frame per symbol (150d) and the 60d cells read its last 60 days."""
import pandas as pd

import main


def _hourly(start, days, tz="Asia/Kolkata"):
    start = pd.Timestamp(start)
    start = start.tz_convert(tz).tz_localize(None) if start.tzinfo else start
    day0 = start.normalize()
    stamps = [d + pd.Timedelta(hours=h, minutes=15) for d in pd.date_range(day0, periods=days, freq="D") for h in range(9, 16)]
    idx = pd.DatetimeIndex(stamps).tz_localize(tz)
    return pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 1000}, index=idx)


def test_peak_records_time_and_active_stages(monkeypatch):
    monkeypatch.setattr(main, "_RSS_PEAK", {"mb": None, "ist": None, "stages": [], "prefetch_active": 0})
    monkeypatch.setattr(main, "_STAGE_ACTIVE", {})
    with main._stage_rss("swing_long_1h"):
        main._note_rss_peak(1740.0)
    p = main._RSS_PEAK
    assert p["mb"] == 1740.0 and p["stages"] == ["swing_long_1h"] and p["ist"].endswith("IST")
    main._note_rss_peak(1200.0)  # a lower reading never replaces the peak
    assert main._RSS_PEAK["mb"] == 1740.0
    assert main._STAGE_ACTIVE["swing_long_1h"] == 0  # stage released after the block


def test_current_rss_feeds_the_peak(monkeypatch):
    monkeypatch.setattr(main, "_RSS_PEAK", {"mb": None, "ist": None, "stages": [], "prefetch_active": 0})
    mb = main._current_rss_mb()
    if mb is not None:
        assert main._RSS_PEAK["mb"] == mb


def test_last_days_slice_keeps_only_last_60_days():
    now = pd.Timestamp("2026-12-15 06:00", tz="UTC")
    df = _hourly("2026-07-10", 158)
    cut = main._last_days_slice(df, 60, now_utc=now)
    assert len(cut) < len(df)
    assert cut.index.min() >= now - pd.Timedelta(days=60)
    assert df[df.index >= now - pd.Timedelta(days=60)].equals(cut)  # same bars as a 60-day window


def test_one_download_per_symbol_when_book_cells_wired(monkeypatch):
    if not main.BOOK_BARS_CELLS:
        monkeypatch.setattr(main, "BOOK_BARS_CELLS", {"x": None})
    now = pd.Timestamp.now(tz="UTC")
    long_df = _hourly((now - pd.Timedelta(days=150)).tz_convert("Asia/Kolkata").floor("h"), 150)
    calls = []

    def fetch(sym, period, interval):
        calls.append(period)
        return long_df

    out = main._swing_1h_long_frame(fetch, "ABC.NS")
    assert calls == [main.BOOK_BARS_PERIOD]
    assert out is not None and len(out) >= 60
    first = pd.Timestamp(out["Date"].iloc[0]).tz_localize("Asia/Kolkata")
    assert first >= now - pd.Timedelta(days=60, hours=1)


def test_falls_back_to_60d_fetch_when_long_frame_is_stale(monkeypatch):
    if not main.BOOK_BARS_CELLS:
        monkeypatch.setattr(main, "BOOK_BARS_CELLS", {"x": None})
    old = _hourly("2026-01-05", 120)
    calls = []

    def fetch(sym, period, interval):
        calls.append(period)
        return old

    out = main._swing_1h_long_frame(fetch, "ABC.NS")
    assert calls == [main.BOOK_BARS_PERIOD, "60d"] and len(out) >= 60


def test_no_book_cells_keeps_the_old_60d_fetch(monkeypatch):
    monkeypatch.setattr(main, "BOOK_BARS_CELLS", {})
    calls = []
    main._swing_1h_long_frame(lambda s, p, i: calls.append(p) or _hourly("2026-01-05", 70), "ABC.NS")
    assert calls == ["60d"]
