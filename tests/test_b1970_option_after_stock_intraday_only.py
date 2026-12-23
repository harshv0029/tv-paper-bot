"""B-1970 (user 2026-12-10): options only for intraday strategies, never swing; stock first, then the option
(only after the shares fill and their SL rests); a stock with no option chain behaves as before; View 6 untouched."""
from contextlib import closing
from unittest.mock import MagicMock, patch

import main


def test_swing_entry_logs_skip_and_buys_no_option():
    logged = []
    with patch.object(main, "_swing_option_underlying", return_value="TITAN"), \
         patch.object(main, "_log_real_fo_attempt", side_effect=lambda c, k, s, st, **kw: logged.append((k, st))), \
         patch.object(main, "_maybe_place_equity_option_leg") as leg:
        main._log_swing_option_not_allowed(MagicMock(), "TITAN.NS", "sector_rotation__x__long__1d__v1", "call")
    leg.assert_not_called()
    assert logged == [("TITAN:CALL", "skipped_option_swing_not_allowed")]


def test_no_option_chain_logs_nothing():
    logged = []
    with patch.object(main, "_swing_option_underlying", return_value=None), \
         patch.object(main, "_log_real_fo_attempt", side_effect=lambda *a, **k: logged.append(a)):
        main._log_swing_option_not_allowed(MagicMock(), "SMALLCAP.NS", "t", "call")
    assert logged == []


def test_swing_hooks_never_call_option_legs():
    import inspect
    src = inspect.getsource(main._maybe_place_real_swing_entry) + inspect.getsource(main._maybe_place_real_swing_short_entry)
    assert "_maybe_place_swing_option_leg(" not in src and "_maybe_place_short_option_leg(" not in src
    assert src.count("_log_swing_option_not_allowed(") == 2


def test_short_put_only_after_fill_and_sl():
    src = __import__("inspect").getsource(main._maybe_place_real_short_entry)
    i_put = src.index("_maybe_place_short_option_leg(")
    assert src.index('"S", "confirmed"') < src.index("place_real_short_stop_loss(") < i_put
    assert src.count("_maybe_place_short_option_leg(") == 1


def test_buy_call_only_after_fill_and_sl():
    src = __import__("inspect").getsource(main._maybe_place_real_entry)
    i_call = src.index("_maybe_place_buy_option_leg(")
    assert src.index('"B", "confirmed"') < src.index("sl_confirmed = True") < i_call


def test_buy_leg_tag_and_owner(monkeypatch):
    seen = {}
    monkeypatch.setattr(main, "is_real_fo_trading_enabled", lambda: True)
    monkeypatch.setattr(main, "is_real_swing_trading_enabled", lambda: False)  # buy owner must not need the swing switch
    monkeypatch.setattr(main, "_swing_option_underlying", lambda s: None)  # no chain -> returns quietly
    assert main._maybe_place_buy_option_leg(MagicMock(), "X.NS", "t") is None
    monkeypatch.setattr(main, "_swing_option_underlying", lambda s: "TCS")
    monkeypatch.setattr(main, "_swing_real_entry_session_open", lambda: False)
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda *a, **k: seen.setdefault("log", a))
    main._maybe_place_buy_option_leg(MagicMock(), "TCS.NS", "t")
    # passed the switch gate (swing switch off did not stop it) and stopped at the session gate
    assert seen["log"][1:] == ("TCS:CALL", "B", "skipped_market_closed")  # B-2064: that stop is now logged


def test_buy_exit_closes_only_buy_leg():
    closed = []
    row = {"strategy_tag": "single_leg_buy_call"}
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = row
    with patch.object(main, "_swing_option_underlying", return_value="TCS"), \
         patch.object(main, "_close_real_fo_option_leg", side_effect=lambda c, r, why: closed.append(why)):
        main._close_buy_option_leg(conn, "TCS.NS", "paper exit")
        row["strategy_tag"] = "single_leg_swing_call"
        main._close_buy_option_leg(conn, "TCS.NS", "paper exit")
    assert len(closed) == 1 and "B-1970" in closed[0]
    assert "_close_buy_option_leg(" in __import__("inspect").getsource(main._maybe_place_real_exit)


# Same-day exit for single_leg_buy_call is the generic B-1951 rule (tests/test_b1951_*: any single-leg row).
