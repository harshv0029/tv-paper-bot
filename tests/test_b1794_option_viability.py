"""B-1794 (user 2026-12-01): View 6's own viability definition for single-leg options (slots, OR; 5 KPIs from the
Daily net P&L by variant table). Definition only: no real-order path calls it."""
import os
import tempfile
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import main

V = {  # tag -> the fields fno_momo_paper()["variants"] carries
    "a": {"n": 5, "pf_net": 2.0, "net_pct_sum": 12.0, "net_pnl_inr": 900.0, "min_capital_inr": 3000, "max_capital_inr": 9000},
    "b": {"n": 4, "pf_net": 1.2, "net_pct_sum": 8.0, "net_pnl_inr": 300.0, "min_capital_inr": 1500, "max_capital_inr": 4000},
    "c": {"n": 3, "pf_net": 0.8, "net_pct_sum": -2.0, "net_pnl_inr": -150.0, "min_capital_inr": 2000, "max_capital_inr": 5000},
    "d": {"n": 0, "net_pct_sum": 0.0, "net_pnl_inr": 0.0, "min_capital_inr": None, "max_capital_inr": None},
}


def _slot(**kw):
    s = main._fno_opt_viab_slot(dict({"name": "S"}, **kw), 1)
    assert s is not None
    return s


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: 0)
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": V})


def test_rank_by_total_pct_only_traded_variants():
    assert main._fno_opt_viab_ranks(V) == {"a": 1, "b": 2, "c": 3}


@pytest.mark.parametrize("kw,want", [
    ({}, {"a", "b", "c", "d"}),                                   # blank = no limit
    ({"cap_min": 2000}, {"a", "c"}),                              # min capital >= 2000
    ({"cap_max": 5000}, {"b", "c"}),                              # max capital <= 5000
    ({"cap_min": 1000, "cap_max": 5000}, {"b", "c"}),
    ({"profit_min": 0}, {"a", "b"}),                              # untraded variant has no profit -> fails a bound
    ({"profit_min": 100, "profit_max": 500}, {"b"}),
    ({"total_min": 5, "total_max": 10}, {"b"}),
    ({"rank_from": 1, "rank_to": 2}, {"a", "b"}),                 # rank c..d by Total %
    ({"rank_from": 2, "rank_to": 3, "total_min": 0}, {"b"}),      # every KPI ANDed
])
def test_each_kpi(kw, want):
    ev = main._fno_opt_viab_eval([_slot(**kw)], V)
    assert {t for t, e in ev.items() if e["admitted_by"]} == want


def test_slots_or_and_first_admitting_slot_recorded():
    s1 = dict(_slot(rank_from=1, rank_to=1), name="Top1")
    s2 = dict(_slot(cap_max=5000), name="Cheap")
    off = dict(_slot(), name="Off", enabled=False)
    ev = main._fno_opt_viab_eval([s1, s2, off], V)
    assert ev["a"]["admitted_by"] == "Top1" and ev["b"]["admitted_by"] == "Cheap" and ev["c"]["admitted_by"] == "Cheap"
    assert ev["d"]["admitted_by"] is None and "Off" not in ev["a"]["fails"]
    assert ev["b"]["fails"]["Top1"] == ["rank"]


@pytest.mark.parametrize("bad", [{"cap_min": 5, "cap_max": 1}, {"total_min": "x"}, {"rank_from": 0},
                                 {"rank_from": 1.5}, {"rank_from": 3, "rank_to": 2}])
def test_bad_slots_refused(bad):
    assert main._fno_opt_viab_slot(dict({"name": "S"}, **bad), 1) is None


def test_api_save_and_read_back_newest_wins():
    cl = TestClient(main.app)
    assert cl.get("/fno-option-viability").json()["slots"] == []
    assert main._fno_option_viable("a") == (False, "no_definition")
    r = cl.post("/fno-option-viability", json={"slots": [{"name": "Top2", "pf_min": 1.0, "min_trades": 1}]})
    assert r.status_code == 200 and r.json()["viable_n"] == 2
    r = cl.post("/fno-option-viability", json={"slots": [{"name": "Top1", "pf_min": 1.5, "min_trades": 1}]})
    d = cl.get("/fno-option-viability").json()
    assert [s["name"] for s in d["slots"]] == ["Top1"] and d["variants"]["a"]["admitted_by"] == "Top1"
    assert main._fno_option_viable("a") == (True, "Top1") and main._fno_option_viable("b") == (False, "no_slot_admits")
    for body in ({"slots": []}, {"slots": [{"name": "x", "enabled": False}]},
                 {"slots": [{"name": "x"}, {"name": "X"}]}, {"slots": [{"pf_min": 1.2}]}, {"slots": [{"min_trades": 30}]}, {"slots": [{"pf_min": "x", "min_trades": 3}]}):
        assert cl.post("/fno-option-viability", json=body).status_code == 400


def test_mirrored_and_restored_after_wipe(monkeypatch):
    assert "fno_option_viability" in main._GENERIC_MIRROR_UPSTASH_TABLES
    store = {}
    monkeypatch.undo()  # the real generic-mirror sync (the fixture stubbed it), then the fake Upstash
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    for _ in range(2):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        monkeypatch.setattr(main, "DB_PATH", path)
        main.init_db()
        main._generic_mirror_hydrated.discard("fno_option_viability")
        main._generic_mirror_last_hash.pop("fno_option_viability", None)
        main.hydrate_generic_tables_from_external(only=("fno_option_viability",))
        with closing(main.get_db()) as c:
            slots, _ = main._fno_opt_viab_slots(c)
            if not slots:
                c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, ?, 'test')",
                          ('[{"name":"Keep","enabled":true,"pf_min":1.23,"min_trades":30,"max_hold_hrs":6}]', 1.0))
                c.commit()
                main.sync_generic_tables_external(only=("fno_option_viability",))
            else:
                assert slots[0]["name"] == "Keep" and (slots[0]["pf_min"], slots[0]["min_trades"], slots[0]["max_hold_hrs"]) == (1.23, 30, 6)
                return
    pytest.fail("option viability slots were not restored after the wipe")


# ---- B-1796: second copy in git (View 1 parity) ----
def test_git_restore_after_full_wipe(monkeypatch):
    hist = [{"slots": [{"name": "Old", "enabled": True, "rank_from": 1, "rank_to": 5}], "saved_at": 100.0},
            {"slots": [{"name": "New", "enabled": True, "rank_from": 1, "rank_to": 2}], "saved_at": 200.0}]
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: hist)
    monkeypatch.setitem(main._FNO_OPT_VIAB_GIT_STATE, "restored", False)
    with closing(main.get_db()) as c:
        slots, saved = main._fno_opt_viab_slots(c)
        assert [s["name"] for s in slots] == ["New"] and saved == 200.0
        assert c.execute("SELECT COUNT(*) FROM fno_option_viability").fetchone()[0] == 2
        main._fno_opt_viab_slots(c)  # once per process: no duplicate rows
        assert c.execute("SELECT COUNT(*) FROM fno_option_viability").fetchone()[0] == 2


def test_git_restore_never_overrides_a_newer_local_save(monkeypatch):
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [
        {"slots": [{"name": "Git", "enabled": True}], "saved_at": 100.0}])
    monkeypatch.setitem(main._FNO_OPT_VIAB_GIT_STATE, "restored", False)
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 300.0, 'view6')",
                  ('[{"name":"Local","enabled":true}]',))
        c.commit()
        assert main._fno_opt_viab_slots(c)[0][0]["name"] == "Local"


def test_push_git_unions_remote_and_skips_unreadable(monkeypatch):
    import base64
    import json
    calls = []

    class R:
        def __init__(self, code, body=None):
            self.status_code, self._b = code, body or {}

        def json(self):
            return self._b

        def raise_for_status(self):
            pass
    remote = {"history": [{"slots": [{"name": "Remote"}], "saved_at": 50.0}]}
    monkeypatch.setenv("GITHUB_SYNC_TOKEN", "x")
    monkeypatch.setattr(main.requests, "get", lambda *a, **k: R(200, {
        "sha": "s", "content": base64.b64encode(json.dumps(remote).encode()).decode()}))
    monkeypatch.setattr(main.requests, "put", lambda url, **k: calls.append(k["json"]) or R(200))
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES ('[{\"name\":\"L\"}]', 90.0, 'v')")
        c.commit()
    assert main._fno_opt_viab_push_git() is True
    body = json.loads(base64.b64decode(calls[0]["content"]))
    assert [r["saved_at"] for r in body["history"]] == [90.0, 50.0] and calls[0]["branch"] == "data-viable-stack"
    monkeypatch.setattr(main.requests, "get", lambda *a, **k: R(500))
    assert main._fno_opt_viab_push_git() is False and len(calls) == 1


def test_post_starts_git_push(monkeypatch):
    started = []
    monkeypatch.setattr(main, "_fno_opt_viab_push_git", lambda: started.append(1) or True)
    r = TestClient(main.app).post("/fno-option-viability", json={"slots": [{"name": "A", "pf_min": 1.2, "min_trades": 1}]})
    assert r.status_code == 200
    import time as _t
    for _ in range(50):
        if started:
            break
        _t.sleep(0.02)
    assert started
