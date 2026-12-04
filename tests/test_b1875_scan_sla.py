"""B-1875 (user 2026-12-04): daily check that every scan pass finishes inside its time budget."""
import datetime as dt
import inspect

import main


def _t(h, m):
    return dt.datetime(2026, 12, 4, h, m)


def test_record_met_missed_coverage_and_day_reset(monkeypatch):
    monkeypatch.setattr(main, "_SCAN_SLA", {"day": None, "engines": {}})
    main._scan_sla_record("equity_5m_bar_sweep", 120, covered=200, total=200, now=_t(10, 5))
    main._scan_sla_record("equity_5m_bar_sweep", 290, covered=150, total=200, now=_t(10, 10))  # ran out of bar
    main._scan_sla_record("equity_5m_bar_sweep", 310, now=_t(10, 15))                          # over budget
    e = main.scan_sla()["engines"]["equity_5m_bar_sweep"]
    assert (e["runs"], e["met"], e["missed"], e["max_s"], e["budget_s"]) == (3, 1, 2, 310.0, 300)
    assert e["worst"][0]["s"] == 310.0 and e["met_pct"] == 33.3 and e["headroom_pct"] < 0
    main._scan_sla_record("equity_5m_bar_sweep", 10, now=dt.datetime(2026, 12, 5, 9, 20))
    assert main._SCAN_SLA["engines"]["equity_5m_bar_sweep"]["runs"] == 1


def test_never_raises_and_hooks_wired():
    main._scan_sla_record("x", "bad")  # swallowed
    assert '_scan_sla_record("scheduler_tick"' in inspect.getsource(main._scheduler_tick)
    assert '_scan_sla_record("equity_5m_bar_sweep"' in inspect.getsource(main._bar_sweep_loop)
    assert '_scan_sla_record("view6_view7_fno_pass"' in inspect.getsource(main._fno_momo_tick_hook)


def test_daily_review_reads_scan_sla():
    assert "/scan-sla" in open(".claude/skills/daily-review/SKILL.md").read()
