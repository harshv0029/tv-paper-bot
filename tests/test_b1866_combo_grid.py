"""B-1866 (user 2026-12-04): View 6 combination grid + View 7 additions, PAPER ONLY."""
import main
import fno_multileg as ml


def test_v6_grid_size_and_unique_tags():
    g = main.FNO_MOMO_B1866_GRID
    assert len(g) == 32
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]
    assert len(tags) == len(set(tags))
    assert all(v in main.FNO_MOMO_VARIANTS for v in g)


def test_v6_grid_is_paper_only():
    for v in main.FNO_MOMO_B1866_GRID:
        assert main._fno_v6_parked(v["tag"]) and v["tag"] in main.FNO_V6_PARKED_TAGS
    base = "fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40__long_opt__5m__trail2_hold15__v1"
    assert not main._fno_v6_parked(base)  # the live bases keep their real path


def test_v6_grid_knobs():
    by = {v["tag"]: v for v in main.FNO_MOMO_B1866_GRID}
    v = by["fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40_cmb_weekly_atrstop1p0__long_opt__5m__trail5_hold45__v1"]
    assert v["underlyings"] == ("NIFTY", "SENSEX") and v["atr_stop_k"] == 1.0
    assert v["trail"] == 0.05 and v["max_hold_s"] == 2700 and v["min_leverage"] == 40.0
    assert v["gate"] == "atmchain_v1" and "target" not in v and v["universe"] == main.FNO_MOMO_UNION_UNIVERSE
    n = by["fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_cmb_niftyonly__long_opt__5m__trail8_hold60__v1"]
    assert n["underlyings"] == ("NIFTY",) and "min_leverage" not in n and n["max_hold_s"] == 3600
    f = main._fno_variant_leg_filter(n, 0.0, "2026-12-04")
    assert f({"contract": "x"}, "BANKNIFTY", 50.0) == "skipped_variant_index"


def test_v7_additions():
    tags = {v["tag"] for v in ml.VARIANTS}
    assert len(ml.VARIANTS) == 87 and len(tags) == 87  # 15 (B-2360) + 12 (B-2352) + 21 + 8 (B-1891) + 8 (B-1926) + 10 (B-2078 / B-2079) + 4 (B-2252) + 3 (B-2257) + 3 (B-2258) + 1 (B-2259)
    assert "fno_multileg__dspread2_mom5m15m_idxdir_delta_ivatm_lev40__debit_long__5m__trail2_hold15__v1" in tags
    assert "fno_multileg__lstrang4_brk15__neutral_long__5m__tgt12_hold30__v1" in tags
    v6 = {v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS}
    assert all(v["parent"] in v6 for v in ml.VARIANTS if v["structure"] == "dspread")
