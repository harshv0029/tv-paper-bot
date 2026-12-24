"""B-1896 A2: the matrix version of the books 7-12 signals equals book789 / book1012 precompute, stock by stock."""
import numpy as np
import pandas as pd
import pytest

import book1012
import book789
import book_panel as BP

KEYS = [(m, f, v, p) for m in (book789, book1012) for f, (vs, _n, ps) in m.FAMILIES.items() for v in vs for p in ps]


def _frames(tf, n=700, S=5):
    if tf == "1d":
        idx = pd.bdate_range("2023-01-02", periods=n)
    else:
        step, per = {"15m": (15, 25), "5m": (5, 75)}[tf]
        days = pd.bdate_range("2026-01-01", periods=n // per + 1)
        idx = pd.DatetimeIndex([d + pd.Timedelta(minutes=555 + step * k) for d in days for k in range(per)][:n])
    out, rng = {}, np.random.default_rng(3)
    mkt = rng.normal(0, 0.006, n)
    for j in range(S):
        r = mkt * (0.5 + 0.3 * j) + rng.normal(0, 0.004 + 0.004 * j, n) + rng.standard_t(2, n) * 0.002
        if j == 3:
            r[200:260] -= 0.02
            r[300:340] += 0.04
        c = 100 * np.exp(np.cumsum(r))
        o = np.r_[100, c[:-1]] * (1 + rng.normal(0, 0.004, n))
        v = rng.lognormal(10, 0.9, n)
        f = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * (1 + abs(rng.normal(0, 0.003, n))),
                          "Low": np.minimum(o, c) * (1 - abs(rng.normal(0, 0.003, n))), "Close": c, "Volume": v}, index=idx)
        out[f"S{j}"] = f if j != 1 else f.drop(f.index[[5, 80, 81, 400]]).iloc[250:]      # shorter history, missing bars
    bench = pd.Series(20000 * np.exp(np.cumsum(mkt)), index=idx).drop(idx[[90, 500]])
    return out, bench


@pytest.mark.parametrize("tf", ["1d", "15m"])
def test_every_key_equals_the_original(tf):
    frames, bench = _frames(tf)
    p = BP.Panel(frames, tf, 10 ** 6, bench)
    fired = 0
    for mod, fam, var, pv in KEYS:
        got = BP.signals(p, fam, var, pv)
        for j, s in enumerate(p.syms):
            pre = mod.precompute(frames[s], tf, fam, var, pv, bench=bench if fam in BP.BENCH else None)
            a = p.T - p.n[j]
            np.testing.assert_array_equal(got["sig"][a:, j], pre["sig"], err_msg=f"{fam} {var} {pv} {s}")
            np.testing.assert_allclose(BP.atr14(p)[a:, j], pre["atr"], rtol=1e-9)
            hit = pre["sig"] != 0
            live = np.maximum.accumulate(hit)                 # state exits matter only once a signal has fired
            for k in ("xl", "xs"):
                np.testing.assert_array_equal(got[k][a:, j][live], pre[k][live], err_msg=f"{fam} {k}")
            fired += int(hit.sum())
    assert fired > 2000
