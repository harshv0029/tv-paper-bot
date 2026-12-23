"""B-1902: in-process Render egress meter (bytes sent after gzip, per IST day/month, per path) on /health."""
import datetime as dt

from fastapi.testclient import TestClient

import main


def _ts(y, m, d, hh=12, mm=0):
    # IST wall time -> epoch
    return (dt.datetime(y, m, d, hh, mm) - dt.timedelta(hours=5, minutes=30) - dt.datetime(1970, 1, 1)).total_seconds()


def _reset(monkeypatch):
    monkeypatch.setattr(main, "_EGRESS", {"day": "", "month": "", "day_bytes": 0, "month_bytes": 0, "by_path": {},
                                          "since_ts": _ts(2026, 12, 1, 0, 0)})


def test_counts_roll_over_by_ist_day_and_month(monkeypatch):
    _reset(monkeypatch)
    main._egress_add("/a", 1048576, now=_ts(2026, 12, 14, 10))
    main._egress_add("/b", 524288, now=_ts(2026, 12, 14, 11))
    s = main._egress_summary(now=_ts(2026, 12, 14, 12))
    assert s["day_mb"] == 1.5 and s["month_mb"] == 1.5
    assert s["top_paths_mb_today"][0] == ["/a", 1.0]
    main._egress_add("/a", 1048576, now=_ts(2026, 12, 15, 0, 1))  # new IST day: day resets, month keeps
    s = main._egress_summary(now=_ts(2026, 12, 15, 0, 2))
    assert s["day_mb"] == 1.0 and s["month_mb"] == 2.5 and s["day_ist"] == "2026-12-15"
    main._egress_add("/a", 1048576, now=_ts(2027, 1, 1, 0, 1))  # new month resets both
    assert main._egress_summary(now=_ts(2027, 1, 1, 0, 2))["month_mb"] == 1.0


def test_pace_level_amber_and_red(monkeypatch):
    _reset(monkeypatch)
    main._egress_add("/x", 2 * 1024 * 1048576, now=_ts(2026, 12, 2, 0, 0))  # 2 GB in the first day -> ~62 GB pace
    assert main._egress_summary(now=_ts(2026, 12, 2, 0, 0))["level"] == "AMBER"
    main._egress_add("/x", 24 * 1024 * 1048576, now=_ts(2026, 12, 2, 1, 0))  # 26 GB > 25 GB plan
    assert main._egress_summary(now=_ts(2026, 12, 2, 1, 0))["level"] == "RED"


def test_path_cardinality_is_bounded(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(main, "_RENDER_EGRESS_MAX_PATHS", 3)
    for i in range(6):
        main._egress_add(f"/p{i}", 10, now=_ts(2026, 12, 14))
    assert set(main._EGRESS["by_path"]) == {"/p0", "/p1", "/p2", "(other)"}
    assert main._EGRESS["by_path"]["(other)"] == 30


def test_middleware_counts_gzipped_bytes_and_health_reports(monkeypatch):
    _reset(monkeypatch)
    big = "x" * 50000

    @main.app.get("/__b1902_probe")
    def _probe():
        return {"v": big}

    c = TestClient(main.app)
    r = c.get("/__b1902_probe", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    sent = main._EGRESS["by_path"].get("/__b1902_probe", 0)
    assert 0 < sent < 5000  # gzip-compressed size, not the ~50 KB JSON
    eg = main._egress_summary()
    assert eg["day_mb"] >= 0 and eg["budget_mb"] == 25 * 1024


def test_health_carries_render_egress():
    import inspect
    assert '"render_egress": _egress_summary()' in inspect.getsource(main.health)


def test_pace_counts_only_the_time_since_the_counter_started(monkeypatch):
    """The counter restarts with the app: 60 MB in 3 hours on the 22nd is about 14 GB a month, not 85 MB (22-Dec-2026)."""
    _reset(monkeypatch)
    main._EGRESS["since_ts"] = _ts(2026, 12, 22, 13)
    main._egress_add("/x", 60 * 1048576, now=_ts(2026, 12, 22, 16))
    assert 14000 < main._egress_summary(now=_ts(2026, 12, 22, 16))["month_pace_mb"] < 15500
