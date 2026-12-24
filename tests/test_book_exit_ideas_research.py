"""B-536 / B-538 / B-604 / B-605 research harness: fills, mirror and sizing on hand-made bars."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import book_exit_ideas_research as b  # noqa: E402

NO = lambda n: np.zeros(n, bool)  # noqa: E731


def test_stop_is_gap_aware_and_size_scales_the_return():
    o = np.array([100.0, 100, 90, 90]); h = o + 1; l = o - 1; c = o.copy()
    ent = np.array([True, False, False, False])
    t = b.sim((o, h, l, c), np.ones(4), NO(4), ent, 1, lambda s: (0.5, 2.0))
    assert t[0]["reason"] == "stop" and t[0]["ret"] == pytest.approx(0.5 * (-0.10 - b.COST))   # filled at the open of the gap bar


def test_short_is_the_mirror_and_rule_exit_waits_one_bar():
    c = np.array([100.0, 100, 95, 94, 93]); o = c.copy(); h = c + 0.5; l = c - 0.5
    f = np.array([True, True, True, False, False])
    t = b.sim((o, h, l, c), np.ones(5), NO(5), np.array([True, False, False, False, False]), -1, lambda s: (1.0, 3.0), f)
    assert t[0]["reason"] == "rule_exit" and t[0]["hold"] == 2 and t[0]["ret"] == pytest.approx(0.05 - b.COST)


def test_broken_structure_needs_lower_high_and_lower_low_and_no_future_bar():
    p = [5, 8, 10, 8, 6, 7, 9, 7, 5, 4, 5, 6]
    h = np.array(p, float) + 0.5; l = np.array(p, float) - 0.5
    full = b.broken_structure(h, l, 1)
    assert full.any() and not b.broken_structure(20 - l, 20 - h, 1).any()
    assert (20 - l >= 20 - h).all() and (b.broken_structure(20 - l, 20 - h, -1) == full).all()
    for t in range(6, len(p)):
        assert b.broken_structure(h[:t + 1], l[:t + 1], 1)[t] == full[t]


def test_scale_in_parts_and_run_symbol_tags():
    rng = np.random.default_rng(3)
    c = 100 + np.cumsum(rng.normal(0, 0.6, 700)); o = c + rng.normal(0, 0.2, 700)
    df = pd.DataFrame({"Open": o, "High": np.maximum(o, c) + 0.5, "Low": np.minimum(o, c) - 0.5, "Close": c,
                       "Volume": rng.integers(1e5, 9e5, 700).astype(float)}, index=pd.date_range("2022-01-03", periods=700, freq="B"))
    for fam, need in (("exits", "bookexit__brk20_struct__short__1d__atr2__v1"), ("regime", "bookexit__dip_regime_elder__long__1d__adx25__v1"),
                      ("scalein", "bookexit__scalein_third1__long__1d__atr3_dip0d5__v1")):
        aggs = {}
        b.run_symbol(b.er.prep(df), fam, "1d", aggs)
        assert need in aggs, sorted(aggs)
    ex = [k for a in aggs.values() for k in a.get("reasons", a.get("exits", {}))]
    assert any("3parts" in k for k in ex) and any("2parts" in k for k in ex)


def test_regression_channel_matches_numpy():
    rng = np.random.default_rng(1)
    y = np.cumsum(rng.normal(0, 0.02, 400))
    got = b.beyond_channel(y, 1)
    for t in range(60, 400, 7):
        w, x = y[t - 59:t + 1], np.arange(60)
        fit = np.polyval(np.polyfit(x, w, 1), x)
        assert got[t] == (w[-1] - fit[-1] > 2 * np.sqrt(((w - fit) ** 2).sum() / 59))
    assert got.any() and not got[:59].any()
