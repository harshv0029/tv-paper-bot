"""B-1777 (user 2026-11-30 23:15 IST): the six most-active View 6 variants are retired and each gets an ATM +-10
universe twin (same checks, ranking and exits; candidates = every index's ATM +-10 legs from the tape's cached chain);
the off-hours Upstash slowdowns are removed. PAPER ONLY. Run: pytest tests/test_b1777_atm10_twins.py"""
import pytest

import main
import strategy_registry as sr
from tests.test_fno_atmchain_b1757 import _chains, _env, _get, _hold, _mom, _nifty, UP  # noqa: F401 (_env autouse)
from tests.test_fno_momo_paper_b1676 import MON, T0, _open, db  # noqa: F401 (db autouse)

ACTIVE = main.FNO_MOMO_VARIANTS  # captured before the shared db fixture narrows it
TWINS = main.FNO_MOMO_ATM10_TWINS
OLD = main.FNO_MOMO_MOSTACTIVE_B1777


def test_twins_mirror_the_retired_variants():
    assert len(TWINS) == len(OLD) == 6 and all(o.get("retired") for o in OLD)
    for t, o in zip(TWINS, OLD):
        assert t["tag"] == o["tag"].replace("fno_mostactive_momo__", "fno_atmchain_momo__atm10_")
        assert {k: v for k, v in t.items() if k not in ("tag", "universe")} == {
            k: v for k, v in o.items() if k not in ("tag", "retired")}
        assert main._fno_momo_is_atm10(t) and not t.get("retired") and t in ACTIVE
        assert o in main.FNO_MOMO_RETIRED_VARIANTS and o not in ACTIVE
        d = next(x for x in sr.REGISTRY if x.name == t["tag"])
        assert d.metrics is None and not d.is_wired() and d.categories == (sr.TradeCategory.OPTIONS,)
        assert main._is_strategy_viable_for_real_money(t["tag"], check_switch=False) is False


def test_groups_from_cache_only_while_fresh():
    main._FNO_ATMC_CACHE.update(ts=T0 - 60, chains=_chains({"NIFTY": _nifty()}))
    g = main._fno_atm10_groups(T0)
    assert list(g) == ["NIFTY"] and len(g["NIFTY"]) == 42
    assert main._fno_atm10_groups(T0 + main.FNO_ATMC_CHAIN_MAX_AGE_S + 61) == {}


def test_pick_reads_every_atm_leg_and_its_own_history(monkeypatch):
    rows = _nifty()
    main._FNO_ATMC_CACHE.update(ts=T0 - 60, chains=_chains({"NIFTY": rows}))
    g = main._fno_atm10_groups(T0)
    far = g["NIFTY"][-1]  # rank 42: never inside a top-5 cap
    _mom(far, 80.0, 90.0)
    near = g["NIFTY"][0]
    _mom(near, 99.0, 99.5)
    monkeypatch.setattr(main, "_fno_momo_v3_skip",  # selection only: any leg with a 5-min change passes
                        lambda *a, **k: None if a[3].get("chg5_pct") is not None else "skipped_momentum_warming_up")
    cand, m, checked = main._fno_momo_pick_v3(g, UP, {}, MON, T0, atm=True)
    assert len(checked) == 42 and cand["contract"] == far["contract"]
    assert m["chg5_pct"] == pytest.approx((100.0 / 90.0 - 1) * 100, abs=0.01)
    cand0, *_ = main._fno_momo_pick_v3(g, UP, {}, MON, T0)  # most-active path: top-5 cap, other history
    assert cand0 is None or cand0["contract"] != far["contract"]


def test_scan_skips_when_chain_unavailable(db):
    v = TWINS[0]
    main._FNO_MOMO_STATES[v["tag"]]["last_scan_ts"] = 0.0
    snap = {"ok": True, "groups": {}, "index_pct": UP, "index_detail": {}}
    main._fno_momo_step(db, now=MON, snapshot=snap, now_ts=T0, variant=v)
    assert main._FNO_MOMO_STATES[v["tag"]]["last_scan"]["skip"] == "skipped_atm_chain_unavailable"
    assert _open(db) is None


def test_no_rank_exit_for_a_twin(db):
    path = [[T0 - 120, 100.0], [T0 - 60, 101.0]]
    snap = {"ok": True, "groups": {"NIFTY": []}, "index_pct": UP, "index_detail": {}}
    _hold(db, TWINS[0]["tag"], T0 - 120, path)
    assert main._fno_momo_step(db, now=MON, snapshot=snap, now_ts=T0, variant=TWINS[0], quote=lambda c, u: 101.5) == []
    assert _open(db) is not None


def test_offhours_upstash_slowdowns_removed(monkeypatch):
    assert main._UPSTASH_OFF_HOURS_SLOWDOWN == 1 and main.CLOSED_MARKET_UPSTASH_SLOWDOWN == 1
    monkeypatch.setattr(main, "_upstash_budget_level", lambda: 0)
    for closed in (True, False):
        monkeypatch.setattr(main, "all_markets_closed", lambda *a, closed=closed, **k: closed)
        monkeypatch.setattr(main, "_upstash_in_market_hours", lambda: False)
        assert main._upstash_noncritical_interval(300) == 300
    monkeypatch.setattr(main, "_upstash_budget_level", lambda: 2)
    assert main._upstash_noncritical_interval(300) is None  # the budget guard still applies
