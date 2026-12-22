"""B-1786 (user 2026-12-01): every View 6 variant's entry candidates = each index's ATM +-10 legs + its top-5 most-traded
contracts. PAPER ONLY. Run: pytest tests/test_b1786_union_all_variants.py"""
import main
from tests.test_fno_atmchain_b1757 import _chains, _env, _nifty, UP  # noqa: F401 (_env autouse)
from tests.test_fno_momo_paper_b1676 import MON, T0, db  # noqa: F401 (db autouse)

ALL = main.FNO_MOMO_ALL_VARIANTS


def test_every_variant_reads_the_union():
    legacy = ("basic", "strict", "oigreeks", "strict_oigreeks")  # the b1676 db fixture lifts these for its own tests
    rest = [v for v in ALL if v["gate"] not in legacy]
    assert len(ALL) == 188 and len(rest) == 182  # B-2101: +3  # B-2076: +4  # B-2052/B-2053: +42  # B-1926: +15 (2 on the legacy top3 gate)  # B-1891: +32  # B-1866: +32  # B-1798: +10; B-1835/B-1836: +4 and all(v["universe"] == "atm10_top5" for v in rest)
    assert all(main._fno_momo_is_atm10(v) and main._fno_top5_src(v, {"X": []}) == {"X": []} for v in rest)
    import pathlib
    src = (pathlib.Path(main.__file__)).read_text()
    assert 'for _v in FNO_MOMO_ALL_VARIANTS:\n    _v["universe"] = FNO_MOMO_UNION_UNIVERSE' in src


def test_chain_missing_keeps_the_top5_half():
    main._FNO_ATMC_CACHE.update(ts=0.0, chains={})
    top = {"NIFTY": [{"contract": f"N{i}"} for i in range(8)]}
    assert [r["contract"] for r in main._fno_atm10_groups(T0, top)["NIFTY"]] == ["N0", "N1", "N2", "N3", "N4"]
    assert main._fno_atm10_groups(T0) == {}


def test_rank_gate_picks_from_the_atm_legs_too():
    rows = _nifty()
    main._FNO_ATMC_CACHE.update(ts=T0 - 60, chains=_chains({"NIFTY": rows}))
    g = main._fno_atm10_groups(T0, {"NIFTY": []})
    best = max((r for r in g["NIFTY"] if main._fno_num(r.get("pChange")) > 0 and main._fno_num(r.get("lastPrice")) > 0),
               key=lambda r: main._fno_num(r["pChange"]), default=None)
    got = main._fno_momo_pick(g, "", top_n=None)
    assert best is None and got is None or got["contract"] == best["contract"]
    assert main._fno_momo_pick(g, "") is None or main._fno_momo_pick(g, "")["rank"] <= main.FNO_MOMO_TOP_N


def test_step_wires_union_for_mtf_v2_and_rank_gates():
    import inspect
    src = inspect.getsource(main._fno_momo_step)
    assert "B-1786: mtf_v2 on the union" in src and "_fno_momo_pick(ug, day, top_n=None)" in src
