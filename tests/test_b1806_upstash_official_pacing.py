import datetime as dt
import main


import pytest


@pytest.fixture(autouse=True)
def _restore():
    saved, base = main._UPSTASH_OFFICIAL_CACHE.get("data"), dict(main._UPSTASH_OFFICIAL_BASE)
    yield
    main._UPSTASH_OFFICIAL_CACHE["data"] = saved
    main._UPSTASH_OFFICIAL_BASE.update(base)


def _set(b, o):
    main._UPSTASH_OFFICIAL_CACHE["data"] = {"month_bandwidth_bytes": b, "month_requests": o}


def test_official_pacing_spreads_what_is_left_b1806():
    main._UPSTASH_OFFICIAL_BASE.update(day=None, bytes=None, ops=None)
    t = dt.datetime(2026, 12, 1, 22, 0)
    _set(1_050_000_000, 16_000)
    assert main._upstash_official_frac(now=t) == 0.0  # baseline taken at the first read of the day
    allow = (0.95 * 10e9 - 1_050_000_000) / 31
    _set(1_050_000_000 + int(allow * 0.5), 16_100)
    assert abs(main._upstash_official_frac(now=t) - 0.5) < 0.01
    _set(1_050_000_000 + int(allow * 1.1), 16_200)
    assert main._upstash_official_frac(now=t) > 1.0  # over today's share -> guard pauses non-critical writes
    # next day: new baseline, fresh (smaller) share
    t2 = t + dt.timedelta(days=1)
    assert main._upstash_official_frac(now=t2) == 0.0
    assert main._UPSTASH_OFFICIAL_BASE["day"] == "2026-12-02"


def test_official_pacing_month_reset_and_unknown_b1806():
    main._UPSTASH_OFFICIAL_BASE.update(day="2027-01-01", bytes=9_000_000_000, ops=400_000)
    _set(5_000_000, 100)  # Upstash month counter reset after the IST baseline was taken
    assert main._upstash_official_frac(now=dt.datetime(2027, 1, 1, 6, 0)) == 0.0
    main._UPSTASH_OFFICIAL_CACHE["data"] = None
    assert main._upstash_official_frac() is None


def test_budget_frac_takes_official_when_larger_b1806(monkeypatch):
    monkeypatch.setattr(main, "_upstash_official_frac", lambda now=None: 3.0)
    assert main._upstash_budget_frac() >= 3.0
    assert main._upstash_budget_level() == 2


def test_official_baseline_waits_for_todays_read_b1807():
    main._UPSTASH_OFFICIAL_BASE.update(day="2026-12-01", bytes=1_000, ops=10)
    main._UPSTASH_OFFICIAL_CACHE["data"] = {"month_bandwidth_bytes": 1_201_727_130, "month_requests": 17_919,
                                            "fetched_at_ist": "2026-12-01 23:54:00 IST"}
    t = dt.datetime(2026, 12, 2, 0, 5)
    assert main._upstash_official_frac(now=t) is None  # yesterday's cached figure never becomes today's baseline
    assert main._UPSTASH_OFFICIAL_BASE["day"] == "2026-12-01"
    main._UPSTASH_OFFICIAL_CACHE["data"] = {"month_bandwidth_bytes": 1_300_000_000, "month_requests": 19_000,
                                            "fetched_at_ist": "2026-12-02 00:06:00 IST"}
    assert main._upstash_official_frac(now=t) == 0.0
    assert main._UPSTASH_OFFICIAL_BASE["bytes"] == 1_300_000_000
