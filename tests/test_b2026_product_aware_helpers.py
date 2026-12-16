"""B-2026 (user 2026-12-16 "Cash against cash, MIS against MIS"): one stock may be held at Kotak as CNC (delivery)
and MIS (intraday) at once. Every Kotak qty/open/exit/SL/reconcile helper that matched an nse_cm row by trdSym alone
now sees only its own product. Scenario: MAHABANK held as CNC 2 (demat holding, swing row) + MIS 5 (intraday buy)."""
import os
import sys
import tempfile
from contextlib import closing
from unittest.mock import MagicMock, patch

import kotak_real_orders as kro
import main

SYM, TRD = "MAHABANK.NS", "MAHABANK-EQ"
HOLD = {"exchangeSegment": "nse_cm", "symbol": "MAHABANK", "series": "EQ", "quantity": "2", "averagePrice": "50"}


def _pos(prod, buy, sell, amt=55.0):
    return {"trdSym": TRD, "exSeg": "nse_cm", "prod": prod, "flBuyQty": str(buy), "flSellQty": str(sell),
            "buyAmt": str(amt * buy), "sellAmt": str(amt * sell)}


def _sl(prod, qty, trigger, oid, side="S"):
    return {"trdSym": TRD, "trnsTp": side, "prcTp": "SL", "ordSt": "trigger pending", "nOrdNo": oid, "qty": str(qty),
            "fldQty": "0", "trgPrc": str(trigger), "prod": prod, "algId": "99999", "ordSrc": "ADMINCPPAPI_NEOTRADEAPI"}


def _kotak(pos, hold=(), orders=()):
    m = MagicMock()
    m.positions.return_value = {"data": list(pos)}
    m.holdings.return_value = {"data": list(hold)}
    m.order_report.return_value = {"data": list(orders)}
    m.limits.return_value = {"Net": "1000"}
    return patch.dict(sys.modules, {"kotak_neo": m})


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()


def _insert_mis_long(c, qty=5):
    c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, "
              "day, strategy, product) VALUES (?, ?, ?, 55.0, 'E1', 0, '2026-12-16', 'orb', 'MIS')", (SYM, TRD, qty))


def _insert_swing(c, qty=2):
    c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
              "opened_at, day, stop_loss, sl_order_id, sl_trigger_price, strategy) "
              "VALUES (?, ?, ?, 50.0, 'E0', 0, '2026-12-10', 45.0, 'SLC', 45.0, 'swing_t')", (SYM, TRD, qty))


def test_prod_class_and_match():
    assert main._kotak_prod_class({"prod": "INTRADAY"}) == "MIS" and main._kotak_prod_class("NRML") == "CNC"
    assert main._kotak_prod_class({}) is None
    assert main._kotak_prod_ok({"prod": "MIS"}, "CNC") is False and main._kotak_prod_ok({}, "CNC") is True
    assert main._kotak_prod_ok({"prod": "MIS"}, None) is True
    assert kro.prod_match({"prod": "CNC"}, "MIS") is False and kro.prod_match({"prod": "MIS"}, "INTRADAY") is True


def test_each_helper_sees_only_its_own_product():
    with _kotak([_pos("CNC", 2, 0), _pos("MIS", 5, 0)], [HOLD]):
        assert main._kotak_symbol_still_open(TRD, "MIS") is True
        assert main._kotak_symbol_still_open(TRD, "CNC") is True
        assert main._real_held_qty(TRD, "MIS") == 5.0
        assert main._real_held_qty(TRD, "CNC") == 2.0  # was the FIRST row whatever its product
    with _kotak([_pos("MIS", 5, 0)], [HOLD]):
        assert main._kotak_symbol_still_open(TRD, "CNC") is False
        assert main._kotak_swing_symbol_still_held(TRD) is True  # the holding, not the MIS row
    with _kotak([_pos("MIS", 5, 5)], [HOLD]):
        assert main._kotak_symbol_still_open(TRD, "MIS") is False
        assert main._kotak_swing_symbol_still_held(TRD) is True
    # an intraday MIS short next to a CNC holding: the short probes read only the MIS row
    with _kotak([_pos("CNC", 3, 1), _pos("MIS", 0, 4)], [HOLD]):
        assert main._real_held_qty_short(TRD) == 4.0
        assert main._kotak_symbol_still_open_short(TRD) is True
    with _kotak([_pos("CNC", 3, 1)], [HOLD]):
        assert main._kotak_symbol_still_open_short(TRD) is False  # a CNC partial sell is no MIS short


def test_mis_qty_reconcile_ignores_cnc_row():
    _fresh_db()
    with closing(main.get_db()) as c:
        _insert_mis_long(c, qty=5)
        c.commit()
        row = c.execute("SELECT * FROM real_positions WHERE symbol = ?", (SYM,)).fetchone()
        with _kotak([_pos("CNC", 2, 0), _pos("MIS", 5, 0)]):
            out = main._reconcile_real_qty(c, row)
        assert out["qty"] == 5  # the old first-row read corrected it to the CNC row's 2


def test_holdings_netting_skips_mis_rows():
    with _kotak([_pos("MIS", 0, 5)], [HOLD]):
        held = main._kotak_holdings_open_by_trdsym()
    assert held[TRD]["qty"] == 2  # an MIS short/sell is never a sold demat holding
    with _kotak([_pos("CNC", 0, 2)], [HOLD]):
        assert TRD not in main._kotak_holdings_open_by_trdsym()  # the holding sold today still nets (B-303)


def test_ghost_evidence_per_product():
    rows = [_pos("MIS", 5, 5)]
    assert main._ghost_sold_today(rows, [], "CNC") == set()
    assert main._ghost_sold_today(rows, [], "MIS") == {TRD}
    assert main._ghost_sold_today(rows, []) == {TRD}


def _exit_kro():
    k = MagicMock()
    k.cancel_all_open_sells.return_value = {"ok": True, "cancelled": []}
    k.place_real_exit.return_value = {"ok": True, "order_id": "X9", "qty": 5, "fill_price": 56.0,
                                      "fill_price_confirmed": True}
    return k


def test_mis_exit_duplicate_guard_does_not_see_cnc_holding(monkeypatch):
    _fresh_db()
    monkeypatch.setattr(main, "_sync_real_positions_external", lambda conn: None)
    with closing(main.get_db()) as c:
        _insert_mis_long(c)
        _insert_swing(c)
        c.commit()
        k = _exit_kro()
        # MIS already squared off; only today's CNC row (and the holding) remain open
        with _kotak([_pos("CNC", 2, 0), _pos("MIS", 5, 5)], [HOLD]), patch.dict(sys.modules, {"kotak_real_orders": k}):
            main._maybe_place_real_exit(c, SYM, reason="test eod")
        k.place_real_exit.assert_not_called()  # pre-B-2026 the CNC row read as "still open" -> sold 5 MIS = a short
        assert c.execute("SELECT 1 FROM real_positions WHERE symbol = ?", (SYM,)).fetchone() is None
        assert c.execute("SELECT qty FROM real_positions_swing WHERE symbol = ?", (SYM,)).fetchone()["qty"] == 2


def test_square_off_sells_mis_qty_only_with_mis_product(monkeypatch):
    _fresh_db()
    monkeypatch.setattr(main, "_sync_real_positions_external", lambda conn: None)
    with closing(main.get_db()) as c:
        _insert_mis_long(c)
        _insert_swing(c)
        c.commit()
        k = _exit_kro()
        with _kotak([_pos("CNC", 2, 0), _pos("MIS", 5, 0)], [HOLD]), patch.dict(sys.modules, {"kotak_real_orders": k}):
            main._maybe_place_real_exit(c, SYM, reason="eod_squareoff 15:10 IST")
        # not refused as "swing owned": the MIS row is its own position; sells its 5 as MIS, never the CNC 2
        k.place_real_exit.assert_called_once()
        a, kw = k.place_real_exit.call_args
        assert a[0] == TRD and a[1] == 5 and kw == {"product": "MIS"}
        assert k.cancel_all_open_sells.call_args[1]["product"] == "MIS"
        assert c.execute("SELECT qty FROM real_positions_swing WHERE symbol = ?", (SYM,)).fetchone()["qty"] == 2


def test_mis_row_never_rerouted_to_swing():
    _fresh_db()
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, product) "
                  "VALUES (?, ?, 5, 55.0, 0, '2026-12-16', 'MIS')", (SYM, TRD))
        row = c.execute("SELECT * FROM real_positions WHERE symbol = ?", (SYM,)).fetchone()
        assert main._reroute_orphan_intraday_to_swing(c, row) is False
        assert c.execute("SELECT 1 FROM real_positions_swing").fetchone() is None


def test_sl_coverage_per_product():
    rows = [_sl("MIS", 5, 52.0, "SLM")]
    assert kro.protection_shortfall(rows, TRD, 2, product="CNC")["uncovered_qty"] == 2  # MIS stop never covers CNC
    assert kro.protection_shortfall(rows, TRD, 5, product="MIS")["uncovered_qty"] == 0
    assert kro.protection_shortfall(rows, TRD, 2)["uncovered_qty"] == 0  # product None: the old whole-symbol read
    kmap = {TRD: {"qty": 5, "is_short": False, "product": "MIS",
                  "by_product": {"MIS": {"qty": 5, "is_short": False, "product": "MIS"},
                                 "CNC": {"qty": 2, "is_short": False, "product": "CNC"}}}}
    un = main._find_unprotected_open_positions(kmap, rows)
    assert un == [{"kotak_trading_symbol": TRD, "qty": 2, "is_short": False, "product": "CNC"}]
    rows2 = [_sl("CNC", 2, 45.0, "SLC")]
    un2 = main._find_unprotected_open_positions(kmap, rows2)
    assert un2 == [{"kotak_trading_symbol": TRD, "qty": 5, "is_short": False, "product": "MIS"}]


def test_cnc_ensure_sl_never_adopts_or_cancels_the_mis_stop(monkeypatch):
    rows = [_sl("MIS", 5, 52.0, "SLM")]
    placed, cancelled = [], []
    monkeypatch.setattr(kro, "_read_order_rows_with_retry", lambda sleep=None: (rows, None))
    monkeypatch.setattr(kro, "apply_entry_day_floor", lambda t, p, side="long": (p, None))
    monkeypatch.setattr(kro, "clamp_stop_to_market", lambda t, p, side="long": (p, None))
    monkeypatch.setattr(kro, "_tick_size_for", lambda t: 0.05)
    monkeypatch.setattr(kro, "_in_closing_session", lambda *a: False)
    monkeypatch.setattr(kro, "cancel_real_order", lambda oid: cancelled.append(oid) or {"ok": True})
    monkeypatch.setattr(kro, "place_real_stop_loss", lambda t, q, p, **k: placed.append((t, q, p, k)) or
                        {"ok": True, "order_id": "NEW", "trigger_price": p})
    kro._RECENT_SL_PLACED.pop(TRD, None)
    res = kro.ensure_resting_sl(TRD, 2, 45.0)  # the swing/holding path: CNC by default
    assert res["action"] == "placed" and placed == [(TRD, 2, 45.0, {})] and cancelled == []
    placed.clear()
    res = kro.ensure_resting_sl(TRD, 2, 45.0, product=None)  # pre-B-2026 behaviour: the MIS stop "covered" it
    assert res["action"] == "adopted_existing" and placed == []


def test_mis_stop_placement_ignores_the_holding_when_mis_is_flat(monkeypatch):
    # MIS bought 5 and sold 5 today, CNC holding 2 untouched: no new MIS SELL stop (it would open a short)
    orders = [{"trdSym": TRD, "trnsTp": "B", "ordSt": "complete", "qty": "5", "fldQty": "5", "prod": "MIS"},
              {"trdSym": TRD, "trnsTp": "S", "ordSt": "complete", "qty": "5", "fldQty": "5", "prod": "MIS"}]
    monkeypatch.setattr(kro, "_holdings_gross_qty", lambda t: 2)
    assert kro._position_already_closed(TRD, 5, "S", orders, product="MIS")["action"] == "skipped_position_closed"
    assert kro._position_already_closed(TRD, 2, "S", orders, product="CNC") is None
    assert kro._position_already_closed(TRD, 5, "S", orders) is None  # old whole-symbol read: holding 2 kept it "open"


def _fake_orders():
    k = MagicMock()
    k.order_rows_from_report.side_effect = lambda r: (r or {}).get("data")
    fail = {"ok": False, "order_id": None, "action": "test", "detail": "test: no order sent"}
    for name in ("place_real_stop_loss", "ensure_resting_sl", "top_up_resting_sl", "place_real_short_stop_loss",
                 "place_real_target", "place_real_exit"):
        getattr(k, name).return_value = dict(fail)
    k.protection_shortfall.return_value = {"covered_qty": 0, "uncovered_qty": 0, "t1_capped": False}
    return k


def test_reconcile_does_not_cross_adopt_or_cross_correct(monkeypatch):
    _fresh_db()
    with closing(main.get_db()) as c:
        _insert_swing(c, qty=2)
        c.commit()
    monkeypatch.setattr(main, "_ghost_session_ok", lambda *a, **k: True)
    fake_orders = _fake_orders()
    pos = [_pos("MIS", 5, 0)]
    orders = [_sl("CNC", 2, 45.0, "SLC"),
              {"trdSym": TRD, "trnsTp": "B", "prcTp": "MKT", "ordSt": "complete", "nOrdNo": "E1", "qty": "5",
               "prod": "MIS", "algId": "99999", "ordSrc": "ADMINCPPAPI_NEOTRADEAPI"}]
    with _kotak(pos, [HOLD], orders), patch.dict(sys.modules, {"kotak_real_orders": fake_orders}):
        result = main._reconcile_real_positions_core(adopt="*")
    with closing(main.get_db()) as c:
        sw = c.execute("SELECT qty FROM real_positions_swing WHERE symbol = ?", (SYM,)).fetchone()
        assert sw is not None and sw["qty"] == 2  # never corrected to the MIS position's 5
        rp = c.execute("SELECT qty, product FROM real_positions WHERE symbol = ?", (SYM,)).fetchone()
    # the untracked MIS position is adopted into the intraday table as MIS, never into the swing table
    assert rp is not None and rp["qty"] == 5 and rp["product"] == "MIS"
    assert [a.get("table") for a in result["adopted"]] == [None]
    assert result["adopted"][0]["product"] == "MIS"
    assert not [g for g in result["removed_ghosts"] if g.get("table") == "real_positions_swing"]


def test_reconcile_long_row_matches_its_own_product_only(monkeypatch):
    _fresh_db()
    with closing(main.get_db()) as c:
        _insert_mis_long(c, qty=5)
        _insert_swing(c, qty=2)
        c.commit()
    monkeypatch.setattr(main, "_ghost_session_ok", lambda *a, **k: True)
    fake_orders = _fake_orders()
    # today's CNC buy row (2) listed FIRST, then the MIS row (5)
    with _kotak([_pos("CNC", 2, 0), _pos("MIS", 5, 0)], [HOLD], [_sl("CNC", 2, 45.0, "SLC"), _sl("MIS", 5, 52.0, "SLM")]), \
            patch.dict(sys.modules, {"kotak_real_orders": fake_orders}):
        result = main._reconcile_real_positions_core()
    with closing(main.get_db()) as c:
        rp = c.execute("SELECT qty, product FROM real_positions WHERE symbol = ?", (SYM,)).fetchone()
        sw = c.execute("SELECT qty FROM real_positions_swing WHERE symbol = ?", (SYM,)).fetchone()
    assert rp["qty"] == 5 and rp["product"] == "MIS"  # never relabelled CNC by B-1578, never sized to 2
    assert sw["qty"] == 2
    assert result["untracked_open_positions"] == []
