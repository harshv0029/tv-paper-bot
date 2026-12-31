"""B-2065: the View 6 real-entry check never re-reads git while a restore attempt is fresh, and its verdict is the same."""
import json
import time

import pytest

import main

STRICT = {"slots": [{"name": "Strict", "enabled": True, "pf_min": 7.0, "min_trades": 5}], "saved_at": 200.0}
LOOSE = [{"name": "Loose", "enabled": True, "pf_min": 1.0, "min_trades": 5}]


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v.db"))
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    main._FNO_OPT_VIAB_GIT_STATE.clear()
    main._FNO_OPT_VIAB_GIT_STATE.update(restored=False, last_push=None)
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1: {"variants": {
        "t": {"n": 9, "pf_net": 3.0, "avg_held_hrs": 0.5, "avg_pct_per_trade": 3.0, "net_pct_sum": 27.0, "net_pnl_inr": 100.0, "cap_weighted_pct": 3.0}}})
    c = main.get_db()
    yield c
    c.close()


def test_failed_git_read_is_not_repeated_by_every_entry_check(db, monkeypatch):
    calls = []

    def rows():
        calls.append(1)
        main._FNO_OPT_VIAB_GIT_STATE["fetch_failed"] = True
        return []
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", rows)
    assert [main._fno_option_viable("t") for _ in range(5)] == [(False, "no_definition")] * 5  # not restored = refused
    assert len(calls) == 1
    t = time.monotonic()
    monkeypatch.setattr(main.time, "monotonic", lambda: t + main.FNO_OPT_VIAB_RETRY_S + 1)
    main._fno_option_viable("t")
    assert len(calls) == 2  # retried after the back-off


def test_held_write_lock_no_longer_blocks_the_check_and_the_stricter_git_rule_still_decides(db, monkeypatch):
    db.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 100.0, 'view6')", (json.dumps(LOOSE),))
    db.commit()
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [STRICT])
    real = main.get_db

    def quick():
        c = real()
        c.execute("PRAGMA busy_timeout=50")
        return c
    monkeypatch.setattr(main, "get_db", quick)
    db.execute("UPDATE fno_option_viability SET saved_by = 'x'")  # the write lock, held as the paper step holds it
    main._fno_opt_viab_restore_tick()  # insert refused: locked
    assert main._FNO_OPT_VIAB_GIT_STATE["restored"] is False
    monkeypatch.setattr(main, "_fno_opt_viab_restore_git", lambda c: pytest.fail("git restore on the entry path"))
    ok, why = main._fno_option_viable("t")
    assert (ok, why) == (False, "no_slot_admits")  # PFnet 3.0: the old local rule (>= 1) would have admitted it
    db.rollback()


def test_pass_start_restores_and_the_entry_check_reads_it(db, monkeypatch):
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [dict(STRICT, slots=LOOSE)])
    main._fno_opt_viab_restore_tick()
    assert main._FNO_OPT_VIAB_GIT_STATE["restored"] is True
    assert main._fno_option_viable("t") == (True, "Loose")
