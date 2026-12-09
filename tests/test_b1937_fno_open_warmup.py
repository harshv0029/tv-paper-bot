"""B-1937: View 6 5-min / 15-min changes use today's first post-09:15 sample while inside the first window."""
import datetime as dt
import main


def _ts(h, m, s=0, day=(2026, 12, 9)):
    return (dt.datetime(*day, h, m, s) - dt.timedelta(minutes=330) - dt.datetime(1970, 1, 1)).total_seconds()


def test_open_ts():
    assert main._fno_session_open_ts(_ts(9, 17)) == _ts(9, 15)


def test_5m_change_from_open_sample_before_0920():
    hist = {"C": [(_ts(9, 8), 90.0), (_ts(9, 15, 10), 100.0), (_ts(9, 16), 101.0)]}
    pct, frm = main._fno_chg_window(hist, "C", 103.0, _ts(9, 17), 300, 360)
    assert pct == 3.0 and frm == "09:15:10 IST"  # pre-open 09:08 sample never used


def test_no_base_when_sample_too_young_or_after_window():
    hist = {"C": [(_ts(9, 15, 30), 100.0)]}
    assert main._fno_chg_window(hist, "C", 103.0, _ts(9, 16), 300, 360) == (None, None)  # 30 s old
    assert main._fno_chg_window(hist, "C", 103.0, _ts(9, 22), 300, 360) == (None, None)  # past 09:20: normal rule
    assert main._fno_chg_window(hist, "C", 103.0, _ts(9, 18), 3600, 3700) == (None, None)  # 1-h window untouched


def test_previous_day_sample_never_a_base():
    hist = {"C": [(_ts(15, 29, day=(2026, 12, 8)), 100.0)]}
    assert main._fno_chg_window(hist, "C", 103.0, _ts(9, 17), 300, 360) == (None, None)


def test_15m_detail_uses_open_sample(monkeypatch):
    monkeypatch.setattr(main, "_FNO_PX_HIST", {"C": [(_ts(9, 15, 5), 50.0)]})
    out = main._fno_chg15_detail("C", 55.0, _ts(9, 25))
    assert out["chg15_pct"] == 10.0 and out["chg15_base_price"] == 50.0


def test_normal_base_wins_after_window():
    hist = {"C": [(_ts(9, 15, 5), 50.0), (_ts(9, 20), 60.0)]}
    pct, _ = main._fno_chg_window(hist, "C", 66.0, _ts(9, 25), 300, 360)
    assert pct == 10.0
