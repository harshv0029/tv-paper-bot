"""B-1896 A1: books 7-12 1d LONG cells wired into the swing engine (registry-built, PFnet > 1, replay parity)."""
import numpy as np
import pandas as pd
import pytest

import book789
import main
import strategy_registry as sr


def _frame(n=700, seed=7):
    rng = np.random.default_rng(seed)
    r = rng.standard_t(3, n) * 0.015
    r[rng.random(n) < 0.03] *= 4  # shocks: capitulation / flash / gap families need tails
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.standard_t(3, n) * 0.006)
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
    v = rng.integers(1e5, 1e6, n).astype(float) * np.where(rng.random(n) < 0.05, 6.0, 1.0)
    idx = pd.bdate_range("2022-01-03", periods=n)
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": v}, index=idx)


def test_cells_built_from_registry_wired_and_mapped():
    cells = main.BOOK_DAILY_CELLS
    assert len(cells) >= 100
    names = {s.name: s for s in sr.REGISTRY}
    for t, c in cells.items():
        assert c[3] == "long" and c[4] == "1d"
        assert names[t].source in ("book789.py", "book1012.py") and names[t].metrics is not None
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t
        mod, fam, var, d, tf, pval, k, ex, hold = c
        assert mod.tag(fam, var, d, tf, mod.FAMILIES[fam][1], pval, k, ex) == t  # parse round-trips
        assert main._strategy_hold_spec(t)[0] == hold


def test_one_category_label_per_tf():
    s = {x.name: x for x in sr.REGISTRY}
    one_h = [x for x in s.values() if getattr(x, "source", "") in ("book789.py", "book1012.py") and x.timeframe == "1h"
             and "__long__" in x.name]
    assert one_h and all(x.categories == (sr.TradeCategory.SWING,) for x in one_h)  # 1h holds overnight: swing


def _cases(limit_per_family=1):
    seen, out = {}, []
    for t, c in main.BOOK_DAILY_CELLS.items():
        if c[1] in getattr(c[0], "BENCH_FAMILIES", ("ltcm_relval",)) or seen.get(c[1], 0) >= limit_per_family:
            continue
        seen[c[1]] = seen.get(c[1], 0) + 1
        out.append(t)
    return out


@pytest.mark.parametrize("tag", _cases())
def test_signal_and_exit_parity_with_replay_walk(tag, monkeypatch):
    cell = main.BOOK_DAILY_CELLS[tag]
    mod, fam, var, d, tf, pval, k, ex, hold = cell
    df = None
    for seed in range(40):
        f = _frame(seed=seed)
        pre = mod.precompute(f, "1d", fam, var, pval)
        cand = [i for i in np.flatnonzero(pre["sig"] == 1) if 200 <= i < len(f) - hold - 3]
        if cand:
            df, i = f, int(cand[0])
            break
    if df is None:
        pytest.skip(f"no synthetic signal for {fam}")
    monkeypatch.setattr(main, "_add_nse_trading_days", lambda day, n: "T")
    main._BOOK_PRE_CACHE.clear()
    e = i + 1
    ep = float(df["Open"].iloc[e])
    sig = main.book_daily_entry_signal(df.iloc[: i + 1], tag, live_px=ep, today="T", symbol="X")
    assert sig and sig["direction"] == "long" and 0 < sig["stop_loss"] < ep
    assert sig["stop_loss"] == pytest.approx(book789.stop_price(ep, float(pre["atr"][i]), k, "long"))
    assert main.book_daily_entry_signal(df.iloc[: i + 1], tag, live_px=None, today="T") is None  # fail closed
    # replay walk (scripts/book789_main_replay_job.py) on the full frame
    bars = {x: df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close")}
    st = {"stop": sig["stop_loss"], "risk": ep - sig["stop_loss"], "best": ep, "k_atr": k * float(pre["atr"][i])}
    xi, res = None, None
    for j in range(e, min(len(df), e + hold)):
        res = main.book789_exit_reason(bars, "long", e, ep, st, hold, j, pre, ex)
        if res is not None:
            xi = j
            break
    last = xi if xi is not None else min(len(df), e + hold) - 1
    for j in range(e, last + 1):
        r, _m = main.book_daily_exit_reason(df.iloc[: j + 1], tag, str(df.index[e])[:10], ep, sig["stop_loss"],
                                            float(pre["atr"][i]), ep)
        if xi is None or j < xi:
            assert r is None, (j, r)
        else:
            assert r == main.BOOK_EXIT_REASON[res[0]]


def test_live_price_stop_and_no_signal_on_wrong_day(monkeypatch):
    tag = next(iter(main.BOOK_DAILY_CELLS))
    df = _frame()
    r, _ = main.book_daily_exit_reason(df.iloc[:300], tag, "2099-01-01", 100.0, 90.0, 2.0, 100.0, live_px=89.0)
    assert r == "book_stop_hit"
    r, _ = main.book_daily_exit_reason(df.iloc[:300], tag, "2099-01-01", 100.0, 90.0, 2.0, 100.0, live_px=95.0)
    assert r is None
    monkeypatch.setattr(main, "_add_nse_trading_days", lambda day, n: "other")
    assert main.book_daily_entry_signal(df, tag, live_px=100.0, today="T") is None


def test_stop_description_and_hold():
    for t, c in main.BOOK_DAILY_CELLS.items():
        assert "ATR14" in main._SWING_SL_RULES[t]
