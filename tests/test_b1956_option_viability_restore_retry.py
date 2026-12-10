"""B-1956 (2026-12-10 user: "Again view 6 is picking 3 Dec viability rule, not the latest one"): live /fno-option-viability
read the 03-Dec 12:10 IST version (avg_min 1 / cw_avg_min 1) a day after B-1946 shipped the newer saves. The git restore
set its once-only flag before inserting, so a failed insert was never retried. Now the flag is set only after the rows
are in, and the read never serves a definition older than the newest one git / the shipped file holds."""
import json
import os
import tempfile

import main

_OLD = 1796275224.0  # 03-Dec 12:10 IST


def _db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_FNO_OPT_VIAB_SHIPPED_IN_TESTS", True)
    monkeypatch.setitem(main._FNO_OPT_VIAB_GIT_STATE, "restored", False)
    monkeypatch.setattr(main, "_viab_ensure_restored", lambda t: True)
    c = main.get_db()
    c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, ?, 'view6')",
              (json.dumps([{"name": "Slot 1", "enabled": True, "avg_min": 1.0, "cw_avg_min": 1.0}]), _OLD))
    c.commit()
    return c


class _FailingInsert:
    """A connection whose INSERT fails once (a locked database under load)."""

    def __init__(self, c):
        self.c, self.failed = c, False

    def execute(self, sql, *a):
        if sql.startswith("INSERT") and not self.failed:
            self.failed = True
            raise main.sqlite3.OperationalError("database is locked")
        return self.c.execute(sql, *a)

    def __getattr__(self, n):
        return getattr(self.c, n)


def test_failed_insert_is_retried_and_never_serves_the_old_rule(monkeypatch):
    c = _db(monkeypatch)
    try:
        slots, saved = main._fno_opt_viab_slots(_FailingInsert(c))
        assert saved > _OLD and slots[0]["avg_min"] == 7.0  # served from the newest git row meanwhile
        assert main._FNO_OPT_VIAB_GIT_STATE["restored"] is False
        assert "locked" in main._FNO_OPT_VIAB_GIT_STATE["last_restore_error"]
        slots, saved = main._fno_opt_viab_slots(c)  # next read retries and the rows land
        assert main._FNO_OPT_VIAB_GIT_STATE["restored"] is True
        assert c.execute("SELECT MAX(saved_at) FROM fno_option_viability").fetchone()[0] == saved > _OLD
    finally:
        c.close()


def test_newer_user_save_still_wins_over_git(monkeypatch):
    c = _db(monkeypatch)
    try:
        main._fno_opt_viab_slots(c)
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, ?, 'view6')",
                  (json.dumps([{"name": "Slot 1", "enabled": True, "avg_min": 3.0, "cw_avg_min": 3.0}]), 4.0e9))
        c.commit()
        slots, saved = main._fno_opt_viab_slots(c)
        assert saved == 4.0e9 and slots[0]["avg_min"] == 3.0
    finally:
        c.close()


def test_shipped_newest_is_the_09dec_save():
    h = json.load(open(os.path.join(os.path.dirname(main.__file__), main._FNO_OPT_VIAB_GIT_PATH)))["history"]
    s = max(h, key=lambda r: float(r["saved_at"]))["slots"][0]
    assert (s["avg_min"], s["cw_avg_min"], s["n_min"]) == (7.0, 7.0, 7)
