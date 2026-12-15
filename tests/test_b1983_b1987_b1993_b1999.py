"""2026-12-14 code-review fixes (user-approved batch):
B-1983 live stop QTY is summed per symbol; a partial cover is flagged and healed by a top-up (never cancel+place);
       a B-1767 T1 partial does not alarm-loop.
B-1993 modify_resting_stop: an order book that still shows the old trigger after one ~1 s re-read is "pending", not
       failed, so callers never cancel+place on Kotak lag alone.
B-1987 order-path READS use kotak_neo.shared_login(), falling back to one fresh login() on a session error.
B-1999 order gates treat the NSE session as closed from the CAS start minute (15:30 from 07-Dec-2026)."""
import datetime as dt
import time
from unittest.mock import MagicMock, patch

import kotak_neo
import kotak_real_fo_orders as kfo
import kotak_real_orders as kro
import main


def _sl(trd="ABC-EQ", side="S", qty="2", trg="100.00", oid="1", st="trigger pending", prod="CNC", fld="0"):
    r = {"trdSym": trd, "trnsTp": side, "prcTp": "SL", "ordSt": st, "nOrdNo": oid, "trgPrc": trg, "prod": prod,
         "fldQty": fld}
    if qty is not None:
        r["qty"] = qty
    return r


# ---------------------------------------------------------------- B-1983: detection
def test_partial_long_cover_is_flagged_with_uncovered_qty():
    out = main._find_unprotected_open_positions({"ABC-EQ": {"qty": 4, "is_short": False}}, [_sl(qty="2")])
    assert out == [{"kotak_trading_symbol": "ABC-EQ", "qty": 4, "is_short": False,
                    "covered_qty": 2, "uncovered_qty": 2}]


def test_full_cover_by_one_or_several_stops_is_protected():
    held = {"ABC-EQ": {"qty": 4, "is_short": False}}
    assert main._find_unprotected_open_positions(held, [_sl(qty="4")]) == []
    assert main._find_unprotected_open_positions(held, [_sl(qty="2", oid="1"), _sl(qty="2", oid="2")]) == []


def test_bare_position_still_flagged_with_zero_cover():
    out = main._find_unprotected_open_positions({"ABC-EQ": {"qty": 3, "is_short": False}}, [])
    assert out == [{"kotak_trading_symbol": "ABC-EQ", "qty": 3, "is_short": False}]  # bare: pre-B-1983 shape


def test_terminal_and_wrong_side_stops_do_not_count():
    rows = [_sl(qty="4", st="cancelled"), _sl(qty="4", side="B", oid="2")]
    out = main._find_unprotected_open_positions({"ABC-EQ": {"qty": 4, "is_short": False}}, rows)
    assert out and "covered_qty" not in out[0]


def test_short_partial_cover_counts_buy_stops():
    out = main._find_unprotected_open_positions({"XYZ-EQ": {"qty": 5, "is_short": True}},
                                                [_sl(trd="XYZ-EQ", side="B", qty="3", prod="MIS")])
    assert out[0]["uncovered_qty"] == 2 and out[0]["is_short"] is True


def test_triggered_stop_and_unreadable_qty_count_as_full_cover():
    trig = {"trdSym": "ABC-EQ", "trnsTp": "S", "prcTp": "L", "ordSt": "open", "nOrdNo": "9", "trgPrc": "99", "qty": "1"}
    held = {"ABC-EQ": {"qty": 4, "is_short": False}}
    assert main._find_unprotected_open_positions(held, [trig]) == []          # B-1556: exit in progress
    assert main._find_unprotected_open_positions(held, [_sl(qty=None)]) == []  # no qty field: old behaviour


def test_partly_filled_stop_counts_only_unfilled_qty():
    out = main._find_unprotected_open_positions({"ABC-EQ": {"qty": 4, "is_short": False}}, [_sl(qty="4", fld="1")])
    assert out[0]["uncovered_qty"] == 1


def test_t1_cap_silences_partial_until_it_expires():
    held = {"ABC-EQ": {"qty": 4, "is_short": False}}
    kro.note_t1_sellable_cap("ABC-EQ", 2)
    assert main._find_unprotected_open_positions(held, [_sl(qty="2")]) == []   # B-1767: no alarm loop
    kro._T1_SELLABLE_CAP["ABC-EQ"]["ts"] = time.time() - kro.T1_CAP_TTL_S - 1
    assert main._find_unprotected_open_positions(held, [_sl(qty="2")])          # re-checked after the TTL


def test_t1_cap_never_hides_a_fully_bare_position():
    kro.note_t1_sellable_cap("ABC-EQ", 2)
    assert main._find_unprotected_open_positions({"ABC-EQ": {"qty": 4, "is_short": False}}, [])


# ---------------------------------------------------------------- B-1983: top-up heal
def _open_session():
    return [patch("kotak_real_orders._before_equity_open", return_value=False),
            patch("kotak_real_orders._in_closing_session", return_value=False)]


def _with(ps, fn):
    for p in ps:
        p.start()
    try:
        return fn()
    finally:
        for p in ps:
            p.stop()


def test_top_up_places_only_uncovered_qty_at_existing_trigger_without_cancel():
    place = MagicMock(return_value={"ok": True, "order_id": "77", "trigger_price": 101.5})
    cancel = MagicMock()
    ps = _open_session() + [patch("kotak_real_orders._place_real_stop_loss_once", place),
                            patch("kotak_real_orders.cancel_real_order", cancel)]
    rows = [_sl(qty="2", trg="101.50", oid="5"), _sl(qty="1", trg="99.00", oid="6")]
    res = _with(ps, lambda: kro.top_up_resting_sl("ABC-EQ", 5, rows))
    assert res["ok"] and res["action"] == "topped_up" and res["topup_qty"] == 2 and res["existing_order_id"] == "5"
    assert place.call_args.args[:3] == ("ABC-EQ", 2, 101.5)
    cancel.assert_not_called()
    # the order book lags: the just-sent top-up counts as cover, so no second top-up / no alarm on the same rows
    assert kro.protection_shortfall(rows, "ABC-EQ", 5)["uncovered_qty"] == 0


def test_top_up_keeps_mis_product_and_short_side():
    place_short = MagicMock(return_value={"ok": True, "order_id": "8", "trigger_price": 210.0})
    ps = _open_session() + [patch("kotak_real_orders._place_real_short_stop_loss_once", place_short)]
    rows = [_sl(trd="XYZ-EQ", side="B", qty="3", trg="210.00", prod="MIS"),
            _sl(trd="XYZ-EQ", side="B", qty="1", trg="215.00", prod="MIS", oid="2")]
    res = _with(ps, lambda: kro.top_up_resting_sl("XYZ-EQ", 6, rows, is_short=True))
    assert res["action"] == "topped_up"
    assert place_short.call_args.args == ("XYZ-EQ", 2, 210.0, "MIS")  # tightest BUY stop for a short


def test_top_up_t1_rejection_records_cap_and_stops_alarm():
    place = MagicMock(return_value={"ok": False, "detail": "RMS:Rule: Check T1 holdings for ABC, Used:2, Available:0"})
    ps = _open_session() + [patch("kotak_real_orders._place_real_stop_loss_once", place)]
    rows = [_sl(qty="2")]
    res = _with(ps, lambda: kro.top_up_resting_sl("ABC-EQ", 4, rows))
    assert res["action"] == "t1_capped" and place.call_count == 1
    assert main._find_unprotected_open_positions({"ABC-EQ": {"qty": 4, "is_short": False}}, rows) == []
    again = _with(_open_session() + [patch("kotak_real_orders._place_real_stop_loss_once", place)],
                  lambda: kro.top_up_resting_sl("ABC-EQ", 4, rows))
    assert again["action"] == "t1_capped" and place.call_count == 1  # no resend while capped


def test_top_up_t1_partial_available_retries_for_available():
    place = MagicMock(side_effect=[{"ok": False, "detail": "Check T1 holdings Used:3, Available:1"},
                                   {"ok": True, "order_id": "9", "trigger_price": 100.0}])
    ps = _open_session() + [patch("kotak_real_orders._place_real_stop_loss_once", place)]
    res = _with(ps, lambda: kro.top_up_resting_sl("ABC-EQ", 5, [_sl(qty="2")]))
    assert res["action"] == "topped_up" and res["topup_qty"] == 1
    assert [c.args[1] for c in place.call_args_list] == [3, 1]


def test_top_up_never_sends_without_a_live_stop_or_in_cas():
    place = MagicMock()
    ps = _open_session() + [patch("kotak_real_orders._place_real_stop_loss_once", place)]
    assert _with(ps, lambda: kro.top_up_resting_sl("ABC-EQ", 4, []))["action"] == "no_live_stop"
    with patch("kotak_real_orders._before_equity_open", return_value=False), \
            patch("kotak_real_orders._in_closing_session", return_value=True), \
            patch("kotak_real_orders._place_real_stop_loss_once", place):
        assert kro.top_up_resting_sl("ABC-EQ", 4, [_sl(qty="2")])["action"] == "skipped_closing_session"
    place.assert_not_called()


def test_b1767_partial_stop_records_t1_cap():
    once = MagicMock(side_effect=[{"ok": False, "detail": "RMS:Rule: Check T1 holdings Used:4, Available:2"},
                                  {"ok": True, "order_id": "3", "trigger_price": 100.0}])
    with patch("kotak_real_orders.apply_entry_day_floor", side_effect=lambda t, p, s: (p, {})), \
            patch("kotak_real_orders._preclamp_long_stop", side_effect=lambda t, p: (p, None)), \
            patch("kotak_real_orders.clamp_stop_to_market", side_effect=lambda t, p, s: (p, {})), \
            patch("kotak_real_orders._place_real_stop_loss_once", once), \
            patch("kotak_real_orders._note_rejected"):
        res = kro._place_real_stop_loss_unlocked("ABC-EQ", 4, 100.0)
    assert res["ok"] and res["partial_qty"] == 2 and kro.t1_sellable_cap("ABC-EQ") == 2


def test_ensure_decide_tops_up_short_cover_instead_of_cancel_place():
    send = MagicMock(return_value={"ok": True, "order_id": "50", "topup_qty": 2})
    cancel = MagicMock()
    with patch("kotak_real_orders._send_top_up", send), patch("kotak_real_orders.cancel_real_order", cancel), \
            patch("kotak_real_orders._in_closing_session", return_value=False):
        res = kro._ensure_resting_sl_decide("ABC-EQ", 4, 100.0, 100.0, [{"order_id": "1", "trigger": 100.0, "qty": 2}])
    assert res["ok"] and res["action"] == "topped_up" and res["order_id"] == "1" and res["topup_order_id"] == "50"
    assert send.call_args.args[:3] == ("ABC-EQ", 2, 100.0)
    cancel.assert_not_called()


def test_ensure_decide_t1_capped_adopts_without_sending():
    kro.note_t1_sellable_cap("ABC-EQ", 2)
    send = MagicMock()
    with patch("kotak_real_orders._send_top_up", send), patch("kotak_real_orders.cancel_real_order") as cancel, \
            patch("kotak_real_orders._in_closing_session", return_value=False):
        res = kro._ensure_resting_sl_decide("ABC-EQ", 4, 100.0, 100.0, [{"order_id": "1", "trigger": 100.0, "qty": 2}])
    assert res["ok"] and res["action"] == "adopted_t1_partial"
    send.assert_not_called()
    cancel.assert_not_called()


def test_partial_cover_held_qty_nets_kotak_truth():
    assert main._partial_cover_held_qty(10, "A-EQ", {"A-EQ": {"qty": 6}}, {}) == 6           # 4 sold today (T+1)
    assert main._partial_cover_held_qty(10, "A-EQ", {"A-EQ": {"qty": 6}},
                                        {"A-EQ": {"qty": 4, "is_short": False}}) == 10          # + today's buy
    assert main._partial_cover_held_qty(10, "A-EQ", {}, {}) == 0                              # not held at all
    assert main._partial_cover_held_qty(10, "A-EQ", None, {}) == 10                           # unreadable: protect


# ---------------------------------------------------------------- B-1993: modify lag
def _mod_env(statuses):
    client = MagicMock()
    client.modify_order.return_value = {"stat": "Ok", "nOrdNo": "111"}
    conf = MagicMock(side_effect=statuses)
    return [patch("kotak_neo.login", return_value=client),
            patch("kotak_real_orders._before_equity_open", return_value=False),
            patch("kotak_real_orders._in_closing_session", return_value=False),
            patch("kotak_real_orders._tick_size_for", return_value=0.05),
            patch("kotak_real_orders._confirm_order_status", conf),
            patch("instance_lease.order_block_reason", return_value=None)], conf


def test_modify_lag_then_caught_up_is_ok():
    ps, conf = _mod_env([{"status": "trigger pending", "row": {"trgPrc": "100.00"}},
                         {"status": "trigger pending", "row": {"trgPrc": "105.00"}}])
    res = _with(ps, lambda: kro.modify_resting_stop("X-EQ", "111", 1, 105.0))
    assert res["ok"] and not res.get("pending") and conf.call_count == 2


def test_modify_lag_still_old_trigger_but_live_is_pending_not_failed():
    old = {"status": "trigger pending", "row": {"trgPrc": "100.00"}}
    ps, conf = _mod_env([old, old])
    res = _with(ps, lambda: kro.modify_resting_stop("X-EQ", "111", 1, 105.0))
    assert res["ok"] and res["pending"] and res["order_id"] == "111" and conf.call_count == 2


def test_modify_lag_then_triggered_is_terminal():
    ps, _ = _mod_env([{"status": "trigger pending", "row": {"trgPrc": "100.00"}}, {"status": "complete", "row": {}}])
    res = _with(ps, lambda: kro.modify_resting_stop("X-EQ", "111", 1, 105.0))
    assert not res["ok"] and res["terminal"]


def test_decide_never_cancel_places_on_modify_lag():
    old = {"status": "trigger pending", "row": {"trgPrc": "100.00"}}
    ps, _ = _mod_env([old, old])
    cancel = MagicMock()
    ps += [patch("kotak_real_orders.cancel_real_order", cancel), patch("kotak_real_orders.place_real_stop_loss")]
    res = _with(ps, lambda: kro._ensure_resting_sl_decide(
        "X-EQ", 1, 105.0, 105.0, [{"order_id": "111", "trigger": 100.0, "qty": 1}]))
    assert res["ok"] and res.get("pending")
    cancel.assert_not_called()


# ---------------------------------------------------------------- B-1987: shared read session
def test_reads_use_shared_session_not_fresh_login():
    shared = MagicMock()
    shared.order_report.return_value = {"data": [{"nOrdNo": "5", "ordSt": "open"}]}
    with patch("kotak_neo.shared_login", return_value=shared), patch("kotak_neo.login") as login:
        st = kro._confirm_order_status("5")
        rows, err = kro._read_order_rows_with_retry(sleep=lambda s: None)
        assert kfo._fo_order_fill("5") is not None
    assert st["status"] == "open" and rows and err is None
    login.assert_not_called()


def test_session_error_reply_falls_back_to_one_fresh_login():
    shared = MagicMock()
    shared.order_report.return_value = {"stat": "Not_Ok", "emsg": "Invalid session, please login again"}
    fresh = MagicMock()
    fresh.order_report.return_value = {"data": []}
    with patch("kotak_neo.shared_login", return_value=shared), patch("kotak_neo.login", return_value=fresh) as login, \
            patch("kotak_neo.invalidate_session") as inv:
        assert kro._kotak_read("order_report") == {"data": []}
    assert login.call_count == 1 and inv.call_count == 1


def test_shared_exception_falls_back_and_plain_error_does_not():
    shared = MagicMock()
    shared.positions.side_effect = RuntimeError("401 Unauthorized")
    fresh = MagicMock()
    fresh.positions.return_value = {"data": []}
    with patch("kotak_neo.shared_login", return_value=shared), patch("kotak_neo.login", return_value=fresh) as login:
        assert kro._kotak_read("positions") == {"data": []}
        assert login.call_count == 1
    shared3 = MagicMock()
    shared3.order_report.side_effect = TimeoutError("read timed out")
    with patch("kotak_neo.shared_login", return_value=shared3), patch("kotak_neo.login") as login3:
        try:
            kro._kotak_read("order_report")
            raise AssertionError("a timeout must propagate to the caller's own retry")
        except TimeoutError:
            pass
        login3.assert_not_called()
    shared2 = MagicMock()
    shared2.order_report.return_value = {"stat": "Not_Ok", "emsg": "No Data"}
    with patch("kotak_neo.shared_login", return_value=shared2), patch("kotak_neo.login") as login2:
        assert kro._kotak_read("order_report")["emsg"] == "No Data"
        login2.assert_not_called()


def test_fo_option_state_reads_on_shared_session():
    shared = MagicMock()
    shared.positions.return_value = {"data": []}
    shared.order_report.return_value = {"data": []}
    with patch("kotak_neo.shared_login", return_value=shared), patch("kotak_neo.login") as login:
        st = kfo.fetch_kotak_option_state("NIFTY25DEC24000CE")
    assert st["ok"]
    login.assert_not_called()


def test_order_placement_still_uses_fresh_login():
    with patch("kotak_neo.login", side_effect=RuntimeError("no creds")) as login, \
            patch("kotak_neo.shared_login") as shared, \
            patch("kotak_real_orders._tick_size_for", return_value=0.05), \
            patch("instance_lease.order_block_reason", return_value=None):
        res = kro._place_real_stop_loss_once("ABC-EQ", 1, 100.0)
    assert not res["ok"] and login.called
    shared.assert_not_called()


# ---------------------------------------------------------------- B-1999: CAS minute is closed for orders
def test_order_gate_closed_from_cas_start_minute():
    tue = dt.datetime(2026, 12, 15, 15, 29)
    assert main._nse_equity_calendar_open(tue)
    assert not main._nse_equity_calendar_open(tue.replace(minute=30))          # CAS v2 from 07-Dec: 15:30 closed
    assert main._nse_equity_calendar_open(tue.replace(minute=30), display=True)  # display keeps inclusive 15:30
    assert main._nse_equity_calendar_open(tue.replace(hour=9, minute=15))


def test_order_gate_before_cas_v2_closes_at_1515():
    fri = dt.datetime(2026, 12, 4, 15, 14)
    assert main._nse_equity_calendar_open(fri)
    assert not main._nse_equity_calendar_open(fri.replace(minute=15))


def test_market_open_now_uses_order_gate():
    class _Fake(dt.datetime):
        now_utc = None

        @classmethod
        def utcnow(cls):
            return cls.now_utc

    with patch.object(main.dt, "datetime", _Fake), patch.object(main, "_tick_open_override", return_value=False):
        _Fake.now_utc = dt.datetime(2026, 12, 15, 10, 0)  # 15:30 IST
        assert not main._nse_equity_market_open_now()
        _Fake.now_utc = dt.datetime(2026, 12, 15, 9, 59)  # 15:29 IST
        assert main._nse_equity_market_open_now()


def test_kotak_neo_shared_login_is_the_read_path():
    assert hasattr(kotak_neo, "shared_login") and hasattr(kotak_neo, "invalidate_session")
