"""B-2133 / B-2126 / B-2141 / B-2144: the book-idea entry rules fire where the book says, and never look ahead."""
import numpy as np
import pandas as pd
import pytest

import book_ideas_rules as I
import unwired_rules as U


def _df(c, v=None, tf="1d", spread=0.01):
    c = np.asarray(c, float)
    idx = pd.bdate_range("2024-01-01", periods=len(c)) if tf == "1d" else pd.DatetimeIndex(
        [d + pd.Timedelta(hours=9 + k, minutes=15) for d in pd.bdate_range("2024-01-01", periods=len(c) // 7 + 1) for k in range(7)][:len(c)])
    return pd.DataFrame({"Open": np.r_[c[0], c[:-1]], "High": c * (1 + spread), "Low": c * (1 - spread), "Close": c,
                         "Volume": np.full(len(c), 100.0) if v is None else v}, index=idx)


def _walk(n=900, seed=1):
    rng = np.random.default_rng(seed)
    return _df(100 * np.exp(np.cumsum(rng.normal(0, .02, n))), rng.lognormal(4, .6, n))


ALL = [(fam, p, tf) for fam, (_v, ps) in I.PARAMS.items() for p in ps for tf in ("1d", "1h") if fam != "breadth_ma" and (tf != "1h" or fam == "failreset")]


@pytest.mark.parametrize("fam,p,tf", ALL)
def test_no_look_ahead_and_both_sides_fire(fam, p, tf):
    df = _walk() if tf == "1d" else _df(_walk(2800, 2).Close.to_numpy(), tf="1h")
    full = U.precompute(df, tf, fam, p)["sig"]
    assert (full == 1).any() and (full == -1).any() or p.get("hv")
    for cut in range(400, len(df), 97):
        part = U.precompute(df.iloc[:cut], tf, fam, p)["sig"]
        assert (part[:-1] == full[:cut - 1]).all()  # the newest bar of a cut series cannot know that the week ends (f = fri)
        if p.get("f") != "fri":
            assert part[-1] == full[cut - 1]


def _step(*tail):
    return np.r_[np.full(80, 100.0), tail]


def test_breakout_filters():
    def at(c, f, v=None):
        return list(np.flatnonzero(I.signal(_df(c, v, spread=.001), "1d", "murphy_brk", {"n": 20, "f": f}, np.ones(len(c))) == 1) - 80)
    c = _step(101.5, 101.6, 102.5, 104.5, 104.6)  # the old top is 100.1
    assert at(c, "none") == [0, 2] and at(c, "two") == [1, 3]
    assert at(c, "c1") == [0, 3] and at(_step(101.5, 104.1), "c3") == []
    assert at(_step(105.0), "c3") == [0]
    v = np.full(len(c), 100.0)
    v[82] = 200
    assert at(c, "vol", v) == [2]
    assert pd.bdate_range("2024-01-01", periods=85)[84].weekday() == 4  # Friday
    assert at(_step(101.5, 102.9, 104.5, 106.5, 108.8, 111.5), "fri") == [4]


def test_volume_contrast_needs_both_weeks():
    def sig(heavy, quiet):
        c = 100 + np.tile([0, .1, 0, -.1, 0], 26)
        v = np.full(130, 100.0)
        c[100:105] += .2   # an up week inside the base
        v[100:105] *= heavy
        v[110:115] *= quiet
        c[126] = 106
        return list(np.flatnonzero(I.signal(_df(c, v, spread=.001), "1d", "volcontrast", {"hv": 2.0, "qv": 0.5}, np.ones(130)) == 1))
    assert sig(2.5, 0.4) == [126]
    assert sig(1.5, 0.4) == [] and sig(2.5, 0.8) == []


def test_failure_reset():
    def tries(tail, kind):
        c = _step(*tail)
        return list(np.flatnonzero(I.signal(_df(c, spread=.001), "1d", "failreset", {"kind": kind, "n": 20, "sk": 1.0}, np.full(len(c), 3.0)) == 1) - 80)
    assert tries([102, 102, 95, 96, 102.5, 103, 103], "first") == [0, 4]
    assert tries([102, 102, 95, 96, 102.5, 103, 103], "pivot") == [4]              # stopped on bar 2, back above 100.1 on bar 4
    assert tries([102, 102, 95] + [96] * 20 + [102.5, 103], "pivot") == []            # too late
    assert tries([102, 102, 95] + [96] * 20 + [102.5, 103], "base") == [23]
    assert tries([102, 102, 95] + [96] * 10 + [102.5, 102.5], "base") == []           # under 3 weeks is no new base
    assert tries([102, 102, 95, 102, 102, 95, 102, 102, 95, 102, 102], "pivot") == [3, 6]  # two retries at most


def test_breadth_cross():
    day = pd.bdate_range("2024-01-01", periods=300)
    up = np.r_[np.full(100, 100.0), np.linspace(100, 60, 60), np.linspace(60, 140, 140)]
    t = I.breadth_table(pd.DataFrame({f"S{i}": up * (1 + i / 1000) for i in range(60)}, index=day))
    s = I.signal(_df(np.full(300, 5.0)), "1d", "breadth_ma", {"ma": 50, "lo": 30}, None, t)
    assert (s == 1).sum() == 1 and t[50].iloc[np.flatnonzero(s == 1)[0]] >= 30
    assert not I.signal(_df(np.full(300, 5.0)), "1d", "breadth_ma", {"ma": 50, "lo": 30}, None, None).any()
    assert I.breadth_table(pd.DataFrame({"A": up}, index=day))[50].isna().all()  # too few stocks: no value, not a guess


def test_research_only():
    for f in ("main.py", "zigzag_vix_paper.py"):
        assert "book_ideas_rules" not in open(f).read()


def test_round_number_targets_and_fills():
    import importlib.util
    sp = importlib.util.spec_from_file_location("rn", "docs/research/round_number_exit_b2126_20261223.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    ep, atr = np.array([340.0, 1480.0]), np.array([5.0, 30.0])
    assert m.target(ep, atr, 1, "before_round") == pytest.approx([350 * .999, 1600 * .999])
    assert m.target(ep, atr, 1, "past_half") == pytest.approx([375 * 1.005, 1550 * 1.005])
    assert m.target(ep, atr, -1, "before_round") == pytest.approx([300 * 1.001, 1400 * 1.001])
    n = 40
    o = np.full(n, 340.0)
    h, lo, c = o + 1, o - 1, o.copy()
    h[5] = 360
    a, i = np.full(n, 5.0), np.array([1])
    x, px, e = m.walk(o, h, lo, c, i, a, 1, 1.0, "before_round")
    assert (x[0], px[0], e[0]) == (3, pytest.approx(349.65), 340)
    lo[5] = 300  # stop and target on one day: the stop counts
    assert m.walk(o, h, lo, c, i, a, 1, 1.0, "before_round")[1][0] == 335
    assert m.walk(o, h, lo, c, i, a, 1, 10.0, "none")[0][0] == 29
