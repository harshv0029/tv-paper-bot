"""B-2093 (user 2026-12-22 yes): a restart never re-opens a Views 8/9 paper trade at a later price."""
import datetime as dt

import main
from scripts import merge_paper_archive as mpa
from tests.test_b1930_view8_view9 import LEGS, NOW, NOW_TS, _setup, _swing
from tests.test_b2092_view89_daily import _db, _rows, _t


def _ts(d, h, m=0):
    return dt.datetime(2026, 12, d, h, m, tzinfo=dt.timezone(dt.timedelta(minutes=330))).timestamp()


def test_no_open_until_the_git_archive_is_merged(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://u.example")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    with main.closing(main.get_db()) as c:
        _swing(c)
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)["opened"] == 0 and not main._FNO_FUT_DECIDED
        main._git_tier_hydrated.add("fno_fut_paper_trades")
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)["opened"] == 3


def test_stale_entry_is_skipped_but_yesterdays_late_entry_opens(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    mon = dt.datetime(2026, 12, 21, 9, 20)  # Monday: the previous trading day is Friday 18-Dec
    assert main._fno_fut_oldest_entry_ts(mon) == _ts(18, 15)
    with main.closing(main.get_db()) as c:
        _swing(c, ts=_ts(18, 14, 59))
        assert main._fno_fut_step(c, now=mon, now_ts=_ts(21, 9, 20))["opened"] == 0
        assert main._FNO_FUT_SKIPS[-1]["reason"] == "skipped_stale_paper_entry"
        c.execute("UPDATE signal_state_swing SET entry_ts = ?", (_ts(18, 15, 20),))
        assert main._fno_fut_step(c, now=mon, now_ts=_ts(21, 9, 20))["opened"] == 3


def test_first_open_wins_the_restore_and_keeps_nothing_of_the_reopen(tmp_path, monkeypatch):
    _db(monkeypatch, tmp_path, [_t("AAA.NS", opened_ts=900.0, fut_entry=450.0, last=999.0, close=999.0, net=-5.0)])
    with main.closing(main.get_db()) as c:
        first = _t("AAA.NS", opened_ts=100.0, fut_entry=400.0, last=200.0)
        assert main._fno_fut_merge_into_db(c, [first]) == 1
        assert main._fno_fut_merge_into_db(c, [dict(first, opened_ts=950.0, fut_entry=460.0, last_ts=2000.0)]) == 0
        assert main._fno_fut_merge_into_db(c, [dict(first, last_ts=300.0)]) == 1  # same open: later copy still wins
    r = _rows()
    r = r[0] if isinstance(r, list) else list(r.values())[0]
    assert r["fut_entry"] == 400.0 and r["status"] == "open" and r["net_inr"] is None


def test_archive_keeps_the_first_open():
    f = ["tag", "src_engine", "symbol", "src_entry_ts"]
    a, b = _t("AAA.NS", opened_ts=100.0), _t("AAA.NS", opened_ts=900.0, last=999.0)
    assert mpa.merge([a], [b], f) == [a] and mpa.merge([b], [a], f) == [a]
    assert mpa.merge([a], [dict(a, last_ts=50.0)], f)[0]["last_ts"] == 50.0  # same open: the server copy as before


def test_restored_open_row_gets_its_tokens_back(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with main.closing(main.get_db()) as c:
        _swing(c)
        main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)
        c.execute("UPDATE fno_fut_paper_trades SET fut_token = NULL, opt_token = NULL")
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS + 60)["marked"] == 3
        got = {(r["fut_token"], r["opt_token"]) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
    assert got == {("F1", None), ("F1", "P400"), ("F1", "P380")} and LEGS["BEL"]["future"]["token"] == "F1"
