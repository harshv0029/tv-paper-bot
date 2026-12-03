"""B-1834 (user 2026-12-02 "Add both"): View 6 option viability gets (1) a capital-weighted avg % per trade floor
(cw_avg_min, on cap_weighted_pct) and (2) Min trades counted on distinct entries across twin variants (n_distinct)."""
import os
import tempfile
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda only=None: 0)
    monkeypatch.setattr(main, "_fno_opt_viab_push_git", lambda: True)
    monkeypatch.setattr(main, "_fno_opt_viab_git_rows", lambda: [])
    return path


def test_cw_value_is_inr_over_capital():
    # two trades: +10% on 1,000 capital, -5% on 9,000 capital -> 100 - 450 = -350 INR over 10,000 = -3.5%
    pnl = 1000 * 10 / 100 + 9000 * -5 / 100
    assert main._fno_cap_weighted_pct(pnl, 10000.0) == -3.5


def test_cw_min_fails_and_passes():
    slot = main._fno_opt_viab_slot({"name": "S", "cw_avg_min": 1.0}, 1)
    assert slot["cw_avg_min"] == 1.0
    lo = {"n": 3, "net_pct_sum": 30.0, "cap_weighted_pct": -3.5, "net_pnl_inr": -350.0}
    hi = dict(lo, cap_weighted_pct=2.0)
    none = {"n": 0, "cap_weighted_pct": None}
    assert main._fno_opt_viab_fails(slot, lo, 1) == ["cw_avg_per_trade"]
    assert main._fno_opt_viab_fails(slot, hi, 1) == []
    assert "cw_avg_per_trade" in main._fno_opt_viab_fails(slot, none, None)
    # blank = unused
    assert main._fno_opt_viab_fails(main._fno_opt_viab_slot({"name": "S"}, 1), lo, 1) == []


def test_n_distinct_twin_pair():
    k = main._fno_v6_entry_key
    entries = {  # twin B shares 2 of its 3 entries with older A (entry ts within the same minute rounds equal)
        "A": [k("NIFTY 24000 CE", 1000.0), k("NIFTY 24100 PE", 5000.0)],
        "B": [k("NIFTY 24000 CE", 1010.0), k("NIFTY 24100 PE", 5000.0), k("BANKNIFTY 52000 CE", 9000.0)],
        "C": [k("NIFTY 24000 CE", 1000.0)],  # no roll = newest
    }
    nd = main._fno_v6_n_distinct(entries, {"A": 1, "B": 2})
    assert nd == {"A": 2, "B": 1, "C": 0}
    # roll order, not dict order, decides who keeps the entry
    assert main._fno_v6_n_distinct(entries, {"A": 2, "B": 1})["A"] == 0
    # B-1848 (user 2026-12-03 "Strategy's own trades"): n_min checks the variant's own n, not n_distinct
    slot = main._fno_opt_viab_slot({"name": "S", "n_min": 2}, 1)
    assert main._fno_opt_viab_fails(slot, {"n": 3, "n_distinct": 1}, 1) == []
    assert main._fno_opt_viab_fails(slot, {"n": 1, "n_distinct": 1}, 1) == ["trades"]
    assert main._fno_opt_viab_fails(slot, {"n": 3}, 1) == []


def test_fno_momo_paper_reports_n_distinct(db, monkeypatch):
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS][:2]
    if len(tags) < 2:
        pytest.skip("needs two View 6 variants")
    old, new = tags
    monkeypatch.setattr(main, "FNO_V6_ROLLS", {old: 1, new: 2})
    with closing(main.get_db()) as c:
        for t, contract, ts in ((old, "NIFTY 24000 CE", 1000.0), (new, "NIFTY 24000 CE", 1020.0),
                                (new, "NIFTY 24100 PE", 9000.0)):
            c.execute("INSERT INTO fno_momo_paper_trades (tag, day, status, contract, underlying, option_type, "
                      "opened_ts, entry_price, peak_price, stop_price, net_pct, close_reason) VALUES "
                      "(?, '2026-12-02', 'closed', ?, 'NIFTY', 'CE', ?, 100, 100, 90, 5.0, 'trail')",
                      (t, contract, ts))
        c.commit()
    v = main.fno_momo_paper(limit=1)["variants"]
    assert (v[old]["n"], v[old]["n_distinct"]) == (1, 1)
    assert (v[new]["n"], v[new]["n_distinct"]) == (2, 1)


def test_old_saved_slot_without_key(db, monkeypatch):
    V = {"a": {"n": 5, "net_pct_sum": 60.0, "net_pnl_inr": 2000.0, "max_capital_inr": 9000, "cap_weighted_pct": -1.0}}
    monkeypatch.setattr(main, "fno_momo_paper", lambda limit=1, tag="": {"variants": V})
    with closing(main.get_db()) as c:  # saved before B-1834: no cw_avg_min, no n_distinct on the row
        c.execute("INSERT INTO fno_option_viability (slots, saved_at, saved_by) VALUES (?, 1.0, 'view6')",
                  ('[{"name":"Slot 1","enabled":true,"cap_max":10000,"profit_min":1000,"n_min":5,"rank_to":5}]',))
        c.commit()
        slots, _ = main._fno_opt_viab_slots(c)
    assert slots[0]["cw_avg_min"] is None
    assert main._fno_opt_viab_eval(slots, V)["a"]["admitted_by"] == "Slot 1"
    r = TestClient(main.app).post("/fno-option-viability", json={"slots": [
        {"name": "S", "enabled": True, "cw_avg_min": 0.5}]})
    assert r.status_code == 200
    assert r.json()["slots"][0]["cw_avg_min"] == 0.5
    assert r.json()["variants"]["a"]["admitted_by"] is None  # -1.0% < 0.5%
    with closing(main.get_db()) as c:
        assert '"cw_avg_min":0.5' in c.execute("SELECT slots FROM fno_option_viability ORDER BY saved_at DESC"
                                               ).fetchone()[0]


def test_pages_ask_cw_and_show_distinct():
    d = os.path.join(os.path.dirname(main.__file__), "static")
    h6 = open(os.path.join(d, "trade-view6.html"), encoding="utf-8").read()
    assert '"cw_avg_min"' in h6 and "n_distinct" in h6 and "Min cap-weighted avg %" in h6
    assert '"cw_avg_min"' in open(os.path.join(d, "trade-view7.html"), encoding="utf-8").read()
