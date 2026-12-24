"""B-2197: with Upstash's own month figure known, the bot's own meter no longer pauses the paper and research saves."""
import datetime as dt

import pytest

import main

DAY = "2026-12-24"
PRIOR = {"2026-12-01": [2_000_000_000, 40_000], "2026-12-23": [3_960_000_000, 60_000]}


@pytest.fixture(autouse=True)
def _state(monkeypatch):
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 24, 12, 41))
    monkeypatch.setattr(main, "_upstash_usage_day", DAY)
    monkeypatch.setattr(main, "_upstash_month_prior", dict(PRIOR))
    monkeypatch.setattr(main, "_UPSTASH_OFFICIAL_CACHE", {"at": 0.0, "url": main.UPSTASH_REDIS_REST_URL, "data": None, "error": None})
    monkeypatch.setattr(main, "_UPSTASH_OFFICIAL_BASE", {"day": None, "bytes": None, "ops": None})
    monkeypatch.setattr(main, "_UPSTASH_PAUSE", {"day": "", "paused": False, "since": None, "skipped": {}})
    monkeypatch.setattr(main, "_upstash_closed_day_pause", lambda now=None: False)
    monkeypatch.setattr(main, "_upstash_usage_totals", lambda: ({}, 25_000_000, 1_354))


def _official(b, o=162_000):
    main._UPSTASH_OFFICIAL_CACHE["data"] = {"month_bandwidth_bytes": b, "month_requests": o,
                                            "fetched_at_ist": f"{DAY} 12:41:45 IST"}


KEY = "tv_paper_bot:tbl:mcx_intraday_paper_trades:v1:r0"


def test_paper_save_runs_when_upstash_has_room():
    with pytest.raises(main.UpstashPausedForDay):
        main._upstash_pause_check(KEY)  # 24-Dec live state: own meter budget 0, Upstash's figure not read yet
    assert main._UPSTASH_PAUSE["paused"] is True
    _official(6_920_000_000)
    assert main._upstash_today_budget()[0] == int((9_500_000_000 - 6_920_000_000) / 8)
    main._upstash_pause_check(KEY)  # no raise
    assert main._UPSTASH_PAUSE["paused"] is False
    assert main._upstash_budget_level() == 0


def test_still_pauses_when_the_real_share_is_spent():
    _official(6_920_000_000)
    main._upstash_official_parts()  # baseline of the day
    _official(6_920_000_000 + 330_000_000)
    with pytest.raises(main.UpstashPausedForDay):
        main._upstash_pause_check(KEY)


def test_still_pauses_when_the_month_is_nearly_gone():
    _official(9_600_000_000)  # past the 5% reserve
    assert main._upstash_today_budget()[0] == 0
    with pytest.raises(main.UpstashPausedForDay):
        main._upstash_pause_check(KEY)


def test_own_meter_still_guards_between_official_reads(monkeypatch):
    _official(6_920_000_000)
    monkeypatch.setattr(main, "_upstash_usage_totals", lambda: ({}, 400_000_000, 1_354))
    with pytest.raises(main.UpstashPausedForDay):
        main._upstash_pause_check(KEY)
