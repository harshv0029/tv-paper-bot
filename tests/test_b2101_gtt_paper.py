"""B-2101 (user 2026-12-22 "Try that"): GTT-style View 6 variants - fixed trigger / stop / target, same day, PAPER ONLY."""
import json
import os
import re
import sys

import pytest

import fno_gtt_paper as G
import main

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_b2079_iv_paper import TS0, at, chain, env, ivp, live  # noqa: E402,F401  (env is the autouse fixture)

GRID = main.FNO_MOMO_B2101_GRID
BRK, DIP, DIP_EXP = GRID
EXP = "29-Dec-2026"  # not the test day (22-Dec, NIFTY expiry)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(G, "_ST", {"day": None, "orders": {}, "done": {}, "why": {}})
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    for fn in ("_fno_v6_real_entry", "_close_real_fo_option_leg", "_real_fo_buy_contract"):
        monkeypatch.setattr(main, fn, lambda *a, **k: pytest.fail("real path reached"))
    live(26050.0)
    with main.closing(main.get_db()) as c:
        yield c


def go(c, monkeypatch, v, now, scale, exp=EXP):
    """One pass with the ATM put quoted at 120 x scale."""
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain(exp=exp, scale=scale))
    live(26050.0)
    main._fno_momo_step(c, now=now, now_ts=TS0, snapshot={}, variant=v)


def rows(c):
    return [dict(r) for r in c.execute("SELECT * FROM fno_momo_paper_trades ORDER BY id")]


def skips(c):
    """NIFTY's skips (the test chain has no SENSEX)."""
    return [r[0] for r in c.execute("SELECT skip, checked FROM fno_momo_scan_log WHERE skip IS NOT NULL")
            if json.loads(r[1])[0]["underlying"] == "NIFTY"]


def test_wired_cells_passed_both_samples_and_are_registered():
    d = json.load(open(os.path.join(os.path.dirname(main.__file__), "docs", "backtest_data", "b2101_gtt_options_20261222.json")))
    got = {r["tag"]: r for r in d["rows"]}
    import strategy_registry as sr
    reg = {x.name: x for x in sr.REGISTRY}
    rolls = json.load(open(os.path.join(os.path.dirname(main.__file__), "docs", "view6_rolls.json")))["rolls"]
    assert {t for t, r in got.items() if r["wired"]} == {v["tag"] for v in GRID}
    for v in GRID:
        r, g = got[v["tag"]], v["gtt"]
        assert min(r["pfnet"], r["pre_1h"]["pfnet"]) > 1 and min(r["n"], r["pre_1h"]["n"]) >= 30
        code = f"{'brk' if g['b'] > 0 else 'dip'}{abs(round(g['b'] * 100))}_pe"
        assert f"_t{g['mark'][0]}{g['mark'][1]}_atm_" in v["tag"] and code in v["tag"] and ("_noexp_" in v["tag"]) == g["noexp"]
        assert f"sl{round(g['sl'] * 100)}_r{str(g['r']).replace('.', 'd')}__" in v["tag"]
        assert "PAPER ONLY" in reg[v["tag"]].notes and reg[v["tag"]].entry_fn is None and v["tag"] in rolls


@pytest.mark.parametrize("v", GRID, ids=lambda v: v["tag"])
def test_parked_never_real(monkeypatch, v):
    assert v["tag"] in main.FNO_V6_PARKED_TAGS
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_option_viable", lambda tag: (True, "slot"))
    monkeypatch.setattr(main, "_fno_v6_real_contract", lambda *a, **k: pytest.fail("contract lookup reached"))
    leg = chain()["NIFTY"][0][0]
    with main.closing(main.get_db()) as c:
        cand = {"contract": leg["contract"], "underlying": "NIFTY", "option_type": "PE", "row": leg, "lastPrice": 120.0}
        assert main._fno_v6_real_entry(c, v["tag"], v, cand, now=at(11, 0)) == "skipped_parked"


def test_buy_on_strength_waits_fills_once_and_hits_target(db, monkeypatch):
    go(db, monkeypatch, BRK, at(11, 19), 1.0)
    assert not G._ST["orders"]
    go(db, monkeypatch, BRK, at(11, 20), 1.0)  # written at 120: trigger 144, limit 151.2, stop 86.4, target 259.2
    o = G._ST["orders"][(BRK["tag"], "NIFTY")]
    assert (o["trigger"], o["limit"], o["stop"], o["target"]) == (144.0, 151.2, 86.4, 259.2) and o["contract"].endswith("26050 PE")
    go(db, monkeypatch, BRK, at(11, 40), 1.19)
    assert rows(db) == []
    go(db, monkeypatch, BRK, at(11, 41), 1.22)
    r, = rows(db)
    assert (r["entry_price"], r["stop_price"], r["status"]) == (pytest.approx(146.4), 86.4, "open")
    go(db, monkeypatch, BRK, at(12, 0), 2.1)
    assert rows(db)[0]["stop_price"] == 86.4  # a GTT never trails
    go(db, monkeypatch, BRK, at(12, 1), 2.2)
    r, = rows(db)
    assert (r["close_reason"], r["close_price"]) == ("gtt_target", 259.2)
    go(db, monkeypatch, BRK, at(12, 5), 1.22)
    assert len(rows(db)) == 1


def test_jump_over_the_limit_is_missed_and_logged(db, monkeypatch):
    go(db, monkeypatch, BRK, at(11, 20), 1.0)
    go(db, monkeypatch, BRK, at(11, 30), 1.5)
    go(db, monkeypatch, BRK, at(11, 31), 1.22)
    assert rows(db) == [] and skips(db) == ["skipped_jumped_over_limit"]


def test_dip_fills_at_its_limit_and_a_gap_sells_at_the_quote_seen(db, monkeypatch):
    go(db, monkeypatch, DIP, at(11, 20), 1.0)  # trigger 114, stop 96.9
    go(db, monkeypatch, DIP, at(11, 30), 0.94)
    r, = rows(db)
    assert r["entry_price"] == 114.0 and r["stop_price"] == 96.9
    go(db, monkeypatch, DIP, at(11, 31), 0.7)
    r, = rows(db)
    assert r["close_reason"] == "gtt_sl" and r["close_price"] == pytest.approx(84.0) and r["net_pct"] < -26


def test_same_day_exit_and_untriggered_order_expires(db, monkeypatch):
    go(db, monkeypatch, DIP, at(11, 20), 1.0)
    go(db, monkeypatch, BRK, at(11, 20), 1.0)
    go(db, monkeypatch, DIP, at(11, 30), 0.94)
    for v in (DIP, BRK):
        go(db, monkeypatch, v, at(15, 10), 1.0)
    r, = rows(db)
    assert r["close_reason"] == "eod_1510" and skips(db) == ["skipped_never_triggered"]


def test_refusals(db, monkeypatch):
    go(db, monkeypatch, BRK, at(11, 20), 1.0, exp="22-Dec-2026")
    assert skips(db) == ["skipped_expiry_day"]
    go(db, monkeypatch, DIP_EXP, at(10, 20), 1.0, exp="22-Dec-2026")  # this one may trade on expiry day
    assert (DIP_EXP["tag"], "NIFTY") in G._ST["orders"]
    ivp._VIX["closes"]["2026-12-21"] = 15.0
    go(db, monkeypatch, DIP, at(11, 20), 1.0)
    assert skips(db)[-1] == "skipped_vix_high"


def test_a_restart_never_doubles_or_writes_late(db, monkeypatch):
    go(db, monkeypatch, DIP, at(11, 20), 1.0)
    go(db, monkeypatch, DIP, at(11, 30), 0.94)
    assert [r[0] for r in db.execute("SELECT skip FROM fno_momo_scan_log WHERE skip IS NOT NULL")] == ["skipped_no_chain"]  # SENSEX
    G._ST["day"] = None
    go(db, monkeypatch, DIP, at(11, 32), 0.94)
    assert len(rows(db)) == 1
    go(db, monkeypatch, BRK, at(11, 32), 1.0)
    assert "skipped_after_order_mark" in skips(db) and not G._ST["orders"]
    src = open(G.__file__).read().split('"""', 2)[2].lower()
    assert not re.search("real_|kotak", src)
