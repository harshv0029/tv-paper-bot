"""B-2023: MCX intraday / swing PAPER engine (mcx_intraday.py + main._mcx_ip_*)."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

import main
import mcx_intraday as mi

_REAL_EXIT_TODAY = main._single_leg_must_exit_today  # conftest turns the same-day exit off for other tests
_REAL_POOL = main._option_pool_allows  # captured before conftest opens the pool gate for option-mechanics tests


def _ohlc(n, start, freq_min, seed=1):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.004, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.001, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.003, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.003, n)))
    idx = pd.date_range(start, periods=n, freq=f"{freq_min}min")
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": 1000.0}, index=idx)


@pytest.mark.parametrize("mode", list(mi.sweep().MODES))
@pytest.mark.parametrize("k", [0.5, 1.5, 4.0])
def test_live_steps_match_sweep_simulate_multiday(mode, k):
    sw = mi.sweep()
    df = _ohlc(400, "2026-01-01 09:00", 60, seed=int(k * 10) + len(mode))
    o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    a = sw.atr14(df)
    s = 250
    want = sw.simulate(o, h, l, c, a, np.array([s]), k, mode, max_hold=sw.MAX_HOLD["1h"], cost=0.008)
    cell = {"tf": "1h", "category": "swing", "atr_k": k, "exit": mode}
    st = mi.new_state(cell, o[s + 1], a[s])
    got = None
    for j in range(s + 1, len(df)):
        x, _ = mi.step_bar(cell, st, o[j], h[j], l[j], c[j], df.index[j])
        if x is not None:
            got = (mi.net_ret(o[s + 1], x, 0.008), j)
            break
    assert want and got is not None
    assert got[0] == pytest.approx(want[0][0], abs=1e-12)
    assert got[1] == want[0][2]


def test_live_steps_match_sweep_intraday_flat():
    sw = mi.sweep()
    df = _ohlc(14 * 12 * 3, "2026-01-05 09:00", 5, seed=7)
    df = df[(df.index.hour * 60 + df.index.minute) < 23 * 60 + 30]
    o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
    a = sw.atr14(df)
    flat_i, entry_ok = sw.intraday_bounds(df.index, "5m")
    day = pd.DatetimeIndex(df.index).normalize().asi8
    s = 150
    want = sw.simulate(o, h, l, c, a, np.array([s]), 4.0, "base", flat_i=flat_i, entry_ok=entry_ok, day=day, cost=0.008)
    cell = {"tf": "5m", "category": "buy", "atr_k": 4.0, "exit": "base"}
    st = mi.new_state(cell, o[s + 1], a[s])
    for j in range(s + 1, len(df)):
        x, why = mi.step_bar(cell, st, o[j], h[j], l[j], c[j], df.index[j])
        if x is not None:
            break
    assert j == want[0][2]
    assert mi.net_ret(o[s + 1], x, 0.008) == pytest.approx(want[0][0], abs=1e-12)


def test_rule_exit_next_open_and_short_mirror():
    cell = {"tf": "1h", "category": "swing", "atr_k": 1.0, "exit": "base"}
    st = mi.new_state(cell, 100.0, 2.0)
    ts = pd.Timestamp("2026-01-05 10:00")
    assert mi.step_bar(cell, st, 100, 101, 99.5, 100.5, ts, rule_on=False) == (None, None)
    assert mi.step_bar(cell, st, 100.7, 102, 99, 101, ts) == (100.7, "rule_exit")
    assert mi.to_real(1 / 50.0, "short") == pytest.approx(50.0)
    assert mi.is_flat_bar(pd.Timestamp("2026-01-05 22:55"), "5m") and not mi.is_flat_bar(pd.Timestamp("2026-01-05 22:50"), "5m")
    assert mi.entry_bar_ok(pd.Timestamp("2026-01-05 22:25"), "5m") and not mi.entry_bar_ok(pd.Timestamp("2026-01-05 22:30"), "5m")


def test_load_cells_strict_floor(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"cells": [{"dir": "long", "tf": "1h", "pooled_pfnet": 1.0},
                                       {"dir": "long", "tf": "1h", "pooled_pfnet": 1.01, "tag": "x"}]}))
    assert [c["tag"] for c in mi.load_cells(str(p))] == ["x"]
    assert mi.load_cells(str(tmp_path / "missing.json")) == []


def test_generator_picks_best_ret_per_day_per_signal(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("gen", "scripts/gen_mcx_intraday_cells.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    base = {"family": "f", "variant": "v", "sym": "gc", "symbol": "GC=F", "dir": "long", "tf": "1h"}
    cells = {"a": dict(base, pooled_gt1=True, pooled_pfnet=1.2, ret_per_day_pct=0.1),
             "b": dict(base, pooled_gt1=True, pooled_pfnet=1.1, ret_per_day_pct=0.3),
             "c": dict(base, pooled_gt1=False, pooled_pfnet=0.9, ret_per_day_pct=0.9),
             "d": dict(base, sym="si", pooled_gt1=True, pooled_pfnet=1.0, ret_per_day_pct=0.9)}
    assert [r["tag"] for r in gen.pick(cells)] == ["b"]


def test_cells_file_valid_and_table_mirrored():
    with open("docs/mcx_intraday_cells.json") as f:
        assert isinstance(json.load(f)["cells"], list)
    assert "mcx_intraday_paper_trades" in main._GENERIC_MIRROR_TABLES
    assert "_mcx_ip_tick" in main._mcx_ip_loop.__code__.co_names  # B-2038: own thread
    assert "_mcx_ip_tick" not in main._fo_tick_steps.__code__.co_names


def _engine(tmp_path, monkeypatch, cell, df, fire_at):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "mcx.db"))
    main.init_db()
    main._MCX_IP_DECIDED.clear()
    main._MCX_IP_SKIPS.clear()
    main._MCX_IP_FRAME_CACHE.clear()
    main._MCX_IP_SEEN.clear()
    real = {"open": [], "close": []}
    monkeypatch.setattr(main, "_mcx_ip_real_open", lambda conn, c, ebar, now: real["open"].append((c["tag"], str(ebar))))
    monkeypatch.setattr(main, "_mcx_ip_real_close", lambda conn, c, why: real["close"].append((c["tag"], why)))
    monkeypatch.setattr(mi, "load_cells", lambda path=None: [cell])
    monkeypatch.setattr(main, "_MCX_IP_SPECS", {})
    monkeypatch.setattr(main, "_mcx_ip_frame", lambda sym, tf: df)
    mi_sw = mi.sweep()
    monkeypatch.setattr(mi_sw, "MIN_BARS", 50)

    def fake_eval(specs, c, comp):
        src = mi_sw.mirror(comp) if c["dir"] == "short" else comp
        real.setdefault("evals", []).append(str(comp.index[-1]))
        return str(comp.index[-1]) in fire_at, src, None
    monkeypatch.setattr(mi, "evaluate", fake_eval)
    return real


@pytest.mark.parametrize("direction", ["long", "short"])
def test_engine_opens_on_signal_and_closes_at_2300(tmp_path, monkeypatch, direction):
    df = _ohlc(12 * 14, "2026-12-16 09:00", 5, seed=3)
    cell = {"tag": f"t__x_gc__{direction}__5m__atr4d0_base__v1", "family": "f", "variant": "v", "sym": "gc",
            "symbol": "GC=F", "dir": direction, "tf": "5m", "category": "buy" if direction == "long" else "short",
            "atr_k": 4.0, "exit": "base", "pooled_pfnet": 1.3}
    sig = str(df.index[100])
    real = _engine(tmp_path, monkeypatch, cell, df, {sig})
    now = dt.datetime(2026, 12, 16, 9, 0) + dt.timedelta(minutes=5 * 101 + 2)  # bar 100 completed, bar 101 forming
    out = main._mcx_ip_step(main.get_db(), now=now, now_ts=1.0)
    assert out["opened"] == 1
    assert real["open"] == [(cell["tag"], str(df.index[101]))]  # B-2023 real twin opened with the paper trade
    with main.get_db() as c:
        r = dict(c.execute("SELECT * FROM mcx_intraday_paper_trades").fetchone())
    assert r["status"] == "open" and r["entry_px"] == pytest.approx(float(df["Open"].iloc[101]))
    assert (r["stop_px"] < r["entry_px"]) if direction == "long" else (r["stop_px"] > r["entry_px"])
    # same signal never re-opens
    assert main._mcx_ip_step(main.get_db(), now=now, now_ts=2.0)["opened"] == 0
    end = dt.datetime(2026, 12, 16, 23, 10)
    main._mcx_ip_step(main.get_db(), now=end, now_ts=3.0)
    with main.get_db() as c:
        r = dict(c.execute("SELECT * FROM mcx_intraday_paper_trades").fetchone())
    assert r["status"] == "closed" and r["close_reason"] in ("stop", "intraday_flat_2300")
    assert real["close"] == [(cell["tag"], r["close_reason"])]  # real leg sold when the paper twin closes
    if r["close_reason"] == "intraday_flat_2300":
        assert r["exit_bar_ts"].endswith("22:55:00")
    e, x = r["entry_px"], r["exit_px"]
    want = (x / e - 1 - 0.008) if direction == "long" else (e / x - 1 - 0.008)
    assert r["net_pct"] == pytest.approx(100 * want, abs=1e-3)


def test_engine_late_signal_skipped_not_silent(tmp_path, monkeypatch):
    df = _ohlc(12 * 14, "2026-12-16 09:00", 5, seed=4)
    cell = {"tag": "t__x_gc__long__5m__atr1d0_base__v1", "family": "f", "variant": "v", "sym": "gc", "symbol": "GC=F",
            "dir": "long", "tf": "5m", "category": "buy", "atr_k": 1.0, "exit": "base", "pooled_pfnet": 1.3}
    i = int(np.nonzero((df.index.hour == 22) & (df.index.minute == 30))[0][0]) - 1  # signal 22:25 -> entry 22:30
    _engine(tmp_path, monkeypatch, cell, df, {str(df.index[i])})
    now = df.index[i + 1].to_pydatetime() + dt.timedelta(minutes=2)
    assert main._mcx_ip_step(main.get_db(), now=now, now_ts=1.0)["opened"] == 0
    assert main._MCX_IP_SKIPS[-1]["reason"] == "skipped_session_window"


def test_endpoint_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "e.db"))
    main.init_db()
    out = main.mcx_intraday_paper()
    assert out["paper_only"] is False and out["real_legs"] == [] and out["open"] == [] and out["summary"]["closed"] == 0


# ---------------------------------------------------------------- B-2023 real-money wiring (user 2026-12-17)
_SWING = {"tag": "f__v_gc__long__1d__atr2d5_base__v1", "family": "f", "variant": "v", "sym": "gc", "symbol": "GC=F",
          "dir": "long", "tf": "1d", "category": "swing", "atr_k": 2.5, "exit": "base", "pooled_pfnet": 1.4}
_INTRA = dict(_SWING, tag="f__v_gc__short__5m__atr1d0_base__v1", dir="short", tf="5m", category="short")


@pytest.fixture
def real_cells(monkeypatch):
    monkeypatch.setattr(main, "_MCX_IP_REAL_CELLS", {_SWING["tag"]: _SWING, _INTRA["tag"]: _INTRA})


def test_throttle_evaluates_once_per_bar(tmp_path, monkeypatch):
    df = _ohlc(12 * 14, "2026-12-16 09:00", 5, seed=5)
    cell = dict(_INTRA, dir="long", category="buy")
    real = _engine(tmp_path, monkeypatch, cell, df, set())
    now = dt.datetime(2026, 12, 16, 9, 0) + dt.timedelta(minutes=5 * 101 + 2)
    main._mcx_ip_step(main.get_db(), now=now, now_ts=1.0)
    main._mcx_ip_step(main.get_db(), now=now + dt.timedelta(seconds=40), now_ts=2.0)
    assert len(real["evals"]) == 1
    main._mcx_ip_step(main.get_db(), now=now + dt.timedelta(minutes=5), now_ts=3.0)
    assert len(real["evals"]) == 2


def test_option_pool_mcx_cells_ce_long_pe_short_swing_included(real_cells):
    assert _REAL_POOL(_SWING["tag"], "call") is True
    assert _REAL_POOL(_SWING["tag"], "put") is False
    assert _REAL_POOL(_INTRA["tag"], "put") is True
    assert _REAL_POOL(_INTRA["tag"], "call") is False


def test_hold_depends_on_the_cell_that_fired(real_cells):
    now = dt.datetime(2026, 12, 17, 10, 0)
    old = {"day": "2026-12-16", "exchange_segment": "mcx_fo"}
    # B-2045 (user 2026-12-18 "Single leg all / Exit same day"): a swing / multi-day MCX cell's leg is no longer carried
    assert _REAL_EXIT_TODAY(dict(old, strategy_tag=main.MCX_IP_REAL_PREFIX + _SWING["tag"]), now) is True
    assert main._mcx_ip_leg_holds(dict(old, strategy_tag=main.MCX_IP_REAL_PREFIX + _SWING["tag"])) is False
    assert main._mcx_ip_multiday_cell(dict(old, strategy_tag=main.MCX_IP_REAL_PREFIX + _SWING["tag"])) is True
    assert _REAL_EXIT_TODAY(dict(old, strategy_tag=main.MCX_IP_REAL_PREFIX + _INTRA["tag"]), now) is True
    assert _REAL_EXIT_TODAY(dict(old, strategy_tag=main.MCX_IP_REAL_PREFIX + "unknown__x"), now) is True
    assert _REAL_EXIT_TODAY(dict(old, strategy_tag="single_leg_call"), now) is True


def test_session_live_window():
    assert main._mcx_session_live(dt.datetime(2026, 12, 17, 9, 0)) is True
    assert main._mcx_session_live(dt.datetime(2026, 12, 17, 8, 59)) is False
    assert main._mcx_session_live(dt.datetime(2026, 12, 19, 12, 0)) is False  # Saturday
    assert main._mcx_session_live(dt.datetime(2026, 12, 25, 12, 0)) is False  # B-2035: Christmas, MCX shut all day
    assert main._mcx_session_live(dt.datetime(2026, 12, 17, 23, 45)) is False


def test_sync_skips_carried_mcx_leg_while_mcx_shut(real_cells, monkeypatch):
    row = {"leg_key": "GOLD:CALL", "strategy_tag": main.MCX_IP_REAL_PREFIX + _SWING["tag"], "day": "2026-12-16",
           "exchange_segment": "mcx_fo"}

    class C:
        def execute(self, *a):
            return self

        def fetchone(self):
            return row
    monkeypatch.setattr(main, "_mcx_session_live", lambda now=None: False)
    assert main._sync_real_fo_option_sl(C(), "GOLD:CALL") == "mcx_closed_hold"


def test_real_open_stale_skipped_fresh_buys_with_own_tag(real_cells, monkeypatch):
    import pandas as _pd
    calls, logs = [], []
    monkeypatch.setitem(main._REAL_OPTION_UNDERLYING, "GC=F", "GOLD")
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, lk, side, act, **k: logs.append((lk, act)))
    monkeypatch.setattr(main, "_switch_allows_entries", lambda conn: True)
    monkeypatch.setattr(main, "_mcx_inr_spot", lambda u: 75000.0)
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry",
                        lambda conn, sym, spot, tag, right, tag_col=None: calls.append((sym, spot, tag, right, tag_col)))
    ebar = _pd.Timestamp("2026-12-17 10:00")
    main._mcx_ip_real_open(None, _INTRA, ebar, dt.datetime(2026, 12, 17, 10, 7))
    assert logs == [("GOLD:PUT", "skipped_stale_signal")] and calls == []
    main._mcx_ip_real_open(None, _INTRA, ebar, dt.datetime(2026, 12, 17, 10, 2))
    assert calls == [("GC=F", 75000.0, _INTRA["tag"], "put", main.MCX_IP_REAL_PREFIX + _INTRA["tag"])]
    monkeypatch.setattr(main, "_switch_allows_entries", lambda conn: False)
    main._mcx_ip_real_open(None, _SWING, _pd.Timestamp("2026-12-17"), dt.datetime(2026, 12, 17, 10, 2))
    assert logs[-1] == ("GOLD:CALL", "skipped_switch_off") and len(calls) == 1


def test_real_close_only_own_leg(tmp_path, monkeypatch):
    monkeypatch.setitem(main._REAL_OPTION_UNDERLYING, "GC=F", "GOLD")
    closed = []
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append(row["strategy_tag"]))
    rows = {(("GOLD:CALL", main.MCX_IP_REAL_PREFIX + _SWING["tag"])): {"strategy_tag": "mine"}}

    class C:
        def execute(self, q, args):
            self.r = rows.get(tuple(args))
            return self

        def fetchone(self):
            return self.r
    main._mcx_ip_real_close(C(), _SWING, "stop")
    main._mcx_ip_real_close(C(), dict(_SWING, tag="other__t"), "stop")
    assert closed == ["mine"]


def test_every_wired_cell_has_a_registry_row_judged_by_the_gate():
    import strategy_registry as sr
    cells = mi.load_cells()
    names = {x.name: x for x in sr.REGISTRY}
    for c in cells[:50]:
        assert c["tag"] in names and names[c["tag"]].metrics.pfnet > 1.0
        assert main._STRATEGY_TAG_TO_REGISTRY_NAME.get(c["tag"]) == c["tag"]
        assert main._viability_verdict(c["tag"], check_switch=False)[1] != "unmapped_tag"
