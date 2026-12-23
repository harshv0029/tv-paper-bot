"""B-2168: the zigzag rule (10% off the low while India VIX is 20+) trades on paper only and can never place a real order."""
import ast
import inspect

import numpy as np
import pandas as pd
import pytest

import main
import strategy_registry as sr
import zigzag_vix_paper as Z

SIG = "2026-12-21"   # Monday; the next session is Tuesday 22-Dec
TODAY = "2026-12-22"


def _candles(last=SIG, tail=(90.0, 89.0, 99.0)):
    """A fall of more than 10%, then a close 10% above the low on the last candle."""
    c = np.r_[np.full(200 - len(tail), 100.0), tail]
    d = pd.bdate_range(end=last, periods=len(c))
    return pd.DataFrame({"Date": d, "Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": 1e6})


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "z.db"))
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "_SWING_LIVE_PX", {"A.NS": 100.0})
    monkeypatch.setattr(Z, "_VIX", {SIG: 21.0})
    monkeypatch.setattr(Z, "_SAID", set())
    with main.closing(main.get_db()) as c:
        yield c


def _rows(c):
    return [dict(r) for r in c.execute(f"SELECT * FROM {Z.TABLE} ORDER BY id")]


def test_no_real_order_even_with_every_real_switch_on(db, monkeypatch):
    """Every main function that can touch a real order raises; the paper trade still opens and closes."""
    def boom(*a, **k):
        raise AssertionError("a real-order function was reached")
    names = [n for n, f in vars(main).items() if inspect.isfunction(f) and ("place" in n or "_real_" in n or "kotak" in n.lower())]
    assert {"_maybe_place_real_swing_entry", "_maybe_place_real_entry"} <= set(names)
    for n in names:
        monkeypatch.setattr(main, n, boom)
    before = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("trades", "signal_state_swing", "real_positions_swing", "real_trades", "positions")}
    assert Z.step(main, db, {"A.NS": _candles()}, TODAY) == {"closed": 0, "opened": 1}
    main._SWING_LIVE_PX["A.NS"] = 90.0  # under the stop
    assert Z.step(main, db, {"A.NS": _candles()}, TODAY) == {"closed": 1, "opened": 0}
    assert before == {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before}


def test_every_real_gate_refuses_the_tag(monkeypatch):
    monkeypatch.setattr(sr, "VIABLE_OVERRIDES", {Z.TAG})
    monkeypatch.setattr(main, "_load_viable_overrides", lambda *a, **k: None)
    assert main._viability_verdict(Z.TAG, check_switch=False) == (False, "unmapped_tag")
    assert Z.TAG not in main._STRATEGY_TAG_TO_REGISTRY_NAME and Z.TAG not in main._STRATEGY_TAG_TO_REGISTRY_NAME.values()
    assert Z.TAG not in main.BOOK_DAILY_CELLS and Z.TAG not in main.BOOK_BARS_CELLS


def test_the_module_names_no_order_function():
    src = open(Z.__file__).read()
    used = {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "m"}
    assert used == {"fetch_ohlc", "_oneil_daily_dates", "_book_daily_frame", "_book_replay_exit", "_SWING_LIVE_PX", "_add_nse_trading_days",
                    "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "_generic_mirror_hydrated", "_git_tier_hydrated"}
    others = [f for f in ("main.py", "telegram_notify.py", "fno_futhedge.py") if Z.TABLE in open(f).read() and f != "main.py"]
    assert not others


def test_entry_numbers_and_once_per_signal(db):
    df = _candles()
    Z.step(main, db, {"A.NS": df}, TODAY)
    r = _rows(db)[0]
    atr = main.oneil_atr14(*(df[x].to_numpy(float) for x in ("High", "Low", "Close")))[-1]
    assert (r["entry_px"], r["qty"], r["entry_day"], r["signal_day"], r["vix"]) == (100.0, 100, TODAY, SIG, 21.0)
    assert r["stop_px"] == pytest.approx(100.0 - atr) and r["sizable"] == int(atr <= 4.6)
    main._SWING_LIVE_PX["A.NS"] = 1.0
    Z.step(main, db, {"A.NS": df}, TODAY)
    main._SWING_LIVE_PX["A.NS"] = 100.0
    Z.step(main, db, {"A.NS": df}, TODAY)  # stopped out, same signal: not bought again
    assert [x["close_reason"] for x in _rows(db)] == ["zigzag_stop_hit"]


@pytest.mark.parametrize("vix,why", [(19.9, "vix_below_20"), (None, "no_vix_close")])
def test_no_entry_without_a_vix_of_20(db, monkeypatch, capsys, vix, why):
    monkeypatch.setattr(Z, "_VIX", {} if vix is None else {SIG: vix})
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a, **k: pd.DataFrame({"Date": ["2026-12-18"], "Close": [25.0]}))
    Z.step(main, db, {"A.NS": _candles()}, TODAY)
    assert not _rows(db) and why in capsys.readouterr().out


def test_no_entry_late_or_before_the_open(db):
    Z.step(main, db, {"A.NS": _candles()}, "2026-12-23")
    main._SWING_LIVE_PX.clear()
    Z.step(main, db, {"A.NS": _candles()}, TODAY)
    assert not _rows(db)


def _later(n, px=99.0):
    df = _candles()
    d = pd.bdate_range(start=TODAY, periods=n)
    return pd.concat([df, pd.DataFrame({"Date": d, "Open": px, "High": px + 1, "Low": px - 1, "Close": px, "Volume": 1e6})], ignore_index=True)


def test_out_at_the_close_of_day_30(db):
    Z.step(main, db, {"A.NS": _candles()}, TODAY)
    main._SWING_LIVE_PX.clear()
    db.execute(f"UPDATE {Z.TABLE} SET stop_px = 90, atr = 10")
    Z.step(main, db, {"A.NS": _later(29)}, "x")
    assert _rows(db)[0]["status"] == "open"
    Z.step(main, db, {"A.NS": _later(30)}, "x")
    r = _rows(db)[0]
    assert r["close_reason"] == "zigzag_max_hold_timeout" and r["net_pct"] == pytest.approx(-1 - 0.8)


def test_a_split_after_the_entry_changes_nothing(db):
    Z.step(main, db, {"A.NS": _candles()}, TODAY)
    main._SWING_LIVE_PX.clear()
    db.execute(f"UPDATE {Z.TABLE} SET stop_px = 90, atr = 10")
    half = _later(30)
    half[["Open", "High", "Low", "Close"]] /= 2
    Z.step(main, db, {"A.NS": half}, "x")
    r = _rows(db)[0]
    assert r["close_reason"] == "zigzag_max_hold_timeout" and r["net_pct"] == pytest.approx(-1.8) and r["exit_px"] == pytest.approx(99.0)


def test_the_table_survives_a_wipe_and_the_page_reads_it(db):
    assert Z.TABLE in main._GENERIC_MIRROR_TABLES and Z.TABLE in main._PAPER_ARCHIVE_KEYS
    Z.step(main, db, {"A.NS": _candles()}, TODAY)
    saved = _rows(db)
    db.execute(f"DELETE FROM {Z.TABLE}")
    assert main._paper_archive_merge(db, Z.TABLE, saved) == 1 and _rows(db)[0]["entry_px"] == 100.0
    out = main.zigzag_paper()
    assert out["paper_only"] and len(out["open"]) == 1 and out["all"]["closed"] == 0


def test_a_pass_waits_for_the_restore(db, monkeypatch):
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "u")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "k")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    assert "skip" in Z.step(main, db, {"A.NS": _candles()}, TODAY)


def test_same_signals_and_exits_as_the_replay():
    """The rule read here one day at a time equals the replay's own signal column."""
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0, .02, 400)))
    df = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * .99, "Close": c, "Volume": 1e6}, index=pd.bdate_range("2025-01-01", periods=400))
    pre = Z.U.precompute(df, "1d", "chan_alexander", Z.PARAMS, vix=np.full(400, 25.0))
    day_by_day = [i for i in range(100, 400) if Z.U.zigzag(c[:i + 1], .1)[-1] == 1]
    assert day_by_day == [i for i in np.flatnonzero(pre["sig"] == 1) if i >= 100] and day_by_day


def test_the_tag_matches_the_rule():
    assert main._viability_verdict(Z.TAG, check_switch=False)[0] is False
    fam, var, side, tf, params, v = Z.TAG.split("__")
    assert (fam, var, side, tf, v) == ("chan_alexander", "zigzag_mr", "long", "1d", "v1")
    assert params == "atr1d0_exitfixed_hold30_vix20_x0d1" and Z.CELL[6:] == (1.0, "fixed", 30) and Z.PARAMS == {"x": .1, "vix": 20}
