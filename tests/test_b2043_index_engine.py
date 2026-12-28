"""B-2043 S2/S3 (user 2026-12-18 "Build step 2 and 3 for nifty sensex now"): NIFTY / SENSEX paper engine + real option
legs (index_intraday.py, main._idx_ip_*, strategy_registry_index_ip.py, scripts/gen_index_intraday_cells.py)."""
import datetime as dt
import importlib.util
import json
import os
import tempfile
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import index_intraday as ii
import main
import nse_fo_chain
from tests.test_b1952_b1955_single_leg_strike_index import chain  # noqa: F401  (fixture)

_REAL_EXIT_TODAY = main._single_leg_must_exit_today  # conftest turns these off for other tests
_REAL_POOL = main._option_pool_allows
REAL_SYNC = main.sync_generic_tables_external
P = main.IDX_IP_REAL_PREFIX

CELL = {"tag": "f__v_nifty__long__5m__atr4d0_base__v1", "family": "f", "variant": "v", "sym": "nifty",
        "symbol": "^NSEI", "dir": "long", "tf": "5m", "category": "buy", "atr_k": 4.0, "exit": "base",
        "pooled_pfnet": 1.3}
SHORT = dict(CELL, tag="f__v_sensex__short__5m__atr1d0_base__v1", sym="sensex", symbol="^BSESN", dir="short",
             category="short")
DAY = dt.datetime(2026, 12, 16)  # a regular NSE Wednesday


def _db(monkeypatch, tmp_path=None, name="i.db"):
    if tmp_path is None:
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
    else:
        path = str(tmp_path / name)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    return main.get_db()


def _ohlc(seed=1):
    idx = pd.date_range("2026-12-16 09:15", "2026-12-16 15:25", freq="5min")
    n = len(idx)
    rng = np.random.default_rng(seed)
    c = 26000 * np.exp(np.cumsum(rng.normal(0, 0.0008, n)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * 1.0004
    lo = np.minimum(o, c) * 0.9996
    return pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c, "Volume": 1000.0}, index=idx)


# ------------------------------------------------------------------ cells: empty = no trades, generator, registry
def test_empty_cells_no_trades_no_errors(tmp_path, monkeypatch):
    # B-2043 same-as-stocks (user 2026-12-18): the committed list is now the stock-wired set; an empty / missing list
    # still means no cells and no trades
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"cells": []}))
    _orig = ii.load_cells
    monkeypatch.setattr(ii, "load_cells", lambda path=str(empty): _orig(path))
    assert ii.load_cells() == [] and ii.load_cells(str(tmp_path / "missing.json")) == []
    c = _db(monkeypatch, tmp_path)
    out = main._idx_ip_step(c, now=DAY.replace(hour=10), now_ts=1.0)
    assert out == {"opened": 0, "closed": 0, "cells": 0}
    assert c.execute("SELECT COUNT(*) FROM index_intraday_paper_trades").fetchone()[0] == 0
    import strategy_registry_index_ip as rip
    assert rip.build(str(tmp_path / "missing.json")) == []
    assert main.index_intraday_paper()["cells_wired"] == 0


def test_load_cells_only_nifty_sensex_strict_floor(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"cells": [dict(CELL, tag="a", pooled_pfnet=1.0), dict(CELL, tag="b"),
                                       dict(CELL, tag="c", sym="gc", symbol="GC=F"), dict(SHORT, tag="d")]}))
    assert [c["tag"] for c in ii.load_cells(str(p))] == ["b", "d"]


def _gen():
    spec = importlib.util.spec_from_file_location("gen_idx", "scripts/gen_index_intraday_cells.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


def test_generator_strict_pooled_floor_best_rpd_and_pooled_hold():
    base = {"family": "f", "variant": "v", "dir": "long", "tf": "5m", "category": "buy", "atr_k": 1.0}
    compact = {
        "pooled_gt1": {"k1": {"n": 30, "sum_win": 12.0, "sum_loss": 10.0, "pfnet": 1.2},
                       "k2": {"n": 20, "sum_win": 13.0, "sum_loss": 10.0, "pfnet": 1.3},
                       "k3": {"n": 5, "sum_win": 3.0, "sum_loss": 0.0, "pfnet": None}},
        "cells": {
            "a": dict(base, sym="nifty", symbol="^NSEI", exit="base", pooled_key="k1", pooled_gt1=True,
                      pooled_pfnet=1.2, ret_per_day_pct=0.1, n=10, avg_held_hrs=1.0),
            "a2": dict(base, sym="sensex", symbol="^BSESN", exit="base", pooled_key="k1", pooled_gt1=True,
                       pooled_pfnet=1.2, ret_per_day_pct=0.05, n=20, avg_held_hrs=2.5),
            "b": dict(base, sym="nifty", symbol="^NSEI", exit="t1R", pooled_key="k2", pooled_gt1=True,
                      pooled_pfnet=1.3, ret_per_day_pct=0.3, n=20, avg_held_hrs=0.5),
            "c": dict(base, sym="nifty", symbol="^NSEI", exit="t2R", pooled_key="k3", pooled_gt1=True,
                      pooled_pfnet=None, ret_per_day_pct=0.9, n=5, avg_held_hrs=0.2),  # no losses: no PFnet number
        }}
    rows = _gen().pick(compact)
    assert [r["tag"] for r in rows] == ["b", "a2"]  # nifty signal: best ret/day 'b'; 'c' has no pooled PFnet
    a2 = rows[1]
    assert a2["pooled_avg_held_hrs"] == pytest.approx((10 * 1.0 + 20 * 2.5) / 30, abs=1e-3)
    assert a2["pooled_n"] == 30 and a2["sum_win_pct"] == 12.0


def test_registry_rows_from_cells(tmp_path):
    import strategy_registry as sr
    import strategy_registry_index_ip as rip
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"source": "index_category_sweep_1.json", "cells": [
        dict(CELL, tag="zz__idx_nifty__long__5m__atr4d0_base__v1", pooled_n=40, pooled_avg_held_hrs=1.5,
             sum_win_pct=13.0, sum_loss_pct=10.0, pooled_tag="k"),
        dict(SHORT, tag="zz__idx_sensex__short__5m__atr1d0_base__v1", pooled_pfnet=0.99)]}))
    rows = rip.build(str(p))
    assert len(rows) == 1
    r = rows[0]
    assert r.metrics.universe == "nse_index_nifty50_sensex" and r.metrics.avg_held_hrs == 1.5
    assert r.metrics.pfnet == 1.3 and sr.TradeCategory.BUY in r.categories and sr.TradeCategory.OPTIONS in r.categories


# ------------------------------------------------------------------ session: cutoff 15:10 / sell 15:20 from the calendar
def test_regular_day_cutoff_1510_sell_1520():
    assert main._idx_close_min(DAY.replace(hour=10)) == 15 * 60 + 30
    assert main._idx_ip_entry_closed(DAY.replace(hour=15, minute=9)) is False
    assert main._idx_ip_entry_closed(DAY.replace(hour=15, minute=10)) is True
    assert main._idx_ip_exit_min(DAY.replace(hour=10)) == 15 * 60 + 20
    row = {"strategy_tag": P + CELL["tag"], "day": "2026-12-16", "exchange_segment": "nse_fo"}
    assert _REAL_EXIT_TODAY(row, DAY.replace(hour=15, minute=19)) is False
    assert _REAL_EXIT_TODAY(row, DAY.replace(hour=15, minute=20)) is True
    # every other single leg keeps the B-1951 15:10 exit
    assert _REAL_EXIT_TODAY(dict(row, strategy_tag="single_leg_call"), DAY.replace(hour=15, minute=10)) is True
    assert _REAL_EXIT_TODAY(dict(row, day="2026-12-15"), DAY.replace(hour=10)) is True  # never carried


def test_short_day_and_tick_and_closed_calendar(monkeypatch):
    monkeypatch.setattr(main, "nse_session_today", lambda now=None: {"source": "special", "open_min": 9 * 60 + 15,
                                                                     "close_min": 14 * 60 + 30, "squareoff_min": 0})
    assert main._idx_close_min(DAY) == 14 * 60 + 30
    assert main._idx_ip_entry_closed(DAY.replace(hour=14, minute=9)) is False
    assert main._idx_ip_entry_closed(DAY.replace(hour=14, minute=10)) is True
    row = {"strategy_tag": P + CELL["tag"], "day": "2026-12-16", "exchange_segment": "nse_fo"}
    assert _REAL_EXIT_TODAY(row, DAY.replace(hour=14, minute=20)) is True
    assert _REAL_EXIT_TODAY(row, DAY.replace(hour=14, minute=19)) is False
    # an evening special session is capped at 15:30: never past 15:30
    monkeypatch.setattr(main, "nse_session_today", lambda now=None: {"source": "special", "open_min": 18 * 60,
                                                                     "close_min": 19 * 60, "squareoff_min": 0})
    assert main._idx_close_min(DAY) == 15 * 60 + 30
    # tick-only day: close unknown -> nse_cas_start_min fallback (15:30 from 07-Dec-2026)
    monkeypatch.setattr(main, "nse_session_today", lambda now=None: {"source": "tick", "open_min": None,
                                                                     "close_min": None, "squareoff_min": None})
    assert main._idx_close_min(DAY) == 15 * 60 + 30
    monkeypatch.setattr(main, "nse_session_today", lambda now=None: None)  # closed day
    assert main._idx_close_min(DAY) is None and main._idx_ip_entry_closed(DAY.replace(hour=10)) is True
    assert main._idx_ip_exit_min(DAY) == 15 * 60 + 20


def test_bar_rules_follow_close():
    assert ii.is_flat_bar(pd.Timestamp("2026-12-16 15:15"), "5m") and not ii.is_flat_bar(pd.Timestamp("2026-12-16 15:10"), "5m")
    assert ii.is_flat_bar(pd.Timestamp("2026-12-16 14:15"), "1h")
    assert ii.entry_bar_ok(pd.Timestamp("2026-12-16 15:05"), "5m") and not ii.entry_bar_ok(pd.Timestamp("2026-12-16 15:10"), "5m")
    assert ii.is_flat_bar(pd.Timestamp("2026-12-16 14:15"), "5m", close_min=14 * 60 + 30)
    assert not ii.entry_bar_ok(pd.Timestamp("2026-12-16 14:10"), "5m", close_min=14 * 60 + 30)


def test_own_sweep_copy_never_touches_mcx_session():
    import mcx_intraday as mi
    sw = ii.sweep()
    assert sw is not mi.sweep() and sw.SESSION_OPEN_MIN == 9 * 60 + 15 and sw.SAME_DAY_ALL is True
    assert mi.sweep().SESSION_OPEN_MIN == 9 * 60 and mi.sweep().SAME_DAY_ALL is False
    assert mi.INTRADAY_FLAT_MIN == 23 * 60


# ------------------------------------------------------------------ engine
def _engine(tmp_path, monkeypatch, cell, df, fire_at):
    _db(monkeypatch, tmp_path, "eng.db")
    for d in (main._IDX_IP_DECIDED, main._IDX_IP_FRAME_CACHE, main._IDX_IP_SEEN):
        d.clear()
    main._IDX_IP_SKIPS.clear()
    real = {"open": [], "close": []}
    monkeypatch.setattr(main, "_idx_ip_real_open", lambda conn, c, ebar, now, spot=None, stop=None:
                        real["open"].append((c["tag"], str(ebar), spot)))
    monkeypatch.setattr(main, "_idx_ip_real_close", lambda conn, c, why: real["close"].append((c["tag"], why)))
    monkeypatch.setattr(ii, "load_cells", lambda path=None: [cell])
    monkeypatch.setattr(main, "_IDX_IP_SPECS", {})
    monkeypatch.setattr(main, "_idx_ip_frame", lambda sym, tf: df)
    monkeypatch.setattr(ii.sweep(), "MIN_BARS", 10)

    def fake_eval(specs, c, comp):
        src = ii.sweep().mirror(comp) if c["dir"] == "short" else comp
        return str(comp.index[-1]) in fire_at, src, None
    monkeypatch.setattr(ii, "evaluate", fake_eval)
    return real


@pytest.mark.parametrize("cell", [CELL, SHORT])
def test_engine_opens_on_signal_and_sells_by_1520(tmp_path, monkeypatch, cell):
    df = _ohlc(seed=3)
    sig = str(df.index[20])
    real = _engine(tmp_path, monkeypatch, cell, df, {sig})
    now = DAY.replace(hour=9, minute=15) + dt.timedelta(minutes=5 * 21 + 2)
    assert main._idx_ip_step(main.get_db(), now=now, now_ts=1.0)["opened"] == 1
    assert real["open"] == [(cell["tag"], str(df.index[21]), pytest.approx(float(df["Open"].iloc[21])))]
    assert main._idx_ip_step(main.get_db(), now=now, now_ts=2.0)["opened"] == 0  # one decision per signal
    main._idx_ip_step(main.get_db(), now=DAY.replace(hour=15, minute=21), now_ts=3.0)
    with closing(main.get_db()) as c:
        r = dict(c.execute("SELECT * FROM index_intraday_paper_trades").fetchone())
    assert r["status"] == "closed"
    assert r["close_reason"] in ("stop", "idx_flat_close_minus_10")
    if r["close_reason"] == "idx_flat_close_minus_10":
        assert r["exit_bar_ts"].endswith("15:15:00")  # last 5m bar ending by 15:20
    assert real["close"] == [(cell["tag"], r["close_reason"])]  # the paper close sells the real leg
    e, x = r["entry_px"], r["exit_px"]
    want = (x / e - 1 - 0.008) if cell["dir"] == "long" else (e / x - 1 - 0.008)
    assert r["net_pct"] == pytest.approx(100 * want, abs=1e-3)


def test_engine_signal_after_1510_skipped_and_logged(tmp_path, monkeypatch):
    df = _ohlc(seed=4)
    i = int(np.nonzero((df.index.hour == 15) & (df.index.minute == 5))[0][0])  # signal 15:05 -> entry 15:10
    real = _engine(tmp_path, monkeypatch, CELL, df, {str(df.index[i])})
    now = DAY.replace(hour=15, minute=12)
    assert main._idx_ip_step(main.get_db(), now=now, now_ts=1.0)["opened"] == 0
    assert main._IDX_IP_SKIPS[-1]["reason"] == "skipped_after_entry_cutoff" and real["open"] == []


def test_engine_previous_day_trade_never_carried(tmp_path, monkeypatch):
    df = _ohlc(seed=5)
    real = _engine(tmp_path, monkeypatch, CELL, df, set())
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO index_intraday_paper_trades (tag, symbol, direction, tf, status, sig_bar_ts, "
                  "entry_bar_ts, opened_ts, entry_px, state_json, last_bar_ts, last_px) VALUES "
                  "(?, '^NSEI', 'long', '5m', 'open', '2026-12-15 10:00:00', '2026-12-15 10:05:00', 1, 100, ?, "
                  "'2026-12-15 10:00:00', 101)", (CELL["tag"], json.dumps({"e": 100.0, "stop": 90.0})))
        c.commit()
    main._idx_ip_step(main.get_db(), now=DAY.replace(hour=9, minute=30), now_ts=2.0)
    with closing(main.get_db()) as c:
        r = c.execute("SELECT status, close_reason FROM index_intraday_paper_trades").fetchone()
    assert tuple(r) == ("closed", "stale_prev_day_close") and real["close"] == [(CELL["tag"], "stale_prev_day_close")]


# ------------------------------------------------------------------ ownership
def _leg(c, leg_key, tag):
    c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token,"
              " exchange_segment, qty, entry_price, opened_at, day) VALUES (?,?,?,?,?,?,?,?,?,?)",
              (leg_key, "NIFTY", tag, "NIFTYCE", "1", "nse_fo", 75, 100.0, 0.0, "2026-12-16"))
    c.commit()


def test_paper_close_sells_only_its_own_leg_and_mirror_exit_skips_it(monkeypatch):
    c = _db(monkeypatch)
    try:
        closed = []
        monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append(row["strategy_tag"]))
        _leg(c, "NIFTY:CALL", "single_leg_call")  # the index mirror's own leg
        main._idx_ip_real_close(c, CELL, "stop")
        assert closed == []  # never touches another engine's leg
        c.execute("UPDATE real_fo_positions SET strategy_tag = ?", (P + CELL["tag"],))
        c.commit()
        main._idx_ip_real_close(c, dict(CELL, tag="other__t"), "stop")
        assert closed == []  # another index cell's tag: not ours
        main._maybe_place_real_fo_option_exit(c, "^NSEI", "call", "paper index long exit")
        assert closed == []  # the index mirror exit never touches it
        main._idx_ip_real_close(c, CELL, "stop")
        assert closed == [P + CELL["tag"]]
    finally:
        c.close()


def test_option_pool_and_registry_name_and_buy_cutoff(monkeypatch):
    monkeypatch.setattr(main, "_IDX_IP_REAL_CELLS", {CELL["tag"]: CELL, SHORT["tag"]: SHORT})
    assert _REAL_POOL(CELL["tag"], "call") is True and _REAL_POOL(CELL["tag"], "put") is False
    assert _REAL_POOL(SHORT["tag"], "put") is True and _REAL_POOL(SHORT["tag"], "call") is False
    monkeypatch.setitem(main._STRATEGY_TAG_TO_REGISTRY_NAME, CELL["tag"], CELL["tag"])
    assert main._registry_name_for_real_tag(P + CELL["tag"]) == CELL["tag"]  # B-2036 updated_pfnet sees these trades
    logs = []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, lk, side, st, **k: logs.append(st))
    monkeypatch.setattr(main, "_idx_ip_entry_closed", lambda now=None: True)
    main._real_fo_buy_contract(None, "NIFTY:CALL", "NIFTY", {"kotak_trading_symbol": "NIFTYCE", "premium": 100,
                                                             "lot_size": 75, "exchange_segment": "nse_fo"},
                               CELL["tag"], P + CELL["tag"], "r")
    assert logs == ["skipped_after_same_day_cutoff"]


# ------------------------------------------------------------------ quantity and strike
def test_lots_are_the_max_inside_every_cap(monkeypatch):
    """Strike-selection lots = the cash caps only (B-1952 budget, FO_MAX_LOTS_PER_ENTRY, one tranche); the risk caps
    come after the pick at the strike's real per-lot risk (tests/test_b2043_same_as_stocks.py)."""
    monkeypatch.setitem(main._real_capital_cache, "value", 40000.0)
    fn = main._idx_ip_lots_fn(None, 100000.0)
    usable = 40000.0 / main.CAPITAL_TRANCHES
    cost = 10.0 * 75
    assert fn(10.0, 75) == min(int(100000 // cost), main.FO_MAX_LOTS_PER_ENTRY, int(usable // cost))
    assert main._idx_ip_lots_fn(None, 1000.0)(10.0, 75) == 1  # the B-1952 cash budget binds
    monkeypatch.setitem(main._real_capital_cache, "value", None)
    assert main._idx_ip_lots_fn(None, 100000.0)(10.0, 75) == 0  # unknown cash: fail closed


def test_zero_lots_logged_skip_and_lots_passed_to_the_buy(monkeypatch):
    logs, buys = [], []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, lk, side, st, **k: logs.append((st, k.get("detail"))))
    monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: buys.append(k))
    con = {"strike": 26000, "premium": 100.0, "lot_size": 75, "kotak_trading_symbol": "NIFTYCE", "lots": 0}
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": None, "real_pnl_today": None})
    monkeypatch.setitem(main._real_capital_cache, "value", 10_000_000.0)
    kw = dict(index_entry=26000.0, index_stop=25950.0)
    main._real_fo_buy_picked(None, "NIFTY:CALL", "NIFTY", con, CELL["tag"], P + CELL["tag"], "call", "^NSEI", 26000,
                             50000.0, "budget", **kw)
    assert logs and logs[0][0] == "skipped_zero_lots_inside_caps" and f"strategy_tag={CELL['tag']}" in logs[0][1]
    assert buys == []
    main._real_fo_buy_picked(None, "NIFTY:CALL", "NIFTY", dict(con, lots=4), CELL["tag"], P + CELL["tag"], "call",
                             "^NSEI", 26000, 50000.0, "budget", **kw)
    assert len(buys) == 1 and buys[0]["budget_inr"] == 50000.0 and buys[0]["max_lots"] == 4
    assert buys[0]["trail_dist"] > 0 and buys[0]["risk_pct_exact"] is True
    logs.clear()
    main._real_fo_buy_picked(None, "NIFTY:CALL", "NIFTY", dict(con, lots=4), CELL["tag"], P + CELL["tag"], "call",
                             "^NSEI", 26000, 50000.0, "budget")  # no index stop: never a trade without an SL
    assert logs[0][0] == "skipped_no_index_stop" and len(buys) == 1


def test_most_active_strike_within_atm_band(chain):  # noqa: F811
    budget = 60000.0
    uncapped = lambda px, lot: int(budget // (px * lot))
    chain["vol"][25900] = 20_000_000  # busiest: an ITM call strike, 2 below ATM
    chain["vol"][26600] = 90_000_000  # busier still but outside ATM +-10: never picked
    kw = dict(max_lot_cost=budget, min_dte=0, lots_fn=uncapped)
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", pick="most_active", **kw)
    assert err is None and c["strike"] == 25900 and c["pick"] == "most_active"
    assert c["lots"] == int(budget // (250.0 * 75))
    # the default pick (every existing caller) is unchanged: max quantity on the OTM side, no 'lots' key
    d, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", **kw)
    assert err is None and d["strike"] == 26500 and "lots" not in d and "pick" not in d
    chain["vol"][26100] = 30_000_000
    p, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "put", pick="most_active", **kw)
    assert err is None and p["strike"] == 26100  # ITM put above ATM is inside the band
    c, err = nse_fo_chain.select_nse_option_contract("NIFTY", 26010, "call", pick="most_active", max_lot_cost=budget,
                                                     min_dte=0, lots_fn=lambda px, lot: 0)
    assert err is None and c["lots"] == 0  # strike fixed first, then qty: 0 lots reaches the caller's skip


def test_existing_one_lot_callers_unchanged(monkeypatch):
    c = _db(monkeypatch)
    try:
        sel, buys = [], []
        monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
        monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda tag: True)
        monkeypatch.setattr(main, "_single_leg_cash_budget", lambda conn: (50000.0, "b"))
        con = {"strike": 26000, "premium": 100.0, "lot_size": 75, "kotak_trading_symbol": "X", "lots": 2}
        monkeypatch.setattr(nse_fo_chain, "select_nse_option_contract",
                            lambda *a, **k: sel.append(k) or (dict(con), None))
        monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: buys.append((a[5], k)))
        main._maybe_place_real_fo_option_entry(c, "^NSEI", 26000.0, "t", "call")
        assert set(sel[0]) == {"max_lot_cost", "min_dte", "lots_fn", "activity_check", "near"}  # B-2209 strike near the price
        assert buys[0] == ("single_leg_call", {"budget_inr": 50000.0})
        monkeypatch.setitem(main._real_capital_cache, "value", 10_000_000.0)
        monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": None, "real_pnl_today": None})
        main._maybe_place_real_fo_option_entry(c, "^NSEI", 26000.0, "t", "call", tag_col=P + "t", pick="most_active",
                                               lots_fn=main._idx_ip_lots_fn, index_entry=26000.0, index_stop=25950.0)
        assert "near" not in sel[1]  # this engine keeps its own most-active strike
        assert sel[1]["pick"] == "most_active" and buys[1][0] == P + "t" and buys[1][1]["max_lots"] == 2
    finally:
        c.close()


def test_real_open_uses_most_active_pick_and_own_prefix(monkeypatch):
    calls, logs = [], []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, lk, side, st, **k: logs.append((lk, st)))
    monkeypatch.setattr(main, "_switch_allows_entries", lambda conn: True)
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(main, "_idx_ip_entry_closed", lambda now=None: False)
    ebar = pd.Timestamp("2026-12-16 10:00")
    main._idx_ip_real_open(None, SHORT, ebar, dt.datetime(2026, 12, 16, 10, 7), 80000.0)
    assert logs == [("SENSEX:PUT", "skipped_stale_signal")] and calls == []
    main._idx_ip_real_open(None, SHORT, ebar, dt.datetime(2026, 12, 16, 10, 2), 80000.0, 80200.0)
    a, k = calls[0]
    assert a[1:5] == ("^BSESN", 80000.0, SHORT["tag"], "put")
    assert k == {"tag_col": P + SHORT["tag"], "pick": "most_active", "lots_fn": main._idx_ip_lots_fn,
                 "index_entry": 80000.0, "index_stop": 80200.0}


# ------------------------------------------------------------------ Upstash mirror + restore-on-wipe, coverage
def test_mirrored_and_restored_after_wipe(monkeypatch):
    t = "index_intraday_paper_trades"
    assert t in main._GENERIC_MIRROR_TABLES and t in main._GENERIC_MIRROR_UPSTASH_TABLES
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(main, "sync_generic_tables_external", REAL_SYNC)
    main._generic_mirror_hydrated.clear()
    main._generic_mirror_last_hash.clear()
    c = _db(monkeypatch)
    c.execute(f"INSERT INTO {t} (tag, symbol, direction, tf, status, sig_bar_ts, opened_ts, entry_px) "
              "VALUES (?, '^NSEI', 'long', '5m', 'open', '2026-12-16 10:00:00', 1, 26000)", (CELL["tag"],))
    c.commit()
    c.close()
    main._generic_mirror_hydrated.add(t)
    REAL_SYNC(only=(t,))
    _db(monkeypatch).close()  # Render disk wiped: fresh DB
    main._generic_mirror_hydrated.clear()
    main.hydrate_generic_tables_from_external(only=(t,))
    with closing(main.get_db()) as c:
        r = c.execute(f"SELECT tag, status FROM {t}").fetchone()
    assert r is not None and tuple(r) == (CELL["tag"], "open")
    assert main._idx_ip_table_ready() is True


def test_own_thread_and_category_coverage():
    assert "_idx_ip_tick" in main._idx_ip_loop.__code__.co_names
    assert "_idx_ip_tick" not in main._fo_tick_steps.__code__.co_names
    cov = main.IDX_IP_CATEGORY_COVERAGE
    for cat in ("buy", "short", "swing", "swing_short", "bidirectional", "futures", "options", "options_multi",
                "commodity", "currency"):
        assert cat in cov and cov[cat]
    assert main.IDX_IP_REAL_PREFIX.startswith("single_leg_")  # 5-min / 30 s governance + B-1952 budget cover it
    assert not main.IDX_IP_REAL_PREFIX.startswith("single_leg_mcx_")


@pytest.fixture(autouse=True)
def _index_real_on(monkeypatch):
    """These tests check the real buy path, which B-2227 keeps switched off."""
    monkeypatch.setattr(main, "INDEX_OPTION_REAL", True)
