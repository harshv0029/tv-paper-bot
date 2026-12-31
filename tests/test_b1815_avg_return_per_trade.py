"""B-1815 (user 2026-12-02 "Total % should be replaced by Avg return/trade, means per entry-exit pair, in both view 6
and 7"): the View 6/7 KPI, its viability bound (avg_min) and the rank all use the average net % per closed trade."""
import os
from contextlib import closing

import main

V = {"many": {"n": 20, "net_pct_sum": 100.0, "net_pnl_inr": 5000.0, "min_capital_inr": 1, "max_capital_inr": 100},
     "few": {"n": 2, "net_pct_sum": 30.0, "net_pnl_inr": 5000.0, "min_capital_inr": 1, "max_capital_inr": 100},
     "none": {"n": 0, "net_pct_sum": 0.0, "net_pnl_inr": 0.0, "min_capital_inr": None, "max_capital_inr": None}}


def test_avg_helper():
    assert main._fno_avg_pct_per_trade(V["many"]) == 5.0
    assert main._fno_avg_pct_per_trade(V["few"]) == 15.0
    assert main._fno_avg_pct_per_trade(V["none"]) is None
    assert main._fno_avg_pct_per_trade({"n": 3, "net_pct_sum": 9.0, "avg_pct_per_trade": 2.5}) == 2.5


def test_rank_is_by_avg_not_total():
    r = main._fno_opt_viab_ranks(V)
    assert r == {"few": 1, "many": 2}  # Total % would have put "many" (100%) first


def test_avg_min_gates_on_avg():
    s = {"name": "S", "enabled": True, "avg_min": 10.0}
    ev = main._fno_opt_viab_eval([s], V)
    assert ev["few"]["admitted_by"] == "S"
    assert ev["many"]["fails"]["S"] == ["avg_per_trade"]
    assert ev["none"]["admitted_by"] is None


def test_pages_show_avg_return_per_trade():
    d = os.path.join(os.path.dirname(main.__file__), "static")
    for f in ("trade-view6.html", "trade-view7.html"):
        html = open(os.path.join(d, f), encoding="utf-8").read()
        assert "Avg return/trade" in html and ("Min avg return/trade %" in html) == (f == "trade-view7.html")  # B-2291
        assert ">Total %<" not in html and "Total %\")" not in html and "Min total %" not in html


def test_min_trades_bound():  # B-1816
    s = {"name": "S", "enabled": True, "n_min": 3}
    ev = main._fno_opt_viab_eval([s], V)
    assert ev["many"]["admitted_by"] == "S"
    assert ev["few"]["fails"]["S"] == ["trades"] and ev["none"]["admitted_by"] is None
    assert main._fno_opt_viab_slot({"n_min": 2.5}, 1) is None and main._fno_opt_viab_slot({"n_min": 0}, 1) is None
    assert main._fno_opt_viab_slot({"n_min": "4"}, 1)["n_min"] == 4
    d = os.path.join(os.path.dirname(main.__file__), "static")
    for f in ("trade-view6.html", "trade-view7.html"):
        assert "Min trades &ge;" in open(os.path.join(d, f), encoding="utf-8").read()
