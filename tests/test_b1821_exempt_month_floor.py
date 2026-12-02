"""B-1821 (2026-12-02 IST): on day 2 of a month the pro-rata allowance (2/31 of 10 GB = 0.65 GB) was below month use
(0.84 GB, 8% of the limit), so exempt real-money mirrors were refused all afternoon. The allowance now has a 20% floor."""
import datetime as dt

import main


def test_early_month_exempt_writes_allowed(monkeypatch):
    monkeypatch.setattr(main, "_upstash_month_prior", {"2026-12-01": (334_000_000, 6000)})
    assert main._upstash_month_headroom_ok(502_800_000, 7812, now=dt.datetime(2026, 12, 2, 14, 25))


def test_ceiling_still_protects_month(monkeypatch):
    monkeypatch.setattr(main, "_upstash_month_prior", {"2026-12-01": (2_100_000_000, 6000)})
    assert not main._upstash_month_headroom_ok(100_000_000, 10, now=dt.datetime(2026, 12, 2, 14, 25))
    monkeypatch.setattr(main, "_upstash_month_prior", {"2026-12-%02d" % d: (320_000_000, 100) for d in range(1, 30)})
    assert not main._upstash_month_headroom_ok(10, 10, now=dt.datetime(2026, 12, 30, 14, 25))  # 9.28 GB > 90%
