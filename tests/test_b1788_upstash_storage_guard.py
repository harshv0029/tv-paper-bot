"""B-1788 (user 2026-12-01): Upstash storage (250 MB free tier) joins the command/bandwidth pacing: research writes back
off at 70% / 85%. Run: pytest tests/test_b1788_upstash_storage_guard.py"""
import main


def _st(monkeypatch, b):
    monkeypatch.setitem(main._UPSTASH_OFFICIAL_CACHE, "data", None if b is None else {"storage_bytes": b})


def test_storage_levels(monkeypatch):
    monkeypatch.setattr(main, "_upstash_budget_frac", lambda: 0.0)
    for b, want in ((None, 0), (91_000_000, 0), (180_000_000, 1), (220_000_000, 2)):
        _st(monkeypatch, b)
        assert main._upstash_storage_level() == want and main._upstash_budget_level() == want


def test_command_pacing_still_wins(monkeypatch):
    _st(monkeypatch, 91_000_000)
    monkeypatch.setattr(main, "_upstash_budget_frac", lambda: 0.95)
    assert main._upstash_budget_level() == 2


def test_storage_field_parsed():
    class R:
        def __init__(self, j): self.j = j
        def raise_for_status(self): pass
        def json(self): return self.j
    import os
    os.environ.update(UPSTASH_MGMT_EMAIL="e", UPSTASH_MGMT_API_KEY="k")
    try:
        main._UPSTASH_OFFICIAL_CACHE.update(at=0.0, url="")
        url = main.UPSTASH_REDIS_REST_URL or "https://x.upstash.io"
        host = url.split("//")[-1].split("/")[0]
        orig = main.UPSTASH_REDIS_REST_URL
        main.UPSTASH_REDIS_REST_URL = url
        d = main._upstash_official_month(http_get=lambda u: R([{"endpoint": host, "database_id": "d"}]) if u.endswith(
            "databases") else R({"current_storage": 91_000_000, "total_monthly_requests": 472}), now=1e9)
        assert d["storage_bytes"] == 91_000_000 and d["month_requests"] == 472
    finally:
        main.UPSTASH_REDIS_REST_URL = orig
        for k in ("UPSTASH_MGMT_EMAIL", "UPSTASH_MGMT_API_KEY"):
            os.environ.pop(k, None)
        main._UPSTASH_OFFICIAL_CACHE.update(at=0.0, url="", data=None)
