"""Result files of research runs become registry rows: figures unchanged, names six parts, a known name gets the next version."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import additive_cells_rows as A  # noqa: E402


def test_both_kinds_of_file():
    sums = {"gain": 0.6, "loss": 0.4, "gain_g": 0.7, "loss_g": 0.3, "n": 10, "wins": 4, "held": 20}
    a, = A.rows({"cells": {"f__v__long__1d__atr2__v1": sums, "f__v__long__1d__atr3__v1": dict(sums, n=0)}}, set())
    m = a["metrics"]
    assert (m["pfnet"], m["pfgross"], m["win_pct"], m["avg_net_pct"], m["avg_held_hours"], m["ret_per_day_pct"]) == (1.5, 2.3333, 40.0, 2.0, 12.5, 1.0)
    b, = A.rows({"results": {"f__v__short__15m__atr2__v1": {"n": 5, "pfnet": 0.9, "pfgross": 1.2, "win_pct": 40, "avg_net_pct": -0.1, "avg_held_bars": 5}}}, set())
    assert b["metrics"]["pfnet"] == 0.9 and b["metrics"]["avg_held_hours"] == 1.25 and b["metrics"]["ret_per_day_pct"] == -0.1


def test_names():
    assert A.clean("a__b__long__1d__atr2__v1", {"a__b__long__1d__atr2__v1", "a__b__long__1d__atr2__v2"}) == "a__b__long__1d__atr2__v3"
    assert A.clean("oneil_pivot__breakout__long__1w__atr2__v1__x__oneil_overhead__supply__long__1w__ps30__v1", set()) == "oneil_pivot__breakout__long__1w__atr2_fltoverheadps30__v1"
