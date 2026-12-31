"""B-1896 A3: books 7-12 1h / 4h LONG cells on the long swing engine's 1h leg (replay bins, next-bar entry, replay exit)."""
import importlib.util
import inspect
import pathlib

import numpy as np
import pandas as pd
import pytest

import book789
import main
import strategy_registry as sr

R = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("b789job", R / "scripts" / "book789_main_replay_job.py")
JOB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(JOB)

HOURS = ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"]


def _df1h(days=160, seed=3):
    rng = np.random.default_rng(seed)
    stamps = [f"{d.strftime('%Y-%m-%d')} {h}" for d in pd.bdate_range("2026-01-05", periods=days) for h in HOURS]
    n = len(stamps)
    r = rng.standard_t(3, n) * 0.006
    r[rng.random(n) < 0.03] *= 4
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.standard_t(3, n) * 0.002)
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.004, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.004, n)))
    v = rng.integers(1e4, 1e5, n).astype(float) * np.where(rng.random(n) < 0.05, 6.0, 1.0)
    return pd.DataFrame({"Date": stamps, "Open": o, "High": h, "Low": lo, "Close": c, "Volume": v})


def test_cells_registry_built_wired_and_mapped():
    cells = main.BOOK_BARS_CELLS
    assert len(cells) >= 100 and {c[4] for c in cells.values()} == {"1h", "4h"}
    names = {s.name: s for s in sr.REGISTRY}
    for t, c in cells.items():
        assert c[3] == "long" and names[t].source in ("book789.py", "book1012.py")
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME[t] == t
        assert main._strategy_hold_spec(t) == (c[8], c[4])
        assert "ATR14" in main._SWING_SL_RULES[t]


def test_4h_bins_match_replay_and_drop_incomplete():
    df = _df1h(days=5)
    ours = main._book_bars_frame(df, "4h")
    ref_in = df.set_index(pd.DatetimeIndex(pd.to_datetime(df["Date"])).tz_localize("Asia/Kolkata"))
    ref = JOB.to_4h(ref_in[["Open", "High", "Low", "Close", "Volume"]])
    ref.index = ref.index.tz_localize(None)
    pd.testing.assert_frame_equal(ours, ref, check_freq=False, check_names=False)
    part = main._book_bars_frame(df.iloc[:-1], "4h")  # 15:15 bar missing -> last 12:15 bin incomplete
    assert len(part) == len(ours) - 1
    part = main._book_bars_frame(df.iloc[:-5], "4h")  # day ends at 10:15 -> the 09:15 bin incomplete too
    assert len(part) == len(ours) - 2


def test_next_bar_window_and_bar_start(monkeypatch):
    monkeypatch.setattr(main, "_add_nse_trading_days", lambda d, n: "2026-12-08")
    T = pd.Timestamp
    assert main._book_bars_next_window(T("2026-12-07 10:15"), "1h") == (T("2026-12-07 11:15"), T("2026-12-07 12:15"))
    assert main._book_bars_next_window(T("2026-12-07 14:15"), "1h") == (T("2026-12-07 15:15"), T("2026-12-07 15:30"))
    assert main._book_bars_next_window(T("2026-12-07 15:15"), "1h") == (T("2026-12-08 09:15"), T("2026-12-08 10:15"))
    assert main._book_bars_next_window(T("2026-12-07 09:15"), "4h") == (T("2026-12-07 12:15"), T("2026-12-07 15:30"))
    assert main._book_bars_next_window(T("2026-12-07 12:15"), "4h") == (T("2026-12-08 09:15"), T("2026-12-08 12:15"))
    assert main._book_bars_bar_start("1h", T("2026-12-07 11:40")) == T("2026-12-07 11:15")
    assert main._book_bars_bar_start("1h", T("2026-12-07 09:20")) == T("2026-12-07 09:15")
    assert main._book_bars_bar_start("4h", T("2026-12-07 12:20")) == T("2026-12-07 12:15")
    assert main._book_bars_bar_start("4h", T("2026-12-07 09:30")) == T("2026-12-07 09:15")


def _cases():
    seen, out = set(), []
    for t, c in main.BOOK_BARS_CELLS.items():
        if c[1] in getattr(c[0], "BENCH_FAMILIES", ("ltcm_relval",)) or (c[1], c[4]) in seen:
            continue
        seen.add((c[1], c[4]))
        out.append(t)
    return out


@pytest.mark.parametrize("tag", _cases())
def test_signal_and_exit_parity_with_replay_walk(tag, monkeypatch):
    mod, fam, var, d, tf, pval, k, ex, hold = main.BOOK_BARS_CELLS[tag]
    monkeypatch.setattr(main, "_add_nse_trading_days",
                        lambda day, n: (pd.Timestamp(day) + pd.offsets.BDay(n)).strftime("%Y-%m-%d"))
    frame, i = None, None
    for seed in range(30):
        f = main._book_bars_frame(_df1h(days=160 if tf == "4h" else 60, seed=seed), tf)
        pre = mod.precompute(f, tf, fam, var, pval)
        cand = [j for j in np.flatnonzero(pre["sig"] == 1) if 170 <= j < len(f) - hold - 3]
        if cand:
            frame, i = f, int(cand[0])
            break
    if frame is None:
        pytest.skip(f"no synthetic signal for {fam} {tf}")
    main._BOOK_PRE_CACHE.clear()
    e = i + 1
    ep = float(frame["Open"].iloc[e])
    now = frame.index[e] + pd.Timedelta(minutes=5)
    sig = main.book_bars_entry_signal(frame.iloc[: i + 1], tag, live_px=ep, now=now, symbol="X")
    assert sig and sig["entry_bar"] == frame.index[e].strftime("%Y-%m-%d %H:%M")
    assert sig["stop_loss"] == pytest.approx(book789.stop_price(ep, float(pre["atr"][i]), k, "long"))
    assert main.book_bars_entry_signal(frame.iloc[: i + 1], tag, live_px=None, now=now) is None  # fail closed
    late = frame.index[e] + pd.Timedelta(hours=4 if tf == "4h" else 1)  # bar after the entry bar: too late
    assert main.book_bars_entry_signal(frame.iloc[: i + 1], tag, live_px=ep, now=late) is None
    bars = {x: frame[x].to_numpy(float) for x in ("Open", "High", "Low", "Close")}
    st = {"stop": sig["stop_loss"], "risk": ep - sig["stop_loss"], "best": ep, "k_atr": k * float(pre["atr"][i])}
    xi, res = None, None
    for j in range(e, min(len(frame), e + hold)):
        res = main.book789_exit_reason(bars, "long", e, ep, st, hold, j, pre, ex)
        if res is not None:
            xi = j
            break
    last = xi if xi is not None else min(len(frame), e + hold) - 1
    cell = main.BOOK_BARS_CELLS[tag]
    for j in range(e, last + 1):
        sub = frame.iloc[: j + 1]
        got = main._book_replay_exit(sub, cell, [x.strftime("%Y-%m-%d %H:%M") for x in sub.index], sig["entry_bar"],
                                     ep, sig["stop_loss"], None, None)  # atr_at_entry None: recovered from the stop
        if xi is None or j < xi:
            assert got is None, (j, got)
        else:
            assert got[0] == main.BOOK_EXIT_REASON[res[0]] and got[1] == pytest.approx(res[1])


def test_pass_wiring_sites():
    src = inspect.getsource(main._run_long_swing_1h_pass) + inspect.getsource(main._long_1h_exit)  # B-2288: the exit choice has its own function
    assert "BOOK_BARS_CELLS" in src and "_book_bars_exit" in src and "_book_bars_try_entry" in src
    assert "BOOK_BARS_CELLS" in inspect.getsource(main._long_1h_managed_tags)
    assert "BOOK_BARS_CELLS" in inspect.getsource(main._scan_only_1h_long_cells)
    assert "BOOK_BARS_CELLS" in inspect.getsource(main._run_swing_scan_pass)  # daily pass leaves 1h/4h rows alone


def test_try_entry_opens_paper_row_with_stop_and_mirrors(monkeypatch):
    tag = next(t for t in _cases() if main.BOOK_BARS_CELLS[t][4] == "1h")
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    calls = []
    sig = {"entry_price": 100.0, "stop_loss": 95.0, "atr_at_entry": 2.0, "risk": 5.0,
           "signal_bar": "2026-12-07 10:15", "entry_bar": "2026-12-07 11:15"}
    monkeypatch.setattr(main, "book_bars_entry_signal", lambda f, t, **kw: dict(sig) if t == tag else None)
    monkeypatch.setattr(main, "_book_bars_frames", lambda *a, **k: {"1h": None, "4h": None})
    monkeypatch.setattr(main, "_is_strategy_wired", lambda t: True)
    monkeypatch.setattr(main, "_swing_position_size", lambda *a: 3)
    monkeypatch.setattr(main, "apply_paper_trade", lambda *a: None)
    monkeypatch.setattr(main, "_maybe_place_real_swing_entry", lambda *a: calls.append(a))
    conn.execute("CREATE TABLE signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, gap_low, "
                 "qty, entry_ts, fx_to_inr, atr_at_entry, running_max_close)")
    conn.execute("CREATE TABLE trades (ts, symbol, action, qty, price, fx_to_inr, strategy, raw_payload)")
    assert main._book_bars_try_entry(conn, "X.NS", None, 1e6, 1.0) == tag
    row = conn.execute("SELECT * FROM signal_state_swing").fetchone()
    assert row["entry_day"] == "2026-12-07 11:15" and row["initial_stop_loss"] == 95.0 and row["qty"] == 3
    assert calls and calls[0][4] == 95.0 and calls[0][5] == tag  # real mirror carries the stop (gate inside it)
    assert main._book_bars_try_entry(conn, "X.NS", None, 1e6, 1.0) is None  # same signal bar never re-bought
