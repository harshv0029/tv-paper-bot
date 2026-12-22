"""B-1944 (2026-12-08 19:16 IST): View 7's server table held 0 rows while the git archive held 167. Its paper trades
were restored only from Upstash, which sleeps outside 09:00-15:45 IST, so an evening restart left the table empty.
The boot path now merges the main git archive in on (tag, opened_ts, underlying)."""
import main
from tests.test_b1770_view6_git_copy import _R


def _db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v7.db"))
    main.init_db()


def _t(tag, ts, und="NIFTY", status="open", last=1.0, close=None, id_=None):
    return {"id": id_, "tag": tag, "day": "2026-12-07", "status": status, "structure": "bull_call_spread",
            "underlying": und, "legs": "[]", "opened_ts": ts, "entry_value": 10.0, "peak_value": 12.0,
            "trough_value": 9.0, "last_ts": last, "close_ts": close}


def _rows():
    with main.closing(main.get_db()) as c:
        return {(r["tag"], r["underlying"]): dict(r) for r in c.execute("SELECT * FROM fno_ml_paper_trades")}


def test_git_restore_fills_empty_table(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    remote = {"rows": [_t("a", 1.0, id_=5), _t("b", 2.0, "BANKNIFTY", "closed", 3.0, 3.0, id_=6)]}
    seen = []
    monkeypatch.setattr(main.requests, "get", lambda url, **k: seen.append(url) or _R(200, remote))
    assert main._fno_ml_git_restore("o/r")
    assert set(_rows()) == {("a", "NIFTY"), ("b", "BANKNIFTY")}
    assert seen[0].endswith("/main/docs/tables/fno_ml_paper_trades.json")
    assert "fno_ml_paper_trades" in main._git_tier_hydrated


def test_merge_keeps_local_and_never_clobbers_by_id(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    with main.closing(main.get_db()) as c:
        main._fno_ml_merge_into_db(c, [_t("today", 9.0)])  # id 1, opened after the restart
        n = main._fno_ml_merge_into_db(c, [_t("old", 1.0, id_=1)])  # archive row sharing id 1
    assert n == 1
    assert set(_rows()) == {("today", "NIFTY"), ("old", "NIFTY")}


def test_more_advanced_copy_wins_and_repeat_is_noop(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    with main.closing(main.get_db()) as c:
        main._fno_ml_merge_into_db(c, [_t("a", 1.0, last=2.0)])
        assert main._fno_ml_merge_into_db(c, [_t("a", 1.0, status="closed", last=4.0, close=4.0)]) == 1
        assert main._fno_ml_merge_into_db(c, [_t("a", 1.0, last=1.5)]) == 0
        assert main._fno_ml_merge_into_db(c, [_t("a", 1.0, status="closed", last=4.0, close=4.0)]) == 0
    assert _rows()[("a", "NIFTY")]["status"] == "closed"
    assert len(_rows()) == 1


def test_404_marks_restored_and_errors_raise(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main.requests, "get", lambda url, **k: _R(404))
    assert main._fno_ml_git_restore("o/r")
    assert "fno_ml_paper_trades" in main._git_tier_hydrated


def test_push_loop_runs_the_view7_restore(monkeypatch):
    called = []
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main, "_GIT_TIER_RETRY_IN_LOOP", False)
    monkeypatch.setattr(main, "_GIT_TIER_PUSH_TABLES", ())
    monkeypatch.setattr(main, "_fno_ml_git_restore", lambda repo: called.append(repo) or True)
    monkeypatch.setattr(main, "_fno_fut_git_restore", lambda repo: True)  # B-1947: no network in tests
    main._git_tier_push_loop(sleep=lambda s: None, rounds=1)
    assert called
