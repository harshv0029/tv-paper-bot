"""B-2076 (user 2026-12-22): View 6 ivrv_gamma cells, PAPER ONLY - parked, never a real entry, same-day exit, trailing SL."""
import json
import os
import re
import sys

import pytest

import main

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_b2079_iv_paper import F, R, TS0, at, chain, env, frame, ivp, live  # noqa: E402,F401  (env is the autouse fixture)

GRID = tuple(v for v in main.FNO_MOMO_B2076_GRID if v["tag"] not in main.FNO_V6_BACKTEST_JUDGED)  # B-2317: the holiday put is real
ORB5 = GRID[0]


def rows_of(c, status):
    return [dict(r) for r in c.execute("SELECT * FROM fno_momo_paper_trades WHERE status = ?", (status,))]


def test_cells_are_the_selected_research_rows_and_registered():
    pool = {}
    for r in json.load(open(R.OUT))["rows"]:
        if r["family"] == "gamma" and r["gate"] == "vixlt15" and r["n"] >= 30 and r["pfnet"] > 1 and (r["pfnet_oos"] or 0) > 1:
            pool.setdefault((r["trigger"], r["tf"]), []).append(r)
    best = sorted((max(g, key=lambda r: r["ret_per_day_pct"]) for g in pool.values()), key=lambda r: -r["ret_per_day_pct"])
    assert {r["ret_per_day_pct"] for r in best[:4]} == {next(r["ret_per_day_pct"] for r in pool[(v["trig"], v["tf"])]
                                                             if r["tag"] == v["tag"]) for v in F.V6}
    for v in F.V6:
        r = next(r for r in pool[(v["trig"], v["tf"])] if r["tag"] == v["tag"])
        assert r["exit"] == v["ex"] and r["stop"] == f"atr{R.kt(v['k'])}" and f"_c{v['cut'][0]}{v['cut'][1]:02d}__" in v["tag"]
    import strategy_registry as sr
    reg = {d.name: d for d in sr.REGISTRY}
    rolls = json.load(open(os.path.join(os.path.dirname(main.__file__), "docs", "view6_rolls.json")))["rolls"]
    assert all(reg[v["tag"]].entry_fn is None and "PAPER ONLY" in reg[v["tag"]].notes and v["tag"] in rolls for v in GRID)


@pytest.mark.parametrize("v", GRID, ids=lambda v: v["tag"])
def test_every_tag_is_parked_and_the_real_entry_refuses_it(monkeypatch, v):
    assert main._fno_v6_parked(v["tag"]) and v["tag"] in main.FNO_V6_PARKED_TAGS
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_option_viable", lambda tag: (True, "slot"))  # even if the viability rule admitted it

    def boom(*a, **k):
        raise AssertionError("contract lookup reached")
    monkeypatch.setattr(main, "_fno_v6_real_contract", boom)
    leg = next(r for r in chain()["NIFTY"][0] if r["strikePrice"] == 26050.0)
    with main.closing(main.get_db()) as c:
        cand = {"contract": leg["contract"], "underlying": "NIFTY", "option_type": "CE", "row": leg, "lastPrice": 120.0}
        assert main._fno_v6_real_entry(c, v["tag"], v, cand, now=at(11, 0)) == "skipped_parked"
        assert c.execute("SELECT COUNT(*) FROM real_fo_positions").fetchone()[0] == 0


@pytest.fixture
def held(monkeypatch):
    """ORB5 bought through main._fno_momo_step with the real mirror booby-trapped."""
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "_fno_v6_real_entry", lambda *a, **k: pytest.fail("offered to the real mirror"))
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda *a, **k: pytest.fail("real close"))
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    frame(at(9, 53), [26050.0])
    live(26052.0)
    with main.closing(main.get_db()) as c:
        main._fno_momo_step(c, now=at(9, 53), now_ts=TS0, snapshot={}, variant=ORB5)
        r, = rows_of(c, "open")
        assert (r["option_type"], r["entry_price"], r["stop_price"]) == ("CE", 120.0, 72.0) and " 26050 CE" in r["contract"]
        yield c


def step(c, now, ts):
    main._fno_momo_step(c, now=now, now_ts=ts, snapshot={}, variant=ORB5)


def test_index_target_and_one_trade_a_day(held):
    risk = json.loads(rows_of(held, "open")[0]["entry_meta"])["risk"]
    step(held, at(9, 54), TS0 + 30)
    assert len(rows_of(held, "open")) == 1
    live(26050 + 2 * risk, TS0 + 60)
    step(held, at(9, 55), TS0 + 60)
    assert [r["close_reason"] for r in rows_of(held, "closed")] == ["index_target"]
    ivp._ST["day"] = None
    live(26052.0, TS0 + 90)
    step(held, at(9, 56), TS0 + 90)
    assert rows_of(held, "open") == []


def test_premium_trailing_sl(held, monkeypatch):
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain(scale=2.0))
    step(held, at(9, 54), TS0 + 30)
    assert rows_of(held, "open")[0]["stop_price"] == pytest.approx(240 * 0.6)  # armed: trails 40% under the peak
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain(scale=1.1))
    step(held, at(9, 55), TS0 + 60)
    r, = rows_of(held, "closed")
    assert r["close_reason"] == "trailing_sl" and r["close_price"] == pytest.approx(132.0)  # the quote seen, below the stop


def test_out_by_1510_the_same_day(held):
    step(held, at(15, 10), TS0 + 19000)
    assert [r["close_reason"] for r in rows_of(held, "closed")] == ["eod_1510"]


def test_vix_missing_is_a_logged_skip(monkeypatch):
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    ivp._VIX["closes"] = {}
    live(26052.0)
    with main.closing(main.get_db()) as c:
        for now in (at(9, 53), at(10, 5)):
            frame(now, [26050.0])
            step(c, now, TS0)
        assert rows_of(c, "open") == []
        assert [tuple(r) for r in c.execute("SELECT tag, skip FROM fno_momo_scan_log")] == [(ORB5["tag"], "skipped_vix_missing")]
    src = open(ivp.__file__).read().split("PAPER ONLY", 1)[1].split('"""', 1)[1].lower()
    gate = "if not m._fno_v6_parked(tag):"
    assert src.count("real_entry") == 1 and gate in src and src.index(gate) < src.index("m._fno_v6_real_entry(") < src.index(gate) + 400   # B-2317
    assert not re.search("kotak", src
                         .replace("kotak_fo_candle_feed", "").replace("kotak_trading_symbol", "").replace("_fno_kotak_spot_cache", ""))
