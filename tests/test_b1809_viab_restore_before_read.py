"""B-1809 (2026-12-02): after the 09:4x IST restart the View 6 option viability definition read as "none saved"
because it was read before the boot Upstash restore reached its table (and no git copy existed yet). A read now
restores that table from Upstash first; a failed git fetch no longer marks the git restore done. View 7 too."""
import os
import tempfile
from contextlib import closing

import pytest

import main


@pytest.fixture()
def wiped(monkeypatch):
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(main, "_upstash_del", lambda *k: None)
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [])

    def fresh():
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        monkeypatch.setattr(main, "DB_PATH", path)
        main.init_db()
        for t in ("fno_option_viability", "fno_ml_viability"):
            main._generic_mirror_hydrated.discard(t)
            main._GENERIC_HYDRATE_FAIL.pop(t, None)
            for k in [k for k in main._generic_mirror_last_hash if k == t or (isinstance(k, tuple) and k[0] == t)]:
                main._generic_mirror_last_hash.pop(k, None)
        monkeypatch.setitem(main._FNO_OPT_VIAB_GIT_STATE, "restored", False)
    return fresh


@pytest.mark.parametrize("table,reader,by", [("fno_option_viability", "_fno_opt_viab_slots", "view6"),
                                             ("fno_ml_viability", "_fno_ml_viab_slots", "view7")])
def test_read_before_boot_restore_still_sees_saved_definition(wiped, table, reader, by):
    wiped()
    main._generic_mirror_hydrated.add(table)
    with closing(main.get_db()) as c:
        c.execute(f"INSERT INTO {table} (slots, saved_at, saved_by) VALUES (?, ?, ?)",
                  ('[{"name":"Keep","enabled":true,"pf_min":1.5,"min_trades":30}]', 1000.0, by))
        c.commit()
    main.sync_generic_tables_external(only=(table,))
    wiped()  # restart: empty disk, the boot restore has not reached this table yet
    assert table not in main._generic_mirror_hydrated
    with closing(main.get_db()) as c:
        slots, saved = getattr(main, reader)(c)[:2]
    assert slots and slots[0]["name"] == "Keep" and saved == 1000.0
    assert table in main._generic_mirror_hydrated


def test_failed_git_fetch_retries_next_read(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setitem(main._FNO_OPT_VIAB_GIT_STATE, "restored", False)
    calls = []

    def git_rows():
        calls.append(1)
        if len(calls) == 1:
            main._FNO_OPT_VIAB_GIT_STATE["fetch_failed"] = True
            return []
        return [{"slots": [{"name": "Git", "enabled": True}], "saved_at": 5.0}]
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", git_rows)
    with closing(main.get_db()) as c:
        assert main._fno_opt_viab_slots(c) == ([], None)
        slots, saved = main._fno_opt_viab_slots(c)
    assert slots[0]["name"] == "Git" and saved == 5.0 and len(calls) == 2


def test_get_reports_restore_pending(monkeypatch):
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    main._generic_mirror_hydrated.discard("fno_option_viability")
    assert main._fno_viab_restore_pending("fno_option_viability") is True
    main._generic_mirror_hydrated.add("fno_option_viability")
    assert main._fno_viab_restore_pending("fno_option_viability") is False
