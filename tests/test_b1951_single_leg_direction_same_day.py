"""B-1951 (user 2026-12-10): swing strategies may buy a CE, short strategies a PE; every single-leg option buy is
intraday (no carry-forward, sold before the day closes)."""
import datetime as dt
from contextlib import closing

import main


def _reg(monkeypatch, tag, cats):
    class S:
        categories = tuple(cats)
    monkeypatch.setitem(main._STRATEGY_TAG_TO_REGISTRY_NAME, tag, tag)
    monkeypatch.setattr(main, "_registry_entry", lambda name: S() if name == tag else None)


def test_swing_long_buys_no_option_b1970(monkeypatch):
    _reg(monkeypatch, "primary_base", ["swing"])
    assert main._option_pool_allows("primary_base", "call") is False  # B-1970: options only for intraday
    assert main._option_pool_allows("primary_base", "put") is False
    assert main._option_pool_allows("primary_base") is False


def test_short_sell_buys_put_not_call(monkeypatch):
    _reg(monkeypatch, "range_short", ["short_sell"])
    assert main._option_pool_allows("range_short", "put") is True
    assert main._option_pool_allows("range_short", "call") is False


def test_swing_short_buys_no_option_b1970(monkeypatch):
    _reg(monkeypatch, "vcp_swing_short", ["swing"])
    assert main._option_pool_allows("vcp_swing_short", "put") is False  # B-1970
    assert main._option_pool_allows("vcp_swing_short", "call") is False


def test_buy_and_options_unchanged_and_futures_excluded(monkeypatch):
    _reg(monkeypatch, "orb_buy", ["buy"])
    assert main._option_pool_allows("orb_buy", "call") and main._option_pool_allows("orb_buy", "put")
    _reg(monkeypatch, "fut_only", ["futures", "bidirectional"])
    assert not main._option_pool_allows("fut_only", "call") and not main._option_pool_allows("fut_only", "put")
    assert main._option_pool_allows("unknown_tag_xyz", "call") is False


def test_contract_right_from_symbol():
    assert main._option_contract_right({"kotak_trading_symbol": "SENSEX26DEC85200PE"}) == "put"
    assert main._option_contract_right({"kotak_trading_symbol": "NIFTY26DEC24000CE"}) == "call"
    assert main._option_contract_right({}) is None


def _row(day, seg="nse_fo"):
    return {"day": day, "exchange_segment": seg}


def test_must_exit_today_rules():
    t = dt.datetime(2026, 12, 10, 11, 0)
    assert main._single_leg_must_exit_today(_row("2026-12-09"), t) is True       # carried from yesterday
    assert main._single_leg_must_exit_today(_row("2026-12-10"), t) is False
    assert main._single_leg_must_exit_today(_row("2026-12-10"), t.replace(hour=15, minute=10)) is True
    assert main._single_leg_must_exit_today(_row("2026-12-10", "mcx_fo"), t.replace(hour=15, minute=10)) is False
    assert main._single_leg_must_exit_today(_row("2026-12-10", "mcx_fo"), t.replace(hour=23, minute=10)) is True


def test_entry_cutoff():
    t = dt.datetime(2026, 12, 10, 14, 59)
    assert main._single_leg_entry_closed("nse_fo", t) is False
    assert main._single_leg_entry_closed("bse_fo", t.replace(hour=15, minute=0)) is True
    assert main._single_leg_entry_closed("mcx_fo", t.replace(hour=15, minute=0)) is False
    assert main._single_leg_entry_closed("mcx_fo", t.replace(hour=23, minute=0)) is True


def test_buy_contract_refuses_wrong_direction(monkeypatch):
    _reg(monkeypatch, "primary_base", ["swing"])
    logged = []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, k, s, st, **kw: logged.append(st))
    with closing(main.get_db()) as c:
        main._real_fo_buy_contract(c, "X:SETUP", "SENSEX", {"kotak_trading_symbol": "SENSEX26DEC85200PE",
                                   "premium": 100.0, "exchange_segment": "bse_fo"}, "primary_base", "t", "r")
    assert logged == ["skipped_not_option_pool"]


def test_buy_contract_refuses_after_cutoff(monkeypatch):
    _reg(monkeypatch, "primary_base", ["buy"])
    logged = []
    monkeypatch.setattr(main, "_log_real_fo_attempt", lambda c, k, s, st, **kw: logged.append(st))
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 10, 15, 5))
    with closing(main.get_db()) as c:
        main._real_fo_buy_contract(c, "X:CALL", "TCS", {"kotak_trading_symbol": "TCS26DEC4000CE",
                                   "premium": 50.0, "exchange_segment": "nse_fo"}, "primary_base", "t", "r")
    assert logged == ["skipped_after_same_day_cutoff"]


def test_sync_sells_leg_carried_from_yesterday(monkeypatch):
    import kotak_real_fo_orders
    import nse_fo_chain
    monkeypatch.setattr(kotak_real_fo_orders, "fetch_kotak_option_state",
                        lambda sym: {"ok": True, "net_qty": 50, "live_sls": [], "detail": ""})
    monkeypatch.setattr(nse_fo_chain, "must_force_close_before_expiry", lambda u, e: False)
    closed = []
    monkeypatch.setattr(main, "_close_real_fo_option_leg", lambda c, r, why: closed.append(why) or True)
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM real_fo_positions WHERE leg_key = 'TCS:CALL'")
        c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, "
                  "exchange_segment, expiry, strike, lot_size, qty, entry_price, opened_at, day) "
                  "VALUES ('TCS:CALL','TCS','single_leg_swing_call','TCS26DEC4000CE','1','nse_fo','2026-12-30',4000,50,50,"
                  "20.0, 0, '2020-01-01')")
        c.commit()
        try:
            assert main._sync_real_fo_option_sl(c, "TCS:CALL") == "same_day_exit"
        finally:
            c.execute("DELETE FROM real_fo_positions WHERE leg_key = 'TCS:CALL'")
            c.commit()
    assert closed and "B-1951" in closed[0]


def test_candle_longer_than_one_day_refused(monkeypatch):
    class S:
        categories = ("swing",)
        timeframe = "1w"
    monkeypatch.setitem(main._STRATEGY_TAG_TO_REGISTRY_NAME, "wk_swing", "wk_swing")
    monkeypatch.setattr(main, "_registry_entry", lambda name: S())
    assert main._option_pool_allows("wk_swing", "call") is False
    S.timeframe = "1d"
    assert main._option_pool_allows("wk_swing", "call") is False  # B-1970: swing never buys an option
    S.categories = ("buy",)
    assert main._option_pool_allows("wk_swing", "call") is True
    S.timeframe = "1w"
    assert main._option_pool_allows("wk_swing", "put") is False
