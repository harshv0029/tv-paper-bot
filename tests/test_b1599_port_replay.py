"""B-1599: the fast line fits and the room gate in scripts/b1599_port_replay.py equal the research and the bot's own rule."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import b1599_port_replay as P  # noqa: E402
import elder_patterns_research as EP  # noqa: E402


def bars(seed, n=700):
    r = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(r.normal(0, 0.015, n)))
    o = np.r_[c[0], c[:-1]] * (1 + r.normal(0, 0.004, n))
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * (1 + abs(r.normal(0, 0.006, n))),
                         "Low": np.minimum(o, c) * (1 - abs(r.normal(0, 0.006, n))), "Close": c,
                         "Volume": r.integers(1000, 9000, n).astype(float)}, index=pd.bdate_range("2020-01-01", periods=n))


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_fast_detectors_equal_the_research(seed):
    df = bars(seed)
    for kind in ("asc", "sym"):
        for vol in (False, True):
            for got, want in zip(P.triangle(df, kind, vol, tol=0.01), EP.d_triangle(df, kind, vol, tol=0.01)):
                assert (np.asarray(got, bool) == np.asarray(want, bool)).all()
    a, b = P.channel(df, 30, 0.5), EP.d_channel(df, 30, 0.5)
    assert a[0].sum() > 0 and (a[0].to_numpy() == b[0].to_numpy()).all() and (a[1].to_numpy() == b[1].to_numpy()).all()


@pytest.mark.parametrize("direction", ["long", "short"])
def test_room_gate_is_the_bots_min_reward_rule(direction):
    import main
    df = bars(4)
    rr, k = 0.5, 1.5
    got = np.flatnonzero(P.roomgate(df, rr, k)[direction])
    got = got[got >= 150]
    want = [i for i in range(150, len(df))
            if main.brk20_min_rr_entry_signal(df.iloc[:i + 1], direction=direction, atr_mult=k, min_rr=rr)]
    assert list(got) == want and want


def test_rules_have_unique_tags_and_every_rule_runs():
    df = bars(5)
    seen = set()
    for tf in ("1d", "4h"):
        for fam, var, p, hold, fn in P.rules(tf):
            pre = P.precompute(df, fn)
            assert set(np.unique(pre["sig"])) <= {-1, 0, 1} and len(pre["xl"]) == len(df)
            seen.add(P.tag(fam, var, "long", tf, p, hold, 1.5, "fixed"))
    assert len(seen) == sum(len(list(P.rules(tf))) for tf in ("1d", "4h"))


def test_a_signal_uses_no_later_bar():
    df = bars(6)
    cut = df.iloc[:500]
    for fam, var, p, hold, fn in P.rules("1d"):
        assert (P.precompute(df, fn)["sig"][:500] == P.precompute(cut, fn)["sig"]).all(), (fam, var, p)


def test_kalman_once_per_stock_equals_the_research():
    df = bars(7)
    cells = {(p["ve"], p["z"]): (s, xl, xs) for _f, _v, p, s, _h, xl, xs in P.CX.kalman_cells(df["Close"].to_numpy(float), "5m")}
    for ve, z in ((1e-3, 1.0), (1e-3, 2.0), (1e-4, 1.0), (1e-4, 2.0)):
        s, xl, xs = cells[(P.CX.kf(ve * 1e4) + "e4", P.CX.kf(z))]
        got = P._kalman(ve, z)(df)
        assert (got["long"] == (s > 0)).all() and (got["short"] == (s < 0)).all() and (s != 0).any()
        assert (got["exit_long"] == xl).mean() > 0.999 and (got["exit_short"] == xs).mean() > 0.999
