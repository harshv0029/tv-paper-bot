"""B-2291 (user 2026-12-31): View 6's rule asks the factors of View 1: slot name, min PFnet, min trades, max hold hours."""
import json
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import main

V = {"good": {"n": 40, "pf_net": 1.4, "avg_held_hrs": 0.5}, "few": {"n": 12, "pf_net": 2.1, "avg_held_hrs": 0.5},
     "weak": {"n": 90, "pf_net": 1.1, "avg_held_hrs": 0.5}, "slow": {"n": 50, "pf_net": 1.6, "avg_held_hrs": 5.0},
     "nohold": {"n": 50, "pf_net": 1.6, "avg_held_hrs": None}, "none": {"n": 0, "pf_net": None, "avg_held_hrs": None}}


@pytest.fixture(autouse=True)
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v.db"))
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: 0)
    monkeypatch.setattr(main, "_fno_opt_viab_push_git", lambda: True)
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [])


def _admitted(*slots):
    ev = main._fno_v6_viab_eval([main._fno_v6_slot(s, i) for i, s in enumerate(slots, 1)], V)
    return {t: e["admitted_by"] for t, e in ev.items() if e["admitted_by"]}, ev


def test_the_three_numbers_are_anded_and_the_slots_ored():
    got, ev = _admitted({"name": "Main", "pf_min": 1.23, "min_trades": 30, "max_hold_hrs": 2})
    assert got == {"good": "Main"}
    assert ev["few"]["fails"]["Main"] == ["min_trades"] and ev["weak"]["fails"]["Main"] == ["pfnet"]
    assert ev["slow"]["fails"]["Main"] == ev["nohold"]["fails"]["Main"] == ["max_hold"]
    assert ev["none"]["fails"]["Main"] == ["pfnet", "min_trades", "max_hold"]
    got, _ = _admitted({"name": "Main", "pf_min": 1.23, "min_trades": 30, "max_hold_hrs": 2}, {"name": "Any hold", "pf_min": 1.5, "min_trades": 50})
    assert got == {"good": "Main", "slow": "Any hold", "nohold": "Any hold"}
    assert not _admitted({"name": "Off", "enabled": False, "pf_min": 1, "min_trades": 1})[0]


@pytest.mark.parametrize("s", [{}, {"pf_min": 1.2}, {"min_trades": 30}, {"cap_max": 1e5, "profit_min": 10, "avg_min": 3, "n_min": 30, "rank_to": 1000}])
def test_a_slot_without_pfnet_and_trades_admits_nothing(s):
    assert not _admitted(s)[0]


@pytest.mark.parametrize("bad", [{"pf_min": "x"}, {"pf_min": 0}, {"pf_min": -1}, {"pf_min": "nan"}, {"min_trades": 2.5}, {"min_trades": 0}, {"max_hold_hrs": "inf"}])
def test_bad_numbers_are_refused(bad):
    assert main._fno_v6_slot({"pf_min": 1.2, "min_trades": 30, **bad}, 1) is None
    r = TestClient(main.app).post("/fno-option-viability", json={"slots": [{"pf_min": 1.2, "min_trades": 30, **bad}]})
    assert r.status_code == 400


def test_the_real_gate_reads_the_saved_slot_over_real_paper_rows():
    tag = main.FNO_MOMO_VARIANTS[0]["tag"]
    t0 = time.time() - 86400
    with closing(main.get_db()) as c:
        for i in range(30):  # 20 wins of 10%, 10 losses of 10%, one hour each: PFnet 2
            c.execute("INSERT INTO fno_momo_paper_trades (tag, option_type, day, status, contract, underlying, entry_price, opened_ts, close_ts, net_pct, peak_price, stop_price, "
                      "close_reason) VALUES (?, 'CE', '2026-12-30', 'closed', ?, 'NIFTY', 100, ?, ?, ?, 110, 95, 'trail')",
                      (tag, f"NIFTY {25000 + i} CE 05-Jan-2027", t0 + i, t0 + i + 3600, 10.0 if i < 20 else -10.0))
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 1.0, 'view6')",
                  (json.dumps([{"name": "Old", "enabled": True, "cap_max": 1e5, "n_min": 3}]),))
        c.commit()
    main._FNO_PER_VAR_CACHE.update(key=None, per_var=None, ts=0)
    v = main.fno_momo_paper(limit=1)["variants"][tag]
    assert (v["n"], v["pf_net"], v["avg_held_hrs"]) == (30, 2.0, 1.0)
    assert main._fno_option_viable(tag) == (False, "no_slot_admits")
    cl = TestClient(main.app)
    d = cl.post("/fno-option-viability", json={"slots": [{"name": "A", "pf_min": 1.23, "min_trades": 30, "max_hold_hrs": 1}]}).json()
    assert d["slots"][0] == {"name": "A", "enabled": True, "pf_min": 1.23, "min_trades": 30, "max_hold_hrs": 1.0, "count": 1, "admits_first": 1}
    assert main._fno_option_viable(tag) == (True, "A")
    cl.post("/fno-option-viability", json={"slots": [{"name": "A", "pf_min": 1.23, "min_trades": 31}]})
    assert main._fno_option_viable(tag) == (False, "no_slot_admits")


def test_view7_keeps_its_own_form():
    s = main._fno_opt_viab_v6(main._fno_opt_viab_slot({"cap_max": 5, "rank_to": 3}, 1))
    assert s["cap_max"] == 5 and "pf_min" not in s
