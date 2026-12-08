"""B-1891 (user 2026-12-07): View 6 stage-3 paper grid (dte <= 1, roomier exits) + View 7 spreads. PAPER ONLY."""
import fno_multileg as ml
import main


def test_v6_stage3_grid_paper_only():
    g = main.FNO_MOMO_B1891_GRID
    assert len(g) == 32 and all(v in main.FNO_MOMO_VARIANTS for v in g)
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]
    assert len(tags) == len(set(tags))
    assert all(main._fno_v6_parked(v["tag"]) and v["tag"] in main.FNO_V6_PARKED_TAGS for v in g)
    assert not main._fno_v6_parked("fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40__long_opt__5m__trail2_hold15__v1")


def test_v6_stage3_knobs_and_dte_filter():
    by = {v["tag"]: v for v in main.FNO_MOMO_B1891_GRID}
    v = by["fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_lev40_c3_niftyonly_dte1__long_opt__5m__trail10_hold120__v1"]
    assert v["trail"] == 0.10 and v["max_hold_s"] == 7200 and v["max_dte_days"] == 1 and v["underlyings"] == ("NIFTY",)
    f = main._fno_variant_leg_filter(v, 0.0, "2026-12-07")
    assert f({"contract": "NIFTY 25950 CE 08-Dec-2026"}, "NIFTY", 90.0) is None
    assert f({"contract": "NIFTY 25950 CE 15-Dec-2026"}, "NIFTY", 90.0) == "skipped_dte_above_cap"
    assert f({"contract": "garbled"}, "NIFTY", 90.0) == "skipped_dte_above_cap"
    assert f({"contract": "NIFTY 25950 CE 08-Dec-2026"}, "SENSEX", 90.0) == "skipped_variant_index"
    a = by["fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm_c3_all__long_opt__5m__trail5_hold90__v1"]
    assert main._fno_variant_leg_filter(a, 0.0, "2026-12-07") is None  # no leg filter: unchanged behaviour
    assert main._fno_leg_dte_days("NIFTY 25950 CE 07-Dec-2026", "2026-12-07") == 0


def test_v7_stage3_spreads():
    c3 = [v for v in ml.VARIANTS if "_c3_" in v["tag"]]
    assert len(c3) == 8
    v6 = {v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS}
    assert all(v["parent"] in v6 and v["structure"] == "dspread" for v in c3)
    assert {v["hold_min"] for v in c3} == {60, 90}
