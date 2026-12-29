"""B-2043 same-as-stocks (user 2026-12-18 "Yes / Same to same / As done for nifty 200 symbols"; "use those strategies
for entry and SL calculations, option chain for strike selection and qty"; "CE or PE is decided by strategy direction")
and B-2045 (naked option buys exit the same day; close - 5 min safety net)."""
import datetime as dt
import importlib.util
import json

import pandas as pd
import pytest

import index_intraday as ii
import main
import strategy_registry as sr

P = main.IDX_IP_REAL_PREFIX
_REAL_EXIT_TODAY = main._single_leg_must_exit_today  # conftest turns it off for other tests
DAY = dt.datetime(2026, 12, 16)  # a regular NSE Wednesday (15:30 close)


def _gen():
    spec = importlib.util.spec_from_file_location("gen_idx_same", "scripts/gen_index_intraday_cells.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


# ------------------------------------------------------------------ the list = the stock-wired set
PROD_COST = {"equity_intraday": 0.10, "equity_swing": 0.35}  # strategy_registry.PRODUCT_COST_PCT (conftest zeroes it)


def test_index_list_equals_stock_wired_set_minus_counted_unsupported(monkeypatch):
    monkeypatch.setattr(sr, "PRODUCT_COST_PCT", dict(PROD_COST))  # the live wiring is judged at the product cost
    g = _gen()
    wired = g.stock_wired(main)
    rows, unsupported = g.stock_cells(main, log=lambda *_: None)
    stock_tags = {t for t, _d in wired}
    got = {r["stock_tag"] for r in rows}
    assert got <= stock_tags
    assert len(stock_tags) - len(got) == sum(unsupported.values())  # every dropped tag is counted with a reason
    assert all(r["dir"] == r["stock_tag"].split("__")[2] for r in rows)  # the tag's own direction
    assert {(r["sym"], r["symbol"]) for r in rows} == {("nifty", "^NSEI"), ("sensex", "^BSESN")}
    assert len(rows) == 2 * len(got)
    for r in rows:  # same signal: the stock tag's own spec, ATR k from the stock tag / cell
        assert r["family"].startswith("stk_") and r["variant"] == r["stock_tag"]
        assert float(r["pooled_pfnet"]) > 1.0 and r["registry_name"]
    rpd = [r["ret_per_day_pct"] for r in rows if r["ret_per_day_pct"] is not None]
    assert rpd == sorted(rpd, reverse=True)  # ordered by return per day
    committed = json.load(open("docs/index_intraday_cells.json"))
    assert committed["source"] == "stock_wired"
    # plus the index-backtest cells (user 2026-12-18 "Wire them if they cross the pfnet"; no registry_name)
    assert {c["tag"] for c in committed["cells"] if c.get("registry_name")} == {r["tag"] for r in rows}


def test_view1_derived_from_the_stock_row_never_stored(monkeypatch):
    cells = json.load(open("docs/index_intraday_cells.json"))["cells"]
    assert cells and not any("view1" in k for c in cells for k in c)  # no stored viability flag
    c = next(c for c in cells if not main._own_list_refusal(c.get("stock_tag")))  # B-2180 closes the share cell only
    assert main._STRATEGY_TAG_TO_REGISTRY_NAME[c["tag"]] == c["registry_name"]  # the stock registry row
    import strategy_registry_index_ip as rip
    assert not any(r.name == c["tag"] for r in rip.build())  # no second registry row for a same-as-stocks cell
    monkeypatch.setattr(main, "REAL_ENTRY_REQUIRES_EXPLORER_STACK", False)
    monkeypatch.setattr(sr, "VIABLE_STACK_ACTIVE", False)
    monkeypatch.setattr(main, "_load_viable_overrides", lambda: sr.VIABLE_OVERRIDES)
    stock = main._viability_verdict_for_registry_name(c["registry_name"], c["stock_tag"])
    assert main._viability_verdict(c["tag"], check_switch=False) == stock


def test_stock_replay_hold_closes_the_index_real_entry(monkeypatch):
    cell = {"tag": "x__y_nifty__long__1d__atr4_h20__v1", "symbol": "^NSEI", "dir": "long", "tf": "1d",
            "stock_tag": "x__y__long__1d__atr4_h20__v1"}
    logs, calls = [], []
    monkeypatch.setattr(main, "REPLAY_FAILED_TAGS", frozenset({cell["stock_tag"]}))
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, lk, side, st, **k: logs.append(st))
    monkeypatch.setattr(main, "_switch_allows_entries", lambda conn: True)
    monkeypatch.setattr(main, "_idx_ip_entry_closed", lambda now=None: False)
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry", lambda *a, **k: calls.append(1))
    main._idx_ip_real_open(None, cell, pd.Timestamp("2026-12-16 10:00"), dt.datetime(2026, 12, 16, 10, 2), 26000, 25900)
    assert logs == ["skipped_strategy_not_viable"] and calls == []


def test_caps_unchanged():
    assert main.IDX_IP_RISK_PER_TRADE_PCT == 1.0 and main.CAPITAL_TRANCHES == 2
    assert main.SINGLE_LEG_CASH_FRAC == 0.5


def test_empty_list_no_trades(tmp_path, monkeypatch):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"cells": []}))
    assert ii.load_cells(str(p)) == []
    monkeypatch.setattr(ii, "load_cells", lambda path=None: [])
    assert main._idx_ip_step(None, now=DAY.replace(hour=10), now_ts=1.0) == {"opened": 0, "closed": 0, "cells": 0}


# ------------------------------------------------------------------ exits / signals on the index
def test_book_trail_is_armed_at_once_and_index_tag_grammar():
    cell = {"exit": "trailatr0", "atr_k": 1.0, "tf": "1h"}
    st = ii.new_state(cell, 100.0, 2.0)  # R = 2
    x, _ = ii.step_bar(cell, st, 100.0, 103.0, 99.5, 102.5, pd.Timestamp("2026-12-16 10:15"))
    assert x is None and st["stop"] == pytest.approx(100.5)  # best close 102.5 - R, no 1R arming wait
    assert ii.index_tag("a__b__long__1d__atr4_h20__v1", "sensex") == "a__b_sensex__long__1d__atr4_h20__v1"
    assert ii.tag_atr_k("a__b__long__1d__atr0d5_exittrail_hold20__v1") == 0.5


def test_bench_families_counted_not_silent():
    t = next((t for t, c in main.BOOK_DAILY_CELLS.items() if c[1] in ("ltcm_relval",)
              or c[1] in getattr(c[0], "BENCH_FAMILIES", ())), None)
    if t is None:
        pytest.skip("no bench book cell wired")
    assert t not in ii.stock_resolved(main)
    assert "bench" in ii.stock_unsupported_reason(main, t)


# ------------------------------------------------------------------ CE / PE by direction, SL mapping, qty
@pytest.mark.parametrize("symbol,leg", [("^NSEI", "NIFTY"), ("^BSESN", "SENSEX")])
@pytest.mark.parametrize("d,right", [("long", "call"), ("short", "put")])
def test_ce_pe_decided_by_strategy_direction(monkeypatch, symbol, leg, d, right):
    calls, logs = [], []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda conn, lk, side, st, **k: logs.append((lk, st)))
    monkeypatch.setattr(main, "_switch_allows_entries", lambda conn: True)
    monkeypatch.setattr(main, "_idx_ip_entry_closed", lambda now=None: False)
    monkeypatch.setattr(main, "_maybe_place_real_fo_option_entry", lambda *a, **k: calls.append((a, k)))
    cell = {"tag": f"f__v_x__{d}__5m__atr1d0_base__v1", "symbol": symbol, "dir": d, "tf": "5m"}
    main._idx_ip_real_open(None, cell, pd.Timestamp("2026-12-16 10:00"), dt.datetime(2026, 12, 16, 10, 2), 1000.0,
                           990.0 if d == "long" else 1010.0)
    (a, k), = calls
    assert a[4] == right  # long -> buy CE, short -> buy PE (option buying only)
    assert main._REAL_OPTION_UNDERLYING[symbol] == leg


def test_option_sl_from_the_index_stop_and_trails():
    trig, dist, unit = main._idx_ip_option_sl(100.0, 0.5, 26000.0, 25950.0)
    assert (trig, dist) == (75.0, 25.0)  # premium - |delta| x (index entry - index stop)
    assert unit == pytest.approx(25.0 + 75.0 * main.FO_OPTION_SL_LIMIT_OFFSET_PCT / 100.0)
    assert main._idx_ip_option_sl(10.0, 0.9, 26000.0, 25900.0)[0] == pytest.approx(main.FO_OPTION_TICK)  # never <= 0
    row = {"entry_price": 100.0, "strategy_tag": P + "t", "trail_dist": 25.0}
    assert main._fo_option_desired_trigger(row, 100.0, 0.0) == 75.0  # initial resting SL
    assert main._fo_option_desired_trigger(row, 130.0, 75.0) == 105.0  # trails the same distance under the peak
    assert main._fo_option_desired_trigger(row, 110.0, 105.0) == 105.0  # never lowers


def test_delta_from_the_chain_premium_with_fallback():
    c = {"premium": 120.0, "strike": 26000.0, "dte": 3}
    d, src = main._idx_ip_option_delta(c, 26000.0, "call")
    assert src == "chain_premium_iv" and 0.4 < d < 0.6  # ATM call
    assert main._idx_ip_option_delta(dict(c, delta=-0.42), 26000.0, "put") == (0.42, "chain")
    assert main._idx_ip_option_delta({"premium": 0.0, "strike": 1}, 26000.0, "call") == (0.5, "fallback")


@pytest.mark.parametrize("name,lot,prem,entry,stop,want", [
    ("NIFTY", 75, 120.0, 26000.0, 25960.0, 1),    # dist 20, SL 100, per-lot risk 75 x 25 = 1875 <= 2500
    ("SENSEX", 20, 300.0, 85000.0, 84870.0, 1),   # dist 65, SL 235, per-lot risk 20 x 76.75 = 1535 <= 2500
])
def test_qty_from_real_per_lot_option_risk(monkeypatch, name, lot, prem, entry, stop, want):
    monkeypatch.setitem(main._real_capital_cache, "value", 500000.0)  # usable 2.5L, 1% = Rs2500
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": None, "real_pnl_today": None})
    trig, dist, unit = main._idx_ip_option_sl(prem, 0.5, entry, stop)
    lots, why = main._idx_ip_risk_lots(None, {"lot_size": lot, "lots": 10}, unit)
    assert lots == want == int(2500 // (unit * lot))
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"left_inr": unit * lot * 0.5})
    assert main._idx_ip_risk_lots(None, {"lot_size": lot, "lots": 10}, unit)[0] == 0  # daily loss cap binds
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": None, "real_pnl_today": None})
    assert main._idx_ip_risk_lots(None, {"lot_size": lot, "lots": 0}, unit)[0] == 0  # never above the cash caps


def test_buy_passes_the_mapped_sl_and_exact_risk(monkeypatch):
    buys = []
    monkeypatch.setitem(main._real_capital_cache, "value", 500000.0)
    monkeypatch.setattr(main, "_real_loss_budget", lambda conn: {"cap_inr": None, "real_pnl_today": None})
    monkeypatch.setattr(main, "_real_fo_buy_contract", lambda *a, **k: buys.append(k))
    con = {"strike": 26000, "premium": 120.0, "lot_size": 75, "kotak_trading_symbol": "N", "lots": 5, "dte": 3,
           "delta": 0.5}
    main._real_fo_buy_picked(None, "NIFTY:CALL", "NIFTY", con, "t", P + "t", "call", "^NSEI", 26000, 1e6, "b",
                             index_entry=26000.0, index_stop=25960.0)
    (k,), = [buys]
    assert k["trail_dist"] == 20.0 and k["max_lots"] == 1 and k["risk_pct_exact"] is True
    assert k["risk_pct"] == pytest.approx(25.0 / 120.0 * 100.0, abs=1e-3)


# ------------------------------------------------------------------ B-2045 same day, close - 5 safety net
def _row(tag, day="2026-12-16", seg="nse_fo"):
    return {"strategy_tag": tag, "day": day, "exchange_segment": seg}


def test_multi_day_strategy_leg_sold_same_day_at_close_minus_10(monkeypatch):
    cell = {"tag": "afml_sadf__mom_nifty__long__1d__atr0d5_c2d0_exittrail_hold20__v1", "tf": "1d", "dir": "long"}
    monkeypatch.setitem(main._IDX_IP_REAL_CELLS, cell["tag"], cell)
    r = _row(P + cell["tag"])
    assert ii.is_intraday(cell) is True
    assert _REAL_EXIT_TODAY(r, DAY.replace(hour=15, minute=19)) is False
    assert _REAL_EXIT_TODAY(r, DAY.replace(hour=15, minute=20)) is True
    assert _REAL_EXIT_TODAY(r, DAY.replace(day=17, hour=9, minute=16)) is True  # never carried


def test_safety_net_window_close_minus_5_only():
    assert main._b2045_in_window(DAY.replace(hour=15, minute=24)) is False
    assert main._b2045_in_window(DAY.replace(hour=15, minute=25)) is True
    assert main._b2045_in_window(DAY.replace(hour=15, minute=30)) is False
    assert main._b2045_in_window(dt.datetime(2026, 12, 19, 15, 26)) is False  # Saturday


def _kotak(monkeypatch, rows, order):
    import kotak_real_orders as kro

    def read(m, *a, **k):
        order.append(("kotak", m))
        return {"data": rows}
    monkeypatch.setattr(kro, "_kotak_read", read)


class _Conn:
    def __init__(self, rows, order):
        self.rows, self.order = rows, order

    def execute(self, sql, args=()):
        self.order.append(("db", args[0] if args else None))
        hit = self.rows.get(args[0]) if args else None

        class R:
            def fetchone(_s):
                return hit
        return R()

    def commit(self):
        pass


def test_safety_net_kotak_first_owner_routing_mcx_excluded(monkeypatch):
    order, closed = [], []
    pos = [{"trdSym": "NIFTY26DEC26000CE", "exSeg": "nse_fo", "flBuyQty": "75", "flSellQty": "0"},
           {"trdSym": "SENSEX26DEC85000PE", "exSeg": "bse_fo", "flBuyQty": "20", "flSellQty": "0"},
           {"trdSym": "GOLDM26DEC70000CE", "exSeg": "mcx_fo", "flBuyQty": "10", "flSellQty": "0"},
           {"trdSym": "RELIANCE26DEC1500CE", "exSeg": "nse_fo", "flBuyQty": "500", "flSellQty": "500"},
           {"trdSym": "INFY26DEC1600PE", "exSeg": "nse_fo", "flBuyQty": "400", "flSellQty": "0"}]
    _kotak(monkeypatch, pos, order)
    db = {"NIFTY26DEC26000CE": {"leg_key": "NIFTY:CALL", "strategy_tag": P + "a__b_nifty__long__1d__x__v1"},
          "SENSEX26DEC85000PE": {"leg_key": "SENSEX:PUT", "strategy_tag": "single_leg_put"}}
    import kotak_real_fo_orders as krfo
    monkeypatch.setattr(krfo, "fetch_kotak_option_state", lambda s: {"ok": True, "net_qty": 1, "book_net": 1})
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append((row["leg_key"], why))
                        or True)
    tg = []
    monkeypatch.setattr(main._tgn, "enabled", lambda: True)
    monkeypatch.setattr(main._tgn, "send", lambda t: tg.append(t))
    main._B2045_STATE["alarms_sent"].clear()
    out = main._b2045_safety_net(_Conn(db, order), now=DAY.replace(hour=15, minute=26))
    assert order[0] == ("kotak", "positions")  # Kotak first, then the DB
    assert out["open"] == 3 and out["sold"] == 2 and out["untracked"] == ["INFY26DEC1600PE"]  # no owner: alarm only
    assert [c[0] for c in closed] == ["NIFTY:CALL", "SENSEX:PUT"]
    assert all(main.B2045_REASON in c[1] for c in closed)
    assert not any("GOLDM" in str(o) for o in order[1:])  # MCX never looked up or sold
    assert len(tg) == 1 and "RED B-2045" in tg[0] and "INFY26DEC1600PE" in tg[0]
    main._b2045_safety_net(_Conn(db, order), now=DAY.replace(hour=15, minute=27))
    assert len(tg) == 1  # one alarm per set of open legs, the exit retried every tick


def test_safety_net_no_double_sell_and_noop(monkeypatch):
    import kotak_real_fo_orders as krfo
    order = []
    _kotak(monkeypatch, [], order)
    out = main._b2045_safety_net(_Conn({}, order), now=DAY.replace(hour=15, minute=26))
    assert out == {"ran": True, "open": 0, "sold": 0, "untracked": [], "error": None}
    assert main._b2045_safety_net(_Conn({}, order), now=DAY.replace(hour=14, minute=0))["ran"] is False
    # a resting exit SELL (order book net 0 while positions still show the qty): no second SELL
    order, closed = [], []
    _kotak(monkeypatch, [{"trdSym": "NIFTYXCE", "exSeg": "nse_fo", "flBuyQty": "75", "flSellQty": "0"}], order)
    monkeypatch.setattr(krfo, "fetch_kotak_option_state", lambda s: {"ok": True, "net_qty": 75, "live_sls": [],
                                                                       "book_buy": 75, "book_net": 0})
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append(row) or True)
    out = main._b2045_safety_net(_Conn({"NIFTYXCE": {"leg_key": "NIFTY:CALL", "strategy_tag": P + "t"}}, order),
                                 now=DAY.replace(hour=15, minute=26))
    assert out["open"] == 1 and out["sold"] == 0 and closed == []

def test_safety_net_unreadable_kotak_stays_loud(monkeypatch):
    import kotak_real_orders as kro
    monkeypatch.setattr(kro, "_kotak_read", lambda m, *a, **k: {"error": "down"})
    out = main._b2045_safety_net(_Conn({}, []), now=DAY.replace(hour=15, minute=26))
    assert out["error"] and main._B2045_STATE["active"] is True


def test_safety_net_sells_leg_carried_over_from_earlier_day(monkeypatch):
    """B-2045: a leg bought on an earlier day has no BUY in today's order book (book_buy 0, book_net 0); it must be
    sold, not mistaken for an already-resting exit."""
    import kotak_real_fo_orders as krfo
    order, closed = [], []
    _kotak(monkeypatch, [{"trdSym": "NIFTYYCE", "exSeg": "nse_fo", "cfBuyQty": "75", "cfSellQty": "0",
                          "flBuyQty": "0", "flSellQty": "0"}], order)
    monkeypatch.setattr(krfo, "_pos_net_qty", lambda r: 75.0)
    monkeypatch.setattr(krfo, "fetch_kotak_option_state", lambda s: {"ok": True, "net_qty": 75, "live_sls": [],
                                                                       "book_buy": 0, "book_net": 0})
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append(row) or True)
    out = main._b2045_safety_net(_Conn({"NIFTYYCE": {"leg_key": "NIFTY:CALL", "strategy_tag": P + "t"}}, order),
                                 now=DAY.replace(hour=15, minute=26))
    assert out["open"] == 1 and out["sold"] == 1 and len(closed) == 1


def test_safety_net_mcx_window_sells_mcx_leg_same_day(monkeypatch):
    """B-2045 extended (user 2026-12-18 "Single leg all / Exit same day as of now"): MCX legs get the net at MCX close - 5;
    NSE / BSE legs are not touched in the MCX window (their close passed long ago)."""
    import kotak_real_fo_orders as krfo
    mc = main.mcx_close_min(DAY)
    t = DAY.replace(hour=(mc - 4) // 60, minute=(mc - 4) % 60)
    assert main._b2045_segments(t) == main.B2045_MCX_SEGMENTS
    assert main._b2045_segments(DAY.replace(hour=15, minute=26)) == main.B2045_SEGMENTS
    assert main._b2045_in_window(DAY.replace(hour=(mc - 6) // 60, minute=(mc - 6) % 60)) is False
    order, closed = [], []
    _kotak(monkeypatch, [{"trdSym": "GOLDM26DEC70000CE", "exSeg": "mcx_fo", "flBuyQty": "10", "flSellQty": "0"},
                         {"trdSym": "NIFTYZCE", "exSeg": "nse_fo", "flBuyQty": "75", "flSellQty": "0"}], order)
    monkeypatch.setattr(krfo, "fetch_kotak_option_state", lambda s: {"ok": True, "net_qty": 10, "book_buy": 10,
                                                                       "book_net": 10})
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda conn, row, why: closed.append(row["leg_key"]) or True)
    monkeypatch.setattr(main._tgn, "enabled", lambda: False)
    db = {"GOLDM26DEC70000CE": {"leg_key": "GOLDM:CALL", "strategy_tag": main.MCX_IP_REAL_PREFIX + "x"},
          "NIFTYZCE": {"leg_key": "NIFTY:CALL", "strategy_tag": P + "t"}}
    out = main._b2045_safety_net(_Conn(db, order), now=t)
    assert out["open"] == 1 and out["sold"] == 1 and closed == ["GOLDM:CALL"]


@pytest.fixture(autouse=True)
def _index_real_on(monkeypatch):
    """These tests check the real buy path, which B-2227 keeps switched off."""
    monkeypatch.setattr(main, "INDEX_OPTION_REAL", True)
