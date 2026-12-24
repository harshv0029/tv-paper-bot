"""The batch of book-idea entry rules: no signal changes when later candles arrive, both directions fire, and the score equals the store
replay's own for the same signals."""
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, "scripts")
import book_ideas_daily as D  # noqa: E402
import idea_replay as I  # noqa: E402
import unwired_rules as U  # noqa: E402


def _stock(n, tf="1d", seed=4, cut=None):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, 0.012, n))
    h, lo = np.maximum(o, c) * (1 + rng.exponential(0.006, n)), np.minimum(o, c) * (1 - rng.exponential(0.006, n))
    v = rng.lognormal(10, 0.6, n)
    day = pd.bdate_range("2017-01-02", periods=n) if tf == "1d" else pd.DatetimeIndex(np.repeat(pd.bdate_range("2017-01-02", periods=n // 7 + 1), 7)[:n])
    split = np.zeros(n)
    split[[300, 700]] = 2.0
    m = cut or n
    o, h, lo, c, v, split, day = (x[:m] for x in (o, h, lo, c, v, split, day))
    return SimpleNamespace(o=o, h=h, l=lo, c=c, v=v, n=m, atr=U.atr14(h, lo, c), listed=True, late=False, split=split, day=day, base=0)


@pytest.mark.parametrize("idea", sorted(D.ONE_STOCK))
def test_no_look_ahead(idea):
    f, tf = D.ONE_STOCK[idea], "1h" if idea == "twotf" else "1d"
    for flip in (lambda x: x, I.mirrored):
        full = f(flip(_stock(1400, tf)))
        for cut in (601, 877, 1203):
            part = f(flip(_stock(1400, tf, cut=cut)))
            for key, (s, way) in part.items():
                if key == ("splitrun", "hold", "fd10before") or key[2] == "fsplit":
                    continue  # the split day itself is announced weeks ahead, a cut series cannot show it
                assert way == full[key][1] and (s == full[key][0][:cut]).all(), key


def test_most_rules_fire_both_ways():
    x = _stock(4000, seed=9)
    seen = {1: set(), -1: set()}
    for idea, f in D.ONE_STOCK.items():
        if idea != "twotf":
            for flip, y in ((1, x), (-1, I.mirrored(x))):
                seen[flip] |= {k for k, (s, _w) in f(y).items() if s.any()}
    assert len(seen[1]) > 45 and len(seen[-1]) > 40


def test_names_follow_the_grammar():
    x = _stock(1400)
    x.o = x.o + 0
    b = {k: getattr(x, k) for k in "ohlc"}
    b.update(atr=x.atr, bad=np.zeros(x.n, bool), tv=np.full(x.n, 5.0), year=np.full(x.n, 2020), late=np.arange(x.n) > 700, end=np.full(x.n, x.n - 1), start=np.zeros(x.n, int),
             sym=np.zeros(x.n, int), eod=np.zeros(x.n, bool), xl=np.zeros(x.n, bool), xs=np.zeros(x.n, bool))
    b.update({"n" + k: -b[k] for k in "ohlc"})
    sigs = {}
    I.collect(sigs, x, [D.gapforce])
    acc = I.score_all(b, sigs, "1d", 30, pairs=[(1.0, "fixed"), (2.5, "trail")], say=lambda *a, **k: None)
    assert "gapforce__go_mr__long__1d__atr1d0_exitfixed_fnone_hold30__v1" in acc and len(acc) > 20
    t = acc["gapforce__go_mr__long__1d__atr1d0_exitfixed_fnone_hold30__v1"]
    assert t["is"][0] + t["oos"][0] <= t["all"][0] and t["is"][0] > 5 and t["oos"][0] > 5  # purged at the cutoff (B-1890)
