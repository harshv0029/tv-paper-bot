"""B-1798: View 6 paper grid with per-variant leg filters (premium cap, index list, expiry day, entry window, premium
breakout). Earlier variants carry none of the keys, so they behave as before. PAPER ONLY."""
import datetime as dt

import main
import strategy_registry as sr


def _v(**kw):
    return dict({"tag": "t", "gate": main.FNO_ATMC_GATE}, **kw)


def test_no_filter_for_existing_variants():
    keys = ("max_premium", "underlyings", "expiry_only", "breakout_s", "entry_window")
    old = [v for v in main.FNO_MOMO_ALL_VARIANTS
           if v not in main.FNO_MOMO_B1798_GRID and v not in main.FNO_MOMO_B1835_WEEKLY
           and v not in main.FNO_MOMO_B1866_GRID and v not in main.FNO_MOMO_B1891_GRID]  # B-1835 and B-1866 set underlyings
    assert old and all(not any(k in v for k in keys) for v in old)
    assert all(main._fno_variant_leg_filter(v, 0.0, "2026-12-02") is None for v in old)


def test_grid_tags_registered_and_paper_only():
    g = main.FNO_MOMO_B1798_GRID
    assert len(g) == 10 and len({v["tag"] for v in g}) == 10
    names = {d.name for d in sr.REGISTRY}
    assert all(v["tag"] in names and v["tag"] in main._FNO_MOMO_STATES for v in g)
    assert all(v["universe"] == "atm10_top5" for v in g)


def test_premium_index_and_expiry_filters():
    r = {"contract": "NIFTY 26000 CE 02-Dec-2026"}
    f = main._fno_variant_leg_filter(_v(max_premium=50.0), 0.0, "2026-12-02")
    assert f(r, "NIFTY", 49.0) is None and f(r, "NIFTY", 51.0) == "skipped_premium_above_cap"
    f = main._fno_variant_leg_filter(_v(underlyings=("NIFTY", "SENSEX")), 0.0, "2026-12-02")
    assert f(r, "NIFTY", 10) is None and f(r, "BANKNIFTY", 10) == "skipped_variant_index"
    f = main._fno_variant_leg_filter(_v(expiry_only=True), 0.0, "2026-12-02")
    assert f(r, "NIFTY", 10) is None
    assert f({"contract": "NIFTY 26000 CE 09-Dec-2026"}, "NIFTY", 10) == "skipped_not_expiry_day"


def test_premium_breakout(monkeypatch):
    now = 10_000.0
    hist = {"C": [(now - 900 + i * 60, 100.0 + (i % 3)) for i in range(15)]}  # 15 min of samples, high 102
    monkeypatch.setattr(main, "_fno_leg_hist", lambda c: hist.get(c))
    f = main._fno_variant_leg_filter(_v(breakout_s=900), now, "d")
    assert f({"contract": "C"}, "NIFTY", 103.0) is None
    assert f({"contract": "C"}, "NIFTY", 101.0) == "skipped_no_premium_breakout"
    hist["C"] = hist["C"][-3:]  # only 3 min of history
    assert f({"contract": "C"}, "NIFTY", 103.0) == "skipped_breakout_warming_up"


def test_entry_window():
    v = _v(entry_window=(600, 780))
    assert main._fno_variant_window_skip(v, dt.datetime(2026, 12, 2, 12, 59)) is None
    assert main._fno_variant_window_skip(v, dt.datetime(2026, 12, 2, 9, 45)) == "skipped_outside_variant_window"
    assert main._fno_variant_window_skip(v, dt.datetime(2026, 12, 2, 13, 1)) == "skipped_outside_variant_window"
    assert main._fno_variant_window_skip(_v(), dt.datetime(2026, 12, 2, 9, 15)) is None


def test_atmc_picker_applies_leg_filter(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_fno_atmc_skip", lambda *a, **k: None)
    monkeypatch.setattr(main, "_fno_option_metrics", lambda r, now: {"delta": 0.5, "iv_pct": 10.0})
    monkeypatch.setattr(main, "_fno_chg_window", lambda *a, **k: (1.0, None))
    row = {"contract": "NIFTY 26000 CE 02-Dec-2026", "lastPrice": 80, "optionType": "CE", "strikePrice": 26000,
           "underlyingValue": 26000, "numberOfContractsTraded": 5000}
    chains = {"NIFTY": ([row], 26000)}
    lf = lambda r, u, px: calls.append(px) or "skipped_premium_above_cap"  # noqa: E731
    cand, _, checked = main._fno_momo_pick_atmc(chains, {}, dt.datetime(2026, 12, 2, 11), 0.0, leg_filter=lf)
    assert cand is None and calls == [80.0] and checked[0]["skip"] == "skipped_premium_above_cap"
    cand, _, _ = main._fno_momo_pick_atmc(chains, {}, dt.datetime(2026, 12, 2, 11), 0.0)
    assert cand is not None
