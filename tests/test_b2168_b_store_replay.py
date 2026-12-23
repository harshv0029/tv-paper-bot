"""B-2168 / B-2107: the replay on stored data. The rules must equal the research code bar for bar and never look ahead."""
import json
import os
import sys
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import chan_research  # noqa: E402
import oneil_ext_research as orx2  # noqa: E402
import oneil_research as orx  # noqa: E402
import store_replay as S  # noqa: E402
import unwired_rules as U  # noqa: E402

import main  # noqa: E402


def bars(n=600, seed=1, freq="W-FRI", vol=0.05):
    r = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(r.normal(0.002, vol, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * (1 + r.uniform(0, .02, n)), "Low": np.minimum(o, c) * (1 - r.uniform(0, .02, n)),
                         "Close": c, "Volume": r.integers(1e4, 1e6, n).astype(float)}, index=pd.date_range("2012-01-06", periods=n, freq=freq))


def test_zigzag_equals_the_research_rule():
    c = bars(1500, 3)["Close"].to_numpy()
    for x in (0.1, 0.2):
        assert (U.zigzag(c, x) == chan_research.sig_alexander(c, x)).all() and (U.zigzag(c, x) != 0).sum() > 10


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_oneil_rules_equal_the_research_on_both_sides(seed):
    df = bars(900, seed)
    o, h, l, c, v = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close", "Volume"))
    idx, rs = bars(900, seed + 50, vol=0.02)["Close"].to_numpy(), np.full(900, 90.0)
    sides = [orx2.bull_signals(o, h, l, c, v, idx, rs, orx.CFG["1w"], orx2.EX["1w"])[0]]
    mo, mh_, ml, mc, mi, mr = orx2.mirror(o, h, l, c, idx, rs)
    sides.append(orx2.bull_signals(mo, mh_, ml, mc, v, mi, mr, orx.CFG["1w"], orx2.EX["1w"])[0])
    hits = 0
    for want, side in zip(sides, (1, -1)):
        for px in (2, 3, 5):
            got = U.precompute(df, "1w", "oneil_abnormal", {"px": px}, bench=idx)["sig"] == side
            assert (got == want[("oneil_abnormal", "strength", f"x{px}")]).all()
        got = U.precompute(df, "1w", "oneil_baseonbase", {})["sig"] == side
        assert (got == want[("oneil_baseonbase", "breakout", "na")]).all()
        hits += got.sum()
    assert hits


def test_atr_equals_main_and_no_rule_looks_ahead():
    df = bars(400, 5, "B", 0.02)
    a, b = U.atr14(*(df[k].to_numpy() for k in ("High", "Low", "Close"))), main.oneil_atr14(*(df[k].to_numpy() for k in ("High", "Low", "Close")))
    assert np.allclose(a[14:], b[14:])
    ref = bars(400, 6, "B", 0.01)["Close"].to_numpy()
    for fam, _var, p, _h in U.cells("1d"):
        k_ = dict(tri_desc=main.tri_desc_signal_on_last_bar)
        full = U.precompute(df, "1d", fam, p, bench=ref, vix=np.full(400, 25.0), **k_)
        cut = U.precompute(df.iloc[:300], "1d", fam, p, bench=ref[:300], vix=np.full(300, 25.0), **k_)
        assert all((full[k][:300] == cut[k]).all() for k in ("sig", "xl", "xs")), fam


def test_tri_desc_is_the_bots_own_signal_on_every_bar():
    hi, close = np.r_[np.linspace(110, 102, 24), 112], np.r_[np.full(24, 101.0), 111.5]  # flat lows, falling highs, then a break
    n = 200
    df = pd.DataFrame({"Open": 101.0, "High": np.tile(hi, 8), "Low": 100.0, "Close": np.tile(close, 8), "Volume": 1e5},
                      index=pd.date_range("2020-01-01", periods=n))
    want = [int(main.tri_desc_signal_on_last_bar(df.iloc[:i + 1], "long")) - int(main.tri_desc_signal_on_last_bar(df.iloc[:i + 1], "short")) for i in range(n)]
    got = U.precompute(df, "1d", "consol", {"ema": 1}, tri_desc=main.tri_desc_signal_on_last_bar)
    assert list(got["sig"]) == want and any(want)


def test_missing_index_or_vix_gives_no_trades():
    df = bars(400, 5, "B", 0.03)
    assert not U.precompute(df, "1d", "oneil_abnormal", {"px": 2})["sig"].any()
    assert not U.precompute(df, "1d", "chan_alexander", {"x": 0.1, "vix": 20})["sig"].any()
    assert U.precompute(df, "1d", "chan_alexander", {"x": 0.1})["sig"].any()


def _run(monkeypatch, frames, **k):
    def load(ds, syms=None, start=None, end=None):
        got = {s: f for s, f in frames.items() if s in (syms or frames)}
        out = [f.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c", "Volume": "v"}).assign(sym=s, ts=f.index) for s, f in got.items()]
        return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["sym", "ts", "c"])
    monkeypatch.setattr(S.mh, "load", load)
    fake = NS(_load_nse_universe_from_file=lambda: ["A.NS", "B.NS"], NSE_FULL_UNIVERSE=["B.NS"], book789_stop=main.book789_stop,
              book789_exit_reason=main.book789_exit_reason, oneil_weekly_from_daily=main.oneil_weekly_from_daily,
              tri_desc_signal_on_last_bar=main.tri_desc_signal_on_last_bar)
    a = dict(set="unwired", tf="1d", universe="full", families="chan_alexander", dirs="long,short", grid="base", tags="", cost=0.8,
             start="2012-01-01", end="2015-12-31", oos_from="2014-01-01", max_stop_pct=4.6, min_turnover_cr=0.0, shard="0/1", limit=0)
    return S.run(fake, NS(**{**a, **k}))


def test_shards_add_up_and_cost_and_universe_work(monkeypatch):
    fr = {"A.NS": bars(500, 7, "B", .02), "B.NS": bars(500, 8, "B", .02), "^INDIAVIX": bars(500, 9, "B", .02)}
    whole = _run(monkeypatch, fr)
    parts = json.loads(json.dumps([_run(monkeypatch, fr, shard=f"{i}/2") for i in (0, 1)]))
    x, y = ({r["tag"]: r["metrics"] for r in S.summary(z["acc"], "1d")} for z in (whole, S.merge(parts)))
    assert x == y and max(m["n"] for m in x.values()) > 5
    m = next(iter(x.values()))
    assert m["is"]["n"] + m["oos"]["n"] == m["n"] == sum(v[0] for v in m["by_year"].values())
    cheap = {r["tag"]: r["metrics"] for r in S.summary(_run(monkeypatch, fr, cost=0.1)["acc"], "1d")}
    assert all(cheap[t]["avg_net_pct"] == pytest.approx(x[t]["avg_net_pct"] + 0.7, abs=2e-4) for t in x)
    assert _run(monkeypatch, fr, universe="live")["meta"]["stocks_with_data"] == 1
    one = sorted(x)[0]
    (p := os.path.join(os.environ.get("TMPDIR", "/tmp"), f"tags_{os.getpid()}.txt")) and open(p, "w").write(one)
    try:
        assert set(_run(monkeypatch, fr, tags=p)["acc"]) == {one}
    finally:
        os.remove(p)


def test_trade_over_a_bad_print_is_dropped(monkeypatch):
    f = bars(500, 7, "B", .02)
    good = _run(monkeypatch, {"A.NS": f})
    g = f.copy()
    g.iloc[250:, :4] *= 3.0  # an unadjusted 1:3 change: not a profit
    bad = _run(monkeypatch, {"A.NS": g})
    assert bad["meta"]["bad_print_trades_dropped"] > 0 == good["meta"]["bad_print_trades_dropped"]
    assert max(v["all"][8] for v in bad["acc"].values()) < 1.0


def test_unfinished_week_is_not_used():
    d = bars(20, 1, "B")
    d = d[d.index <= pd.Timestamp("2012-01-25")]  # a Wednesday
    w, _ = S.weekly(main, d)
    assert w.index[-1] == pd.Timestamp("2012-01-27") and (w.index <= pd.Timestamp("2012-01-25")).sum() == len(w) - 1
