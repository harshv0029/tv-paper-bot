"""B-1772: exit grid (trail 2/5, hold 15/30, +12% target) on the B-1771 lev40 ATM-chain twin. PAPER ONLY."""
import main
import strategy_registry as sr
from tests.test_fno_atmchain_b1757 import ACTIVE

GRID = [v for v in ACTIVE if v["tag"] in main.FNO_MOMO_ATMCL_GRID_TAGS]


def test_grid_shape_and_tags():
    assert len(GRID) == 4 and list(ACTIVE[-4 - (len(main.FNO_MOMO_B1798_GRID) + len(main.FNO_MOMO_B1835_WEEKLY) + len(main.FNO_MOMO_B1836_ATRSTOP) + len(main.FNO_MOMO_B1866_GRID) + len(main.FNO_MOMO_B1891_GRID) + len(main.FNO_MOMO_B1926_GRID) + len(main.FNO_MOMO_B2052_GRID) + len(main.FNO_MOMO_B2053_GRID) + len(main.FNO_MOMO_B2076_GRID) + len(main.FNO_MOMO_B2101_GRID)):len(ACTIVE) - (len(main.FNO_MOMO_B1798_GRID) + len(main.FNO_MOMO_B1835_WEEKLY) + len(main.FNO_MOMO_B1836_ATRSTOP) + len(main.FNO_MOMO_B1866_GRID) + len(main.FNO_MOMO_B1891_GRID) + len(main.FNO_MOMO_B1926_GRID) + len(main.FNO_MOMO_B2052_GRID) + len(main.FNO_MOMO_B2053_GRID) + len(main.FNO_MOMO_B2076_GRID) + len(main.FNO_MOMO_B2101_GRID))]) == GRID  # B-1798 grid follows
    got = {v["tag"].split("__")[-2]: (v["trail"], v.get("target"), v["max_hold_s"]) for v in GRID}
    assert got == {"trail5_hold15": (0.05, None, 900), "trail2_hold30": (0.02, None, 1800),
                   "trail5_hold30": (0.05, None, 1800), "trail5_tgt12_hold30": (0.05, 0.12, 1800)}
    for v in GRID:
        assert v["gate"] == main.FNO_ATMC_GATE and v["min_leverage"] == 40.0
        assert v["tag"].startswith("fno_atmchain_momo__atm10_mom5m15m_idxconfirm_delta_ivrel_lev40__long_opt__5m__")
        assert v["tag"] in main._FNO_MOMO_STATES


def test_grid_registered_paper_only():
    for v in GRID:
        d = next(x for x in sr.REGISTRY if x.name == v["tag"])
        assert d.metrics is None and d.categories == (sr.TradeCategory.OPTIONS,) and not d.is_wired()
        assert main._is_strategy_viable_for_real_money(v["tag"], check_switch=False) is False


import pytest  # noqa: E402
from tests.test_fno_atmchain_b1757 import MON, T0, UP, _hold, db  # noqa: E402,F401

BYK = {v["tag"].split("__")[-2]: v for v in GRID}


@pytest.mark.parametrize("knob,now_off,px,want", [
    ("trail2_hold30", 900, 101.5, []),                         # 15 min no longer exits
    ("trail2_hold30", 1800, 101.5, ["time_exit_30min"]),
    ("trail5_hold15", 900, 101.5, ["time_exit_15min"]),
    ("trail5_hold30", 120, 98.5, []),                          # inside the 5% trail (stop 95.95)
    ("trail5_hold30", 120, 95.5, ["trailing_sl"]),
    ("trail5_tgt12_hold30", 120, 112.5, ["target_hit"]),
])
def test_grid_exits(db, knob, now_off, px, want):
    v = BYK[knob]
    _hold(db, v["tag"], T0, [[T0, 100.0], [T0 + 60, 101.0]])
    db.execute("UPDATE fno_momo_paper_trades SET stop_price = ?", (round(101 * (1 - v["trail"]), 4),))
    db.commit()
    snap = {"ok": True, "groups": {}, "index_pct": UP, "index_detail": {}}
    acts = main._fno_momo_step(db, now=MON, snapshot=snap, now_ts=T0 + now_off, variant=v, quote=lambda c, u: px)
    assert [a["reason"] for a in acts] == want
