"""B-1811 (user 2026-12-02): View 6 option viability asks only Max capital, Min profit, Min total %, Max rank.
The other bounds are ignored on read (an older saved definition) and dropped on save. View 7 is untouched."""
import os
import tempfile
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import main

V = {"a": {"n": 5, "net_pct_sum": 60.0, "net_pnl_inr": 200000.0, "min_capital_inr": 500, "max_capital_inr": 9000},
     "b": {"n": 4, "net_pct_sum": 55.0, "net_pnl_inr": 5000.0, "min_capital_inr": 1500, "max_capital_inr": 4000}}


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: 0)
    monkeypatch.setattr(main, "_fno_opt_viab_push_git", lambda: True)
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [])
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": V})


def test_a_definition_saved_before_b2291_admits_nothing():
    with closing(main.get_db()) as c:  # the live 09:48 definition shape
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 1.0, 'view6')",
                  ('[{"name":"Slot 1","enabled":true,"cap_min":1000,"cap_max":10000,"profit_min":1000,'
                   '"profit_max":100000,"total_min":50,"total_max":1000000,"rank_from":1,"rank_to":5}]',))
        c.commit()
        slots, _ = main._fno_opt_viab_slots(c)
    s = slots[0]
    assert s == {"name": "Slot 1", "enabled": True, "pf_min": None, "min_trades": None, "max_hold_hrs": None}
    ev = main._fno_v6_viab_eval(slots, V)
    assert ev["a"]["admitted_by"] is None and ev["a"]["fails"]["Slot 1"] == ["slot_not_set"]  # B-2291: an old rule never opens the gate


def test_post_drops_hidden_bounds():
    r = TestClient(main.app).post("/fno-option-viability", json={"slots": [
        {"name": "S", "enabled": True, "cap_min": 9999, "cap_max": 10000, "pf_min": 1.23, "min_trades": 30}]})
    assert r.status_code == 200
    s = r.json()["slots"][0]
    assert not {"cap_min", "cap_max"} & set(s) and (s["pf_min"], s["min_trades"], s["max_hold_hrs"]) == (1.23, 30, None)
    with closing(main.get_db()) as c:
        assert "cap_min" not in c.execute("SELECT slots FROM fno_option_viability").fetchone()[0]


def test_view7_now_asks_the_same_four():  # B-1812 (user "Means remove the rest")
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO fno_ml_viability (slots, saved_at, saved_by) VALUES (?, 1.0, 'view7')",
                  ('[{"name":"M","enabled":true,"cap_min":1000,"rank_from":2,"rank_to":5}]',))
        c.commit()
        slots, _ = main._fno_ml_viab_slots(c)
    assert "cap_min" not in slots[0] and "rank_from" not in slots[0] and slots[0]["rank_to"] == 5


def test_page_asks_the_view1_factors():
    html = open(os.path.join(os.path.dirname(main.__file__), "static", "trade-view6.html"), encoding="utf-8").read()
    assert 'const VF = ["pf_min", "min_trades", "max_hold_hrs"]' in html
    for h in ("Slot name", "Min PFnet", "Min trades", "Max hold (hrs)"):
        assert h in html
    assert "Max rank" not in html and "Min profit" not in html
