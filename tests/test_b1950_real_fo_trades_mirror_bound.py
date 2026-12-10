"""B-1950: the Upstash copy of real_fo_trades (restored on every boot) holds every non-skipped row of any age plus
skipped_* rows of the last _REAL_FO_MIRROR_SKIPPED_DAYS IST days; older skipped rows go once to a per-day archive."""
import datetime as dt
import json
from contextlib import closing

import pytest

import main
from tests.test_generic_table_mirror import _fresh_db, remote  # noqa: F401 (fixture)

TODAY = dt.datetime(2026, 12, 10, 11, 0)


@pytest.fixture
def bounded(remote, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main, "_upstash_del", lambda *k: [remote.pop(x, None) for x in k])
    monkeypatch.setattr(main, "ist_now", lambda: TODAY)
    monkeypatch.setattr(main, "_generic_mirror_tail", {})
    monkeypatch.setattr(main, "_real_fo_archive_state", {"cutoff": None, "days": None})
    return remote


def _row(c, ts, day, leg, status, side="B"):
    c.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, status, detail) VALUES (?, ?, ?, ?, ?, 'x')",
              (ts, day, leg, side, status))


def _seed():
    with closing(main.get_db()) as c:
        _row(c, 1.0, "2026-12-01", "OLD_SKIP", "skipped_strategy_not_viable")
        _row(c, 2.0, "2026-12-01", "OLD_CONF", "confirmed")
        _row(c, 3.0, "2026-12-02", "OLD_FAIL", "failed")
        _row(c, 4.0, "2026-12-08", "OLD_SKIP2", "skipped_low_balance")
        _row(c, 5.0, "2026-12-09", "Y_SKIP", "skipped_daily_cap")
        _row(c, 6.0, "2026-12-10", "T_SKIP", "skipped_strategy_not_viable")
        _row(c, 7.0, "2026-12-10", "T_CONF", "confirmed")
        _row(c, 8.0, "2026-11-20", "OLD_CLOSED", "closed_per_kotak", side="S")
        c.commit()


def _remote_rows(store):
    meta = json.loads(store[main._generic_mirror_key("real_fo_trades", "meta")])
    parts = [store[main._generic_mirror_key("real_fo_trades", f"r{i}")] for i in range(meta["chunks"])]
    return main._generic_mirror_decode(meta, parts)


def test_push_payload_is_bounded_and_old_skips_are_archived(bounded):
    _fresh_db()
    main.hydrate_generic_tables_from_external()
    _seed()
    main.sync_generic_tables_external(only=("real_fo_trades",))
    legs = {r["leg_key"] for r in _remote_rows(bounded)}
    assert legs == {"OLD_CONF", "OLD_FAIL", "OLD_CLOSED", "Y_SKIP", "T_SKIP", "T_CONF"}  # old skips excluded
    assert json.loads(bounded[main._real_fo_archive_key("days")]) == ["2026-12-01", "2026-12-08"]
    assert [r["leg_key"] for r in main._real_fo_archive_load_day("2026-12-01")] == ["OLD_SKIP"]
    assert [r["leg_key"] for r in main._real_fo_archive_load_day("2026-12-08")] == ["OLD_SKIP2"]
    with closing(main.get_db()) as c:  # local rows are never deleted by the bound
        assert c.execute("SELECT COUNT(*) FROM real_fo_trades").fetchone()[0] == 8


def test_restore_after_wipe_keeps_placed_rows(bounded):
    _fresh_db()
    main.hydrate_generic_tables_from_external()
    _seed()
    main.sync_generic_tables_external(only=("real_fo_trades",))
    _fresh_db()  # Render restart: disk wiped
    main._generic_mirror_hydrated.clear()
    main.hydrate_generic_tables_from_external()
    with closing(main.get_db()) as c:
        got = {r["leg_key"]: r["status"] for r in c.execute("SELECT leg_key, status FROM real_fo_trades")}
    assert got == {"OLD_CONF": "confirmed", "OLD_FAIL": "failed", "OLD_CLOSED": "closed_per_kotak",
                   "Y_SKIP": "skipped_daily_cap", "T_SKIP": "skipped_strategy_not_viable", "T_CONF": "confirmed"}


def test_merge_restore_keeps_local_rows_the_remote_lacks(bounded):
    _fresh_db()
    main.hydrate_generic_tables_from_external()
    _seed()
    main.sync_generic_tables_external(only=("real_fo_trades",))
    main._generic_mirror_hydrated.clear()  # restart without a wipe: local still holds the old skipped rows
    main.hydrate_generic_tables_from_external()
    with closing(main.get_db()) as c:
        legs = [r[0] for r in c.execute("SELECT leg_key FROM real_fo_trades")]
    assert sorted(legs) == sorted(["OLD_SKIP", "OLD_CONF", "OLD_FAIL", "OLD_SKIP2", "Y_SKIP", "T_SKIP", "T_CONF",
                                   "OLD_CLOSED"])


def test_archive_failure_keeps_push_unbounded(bounded, monkeypatch):
    _fresh_db()
    main.hydrate_generic_tables_from_external()
    _seed()
    real_set = main._upstash_set

    def _set(k, v):
        if ":arch:" in k:
            raise RuntimeError("upstash down")
        real_set(k, v)
    monkeypatch.setattr(main, "_upstash_set", _set)
    main.sync_generic_tables_external(only=("real_fo_trades",))
    assert len(_remote_rows(bounded)) == 8  # nothing dropped from the remote copy without an archive
    monkeypatch.setattr(main, "_upstash_set", real_set)
    main.sync_generic_tables_external(only=("real_fo_trades",))  # archive succeeds now -> bounded
    assert len(_remote_rows(bounded)) == 6


def test_day_rollover_ages_out_yesterday_and_appends_stay_incremental(bounded, monkeypatch):
    _fresh_db()
    main.hydrate_generic_tables_from_external()
    _seed()
    main.sync_generic_tables_external(only=("real_fo_trades",))
    with closing(main.get_db()) as c:
        _row(c, 9.0, "2026-12-10", "T_SKIP2", "skipped_daily_cap")
        c.commit()
    main.sync_generic_tables_external(only=("real_fo_trades",))
    assert "T_SKIP2" in {r["leg_key"] for r in _remote_rows(bounded)}
    monkeypatch.setattr(main, "ist_now", lambda: TODAY + dt.timedelta(days=2))  # 12-12: cutoff 12-11
    main.sync_generic_tables_external(only=("real_fo_trades",))
    legs = {r["leg_key"] for r in _remote_rows(bounded)}
    assert legs == {"OLD_CONF", "OLD_FAIL", "OLD_CLOSED", "T_CONF"}
    assert {r["leg_key"] for r in main._real_fo_archive_load_day("2026-12-10")} == {"T_SKIP", "T_SKIP2"}
    assert [r["leg_key"] for r in main._real_fo_archive_load_day("2026-12-09")] == ["Y_SKIP"]
