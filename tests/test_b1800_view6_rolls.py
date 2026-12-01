"""B-1800 (user 2026-12-01): View 6 variants display as <roll>_SINGLE_<tag>, roll = age order (oldest = 1).
Append-only roll file; tags themselves stay immutable."""
import json
import pathlib

from fastapi.testclient import TestClient

import main

ROLLS = json.loads((pathlib.Path(main.__file__).parent / "docs" / "view6_rolls.json").read_text())["rolls"]


def test_every_view6_variant_has_a_unique_contiguous_roll():
    tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]
    missing = [t for t in tags if t not in ROLLS]
    assert not missing, "run: python3 scripts/view6_rolls.py"
    assert sorted(ROLLS.values()) == list(range(1, len(ROLLS) + 1))


def test_oldest_first_and_frozen_numbers():
    assert ROLLS["fno_mostactive_momo__top3_max_gain__long_opt__5m__trail2__v1"] == 1          # B-1676, 23 Nov
    assert ROLLS["fno_atmchain_momo__atm10_mom5m15m_idxconfirm_delta_ivrel__long_opt__5m__trail2_hold15__v1"] == 17
    assert ROLLS["fno_atm10top5_momo__mom5m15m_idxdir_delta_ivatm__long_opt__5m__trail2_hold15__v1"] == 29
    assert ROLLS["fno_atm10top5_momo__trendday_nobreadth_pullback5m_delta_ivrel_lev40_brk15__long_opt__5m__trail5_hold30__v1"] == 56


def test_name_format_and_unknown_tag_unchanged():
    t = "fno_mostactive_momo__top3_max_gain__long_opt__5m__trail2__v1"
    assert main._fno_v6_name(t) == "1_SINGLE_" + t
    assert main._fno_v6_name("x") == "x"


def test_api_carries_roll_and_name(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    j = TestClient(main.app).get("/fno-momo-paper?limit=1").json()
    assert j["name"] == main._fno_v6_name(j["tag"])
    for t, v in j["variants"].items():
        assert v["roll"] == ROLLS[t] and v["name"] == f"{ROLLS[t]}_SINGLE_{t}"
