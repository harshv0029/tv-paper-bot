"""B-1771: ATM-chain paper twin that only takes legs with premium leverage >= 40 (View 6 30-Nov learning)."""
import main
import strategy_registry as sr
from tests.test_fno_atmchain_b1757 import (ACTIVE, UP, MON, T0, _chains, _env, _get, _leg, _mom, _nifty,  # noqa: F401
                                           db)

VL = next(v for v in ACTIVE if v["tag"] == main.FNO_MOMO_ATMCL_TAG)  # B-1780: the grid also has lev40 tags


def test_leverage_formula_uses_spot_then_strike():
    assert main._fno_atmc_leverage({"underlyingValue": 26000.0}, {"delta": -0.5}, 100.0) == 130.0
    assert main._fno_atmc_leverage({"strikePrice": 64000}, {"delta": 0.55}, 1400.0) == round(0.55 * 64000 / 1400, 2)
    assert main._fno_atmc_leverage({"underlyingValue": 26000.0}, {"delta": None}, 100.0) is None


def test_low_leverage_monthly_leg_skipped_only_by_the_twin():
    rows = _nifty()                       # NIFTY premium 100, spot 25010, delta 0.5 -> leverage ~125
    a = _get(rows, 25050, "CE")
    _mom(a, 80.0, 95.0)
    bn = [_leg("BANKNIFTY", k, ot, 1400.0, 52020.0) for k in range(51500, 52600, 100) for ot in ("CE", "PE")]
    b = _get(bn, 52000, "CE")             # leverage 0.5 x 52020 / 1400 ~ 18.6
    b["lastPrice"] = 1400.0
    main._FNO_ATMC_HIST[b["contract"]] = [(T0 - 930, 1000.0), (T0 - 330, 1200.0), (T0 - 60, 1400.0)]  # best score
    ch = _chains({"NIFTY": rows, "BANKNIFTY": bn})
    cand, m, _ = main._fno_momo_pick_atmc(ch, UP, MON, T0)
    assert cand["underlying"] == "BANKNIFTY" and m["leverage"] < 40          # plain twin: score wins
    cand, m, checked = main._fno_momo_pick_atmc(ch, UP, MON, T0, VL["min_leverage"])
    assert cand["contract"] == a["contract"] and m["leverage"] >= 40
    assert {x["contract"]: x["skip"] for x in checked}[b["contract"]] == "skipped_low_leverage"


def test_registered_paper_only_twin():
    assert VL["tag"] == main.FNO_MOMO_ATMCL_TAG and VL["gate"] == main.FNO_ATMC_GATE and VL["min_leverage"] == 40.0
    assert ACTIVE[-5 - (len(main.FNO_MOMO_B1798_GRID) + len(main.FNO_MOMO_B1835_WEEKLY) + len(main.FNO_MOMO_B1836_ATRSTOP) + len(main.FNO_MOMO_B1866_GRID) + len(main.FNO_MOMO_B1891_GRID) + len(main.FNO_MOMO_B1926_GRID) + len(main.FNO_MOMO_B2052_GRID) + len(main.FNO_MOMO_B2053_GRID) + len(main.FNO_MOMO_B2076_GRID) + len(main.FNO_MOMO_B2101_GRID))] is VL and VL["trail"] == 0.02
    d = next(x for x in sr.REGISTRY if x.name == VL["tag"])
    assert d.metrics is None and d.categories == (sr.TradeCategory.OPTIONS,) and not d.is_wired()
    assert main._is_strategy_viable_for_real_money(VL["tag"], check_switch=False) is False
