"""B-1946 (2026-12-09): the View 6 option viability rule read the 03-Dec version (avg_min 1) after the 10:26 IST restart
instead of the 08-Dec 13:26 IST save (avg_min 7). The history now ships with the app and is read before the network."""
import json
import os
import tempfile

import main


def test_shipped_history_newest_is_the_08dec_save():
    p = os.path.join(os.path.dirname(main.__file__), main._FNO_OPT_VIAB_GIT_PATH)
    h = json.load(open(p))["history"]
    newest = max(h, key=lambda r: float(r["saved_at"]))
    assert newest["slots"][0]["avg_min"] == 7.0 and newest["slots"][0]["cw_avg_min"] == 7.0


def test_restart_with_network_down_restores_newest(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "_FNO_OPT_VIAB_SHIPPED_IN_TESTS", True)
    monkeypatch.setitem(main._FNO_OPT_VIAB_GIT_STATE, "restored", False)
    monkeypatch.setattr(main, "_viab_ensure_restored", lambda t: True)
    with main.closing(main.get_db()) as c:  # Upstash gave only the 03-Dec version
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 1796275224.0, 'view6')",
                  (json.dumps([{"name": "Slot 1", "enabled": True, "avg_min": 1.0, "cw_avg_min": 1.0}]),))
        c.commit()
        slots, saved = main._fno_opt_viab_slots(c)
    assert slots[0]["avg_min"] == 7.0 and saved > 1796275224.0 - 10 ** 6
