"""B-2098 (user 2026-12-22): live list = Nifty 200 + the highest-ranked Nifty 500 names outside it, up to 250."""
import json
import os
from unittest.mock import patch

import numpy as np
import pandas as pd

import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _json(name):
    with open(os.path.join(ROOT, "docs", name)) as f:
        return json.load(f)


def test_extras_fill_to_size_in_rank_order_and_skip_known_or_untradable():
    f = main._universe_extras
    assert f(["A", "B"], ["B", "X", "Y", "Z"], ["A", "B", "Y", "Z"], 3) == ["Y"]
    assert f(["A", "B"], ["Y", "Y", "Z"], ["Y", "Z"], 10) == ["Y", "Z"]  # no duplicates, short ranking is fine
    assert f(["A", "B"], ["Y"], ["Y"], 2) == [] and f(["A"], [], ["Y"], 5) == []


def test_live_list_is_250_with_the_extras_last():
    u, extras = main.NSE_FULL_UNIVERSE, main._UNIVERSE_EXTRA_LIST
    assert main.TRADING_UNIVERSE_SIZE == 250 and len(u) == len(set(u)) == 250
    n200 = set(_json("nifty200_universe.json")["symbols"])
    assert u[-len(extras):] == extras and not set(extras) & n200 and set(u) - set(extras) <= n200
    assert set(extras) <= set(main._load_nse_universe_from_file())
    order = [s for s in _json("nifty_next_ranked.json")["symbols"] if s in set(extras)]
    assert order == extras  # rank order
    wl = [c["symbol"] for c in main.WATCHLIST if c["symbol"].endswith(".NS")]
    assert wl[-len(extras):] == extras  # the bar sweep reaches every Nifty 200 name first
    assert set(extras) <= set(main.SWING_WATCHLIST)


def test_every_extra_has_a_sector_so_the_sector_cap_applies():
    assert [s for s in main._UNIVERSE_EXTRA_LIST if not main._sector_of_symbol().get(s)] == []


def test_missing_ranking_keeps_the_nifty_200():
    with patch("os.path.join", return_value="/nonexistent/nifty_next_ranked.json"):
        assert main._load_ranked_next_from_file() == []


def test_sector_rotation_ranks_stay_inside_the_nifty_200(monkeypatch):
    names = [f"S{i}.NS" for i in range(6)] + ["EXTRA.NS"]
    monkeypatch.setattr(main, "_sector_map_cache", {s: "Tech" for s in names})
    idx = pd.date_range("2026-01-01", periods=40, freq="B")
    up = {s: pd.DataFrame({"Close": np.linspace(100, 110 + i, 40)}, index=idx) for i, s in enumerate(names)}
    down = {s: pd.DataFrame({"Close": np.linspace(110 + i, 100, 40)}, index=idx) for i, s in enumerate(names)}
    assert "EXTRA.NS" in main.sector_rotation_picks(up, L=5, N=7) + main.sector_rotation_weak_picks(down, 5, 7)
    monkeypatch.setattr(main, "UNIVERSE_EXTRA_SYMBOLS", frozenset({"EXTRA.NS"}))
    a, b = main.sector_rotation_picks(up, L=5, N=7), main.sector_rotation_weak_picks(down, 5, 7)
    assert len(a) == len(b) == 6 and "EXTRA.NS" not in a + b


def test_gap_short_and_rs_ranks_leave_the_extras_out():
    src = open(main.__file__).read()
    assert 'NSE_FULL_UNIVERSE if s.endswith(".NS") and s not in UNIVERSE_EXTRA_SYMBOLS)' in src
    assert "_v[0] is not None and _s not in UNIVERSE_EXTRA_SYMBOLS})" in src
