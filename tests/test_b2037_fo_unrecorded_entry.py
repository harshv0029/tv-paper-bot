"""B-2037 (SIEMENS26DEC3700PE, 17 Dec 2026): a filled option BUY the app could not record had no SL and no alarm.
(a) the entry row write is retried, and a leg that still cannot be recorded is sold at once;
(b) the 5-min governance matches every Kotak F&O position against real_fo_positions."""
import datetime as dt
import sqlite3
from contextlib import closing

import pytest

import kotak_real_fo_orders
import main


@pytest.fixture(autouse=True)
def _clean():
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM real_fo_positions")
        c.execute("DELETE FROM real_fo_trades")
        c.commit()


def _params(leg="SIEMENS:PUT", sym="SIEMENS26DEC3700PE"):
    return (leg, "SIEMENS", "single_leg_short_put", sym, "123", "nse_fo", "2026-12-29", 3700.0, 175, 175, 13.35,
            "o1", 1.0, "2026-12-17", 13.35, None)


def test_row_write_retries_a_locked_db():
    calls = []

    class Flaky:
        def __init__(self, real):
            self.real = real

        def execute(self, sql, p=()):
            if sql.lstrip().startswith("INSERT INTO real_fo_positions") and len(calls) < 2:
                calls.append(1)
                raise sqlite3.OperationalError("database is locked")
            return self.real.execute(sql, p)

        def commit(self):
            self.real.commit()

        def rollback(self):
            self.real.rollback()

    with closing(main.get_db()) as c:
        assert main._insert_fo_entry_row(Flaky(c), _params(), sleep=lambda s: None) is None
        assert c.execute("SELECT COUNT(*) FROM real_fo_positions").fetchone()[0] == 1
    assert len(calls) == 2


def test_row_write_reports_the_error_when_it_never_succeeds():
    class Dead:
        def execute(self, *a):
            raise sqlite3.OperationalError("database is locked")

        def commit(self):
            pass

        def rollback(self):
            pass

    assert "locked" in main._insert_fo_entry_row(Dead(), _params(), sleep=lambda s: None)


def test_unrecordable_entry_is_sold_at_once(monkeypatch):
    sold = []
    monkeypatch.setattr(kotak_real_fo_orders, "place_real_fo_exit",
                        lambda sym, seg, qty, product="NRML": sold.append((sym, seg, qty)) or {"ok": True, "order_id": "x"})
    monkeypatch.setattr(main, "_insert_fo_entry_row", lambda conn, params, sleep=None: "OperationalError: locked")
    contract = {"kotak_trading_symbol": "SIEMENS26DEC3700PE", "exchange_segment": "nse_fo", "instrument_token": "1",
                "expiry": "2026-12-29", "strike": 3700.0, "lot_size": 175, "premium": 13.35}
    with closing(main.get_db()) as c:
        assert main._unwind_unrecorded_fo_entry(c, "SIEMENS:PUT", contract, 175, "row not written") is True
        row = c.execute("SELECT side, status, detail FROM real_fo_trades").fetchone()
    assert sold == [("SIEMENS26DEC3700PE", "nse_fo", 175)]
    assert row["side"] == "S" and row["status"] == "confirmed" and "B-2037" in row["detail"]


def _pos(sym="SIEMENS26DEC3700PE", seg="nse_fo", buy=175, sell=0):
    return {"trdSym": sym, "exSeg": seg, "flBuyQty": str(buy), "flSellQty": str(sell), "prod": "NRML"}


def _order(sym="SIEMENS26DEC3700PE", when="17-Dec-2026 10:10:25", bot=True):
    return {"trdSym": sym, "trnsTp": "B", "ordSt": "complete", "ordDtTm": when,
            "ordSrc": "ADMINCPPAPI_NEOTRADEAPI" if bot else "ADMINCPPAPI_MOB", "algId": "99999" if bot else "NA"}


def _ist(h, m):
    return dt.datetime(2026, 12, 17, h, m)


def _epoch(ist):
    return (ist - dt.timedelta(minutes=330)).replace(tzinfo=dt.timezone.utc).timestamp()


@pytest.fixture
def sells(monkeypatch):
    out = []
    monkeypatch.setattr(kotak_real_fo_orders, "place_real_fo_exit",
                        lambda sym, seg, qty, product="NRML": out.append((sym, qty, product)) or {"ok": True, "order_id": "x"})
    return out


def test_app_bought_untracked_leg_is_sold(sells):
    with closing(main.get_db()) as c:
        alarms = main._untracked_fo_backcheck(c, [_pos()], [_order()], now_ts=_epoch(_ist(10, 15)), now_ist=_ist(10, 15))
    assert sells == [("SIEMENS26DEC3700PE", 175, "NRML")] and alarms == []


def test_fresh_fill_inside_the_grace_is_left_alone(sells):
    with closing(main.get_db()) as c:
        alarms = main._untracked_fo_backcheck(c, [_pos()], [_order()], now_ts=_epoch(_ist(10, 11)), now_ist=_ist(10, 11))
    assert sells == [] and alarms == []


def test_manual_option_trade_is_alarmed_never_sold(sells):
    with closing(main.get_db()) as c:
        alarms = main._untracked_fo_backcheck(c, [_pos()], [_order(bot=False)], now_ts=_epoch(_ist(10, 15)),
                                              now_ist=_ist(10, 15))
    assert sells == [] and alarms[0]["kotak_trading_symbol"] == "SIEMENS26DEC3700PE"


def test_tracked_leg_and_cash_rows_are_ignored(sells):
    with closing(main.get_db()) as c:
        assert main._insert_fo_entry_row(c, _params()) is None
        alarms = main._untracked_fo_backcheck(c, [_pos(), _pos(sym="ABC-EQ", seg="nse_cm")], [_order()],
                                              now_ts=_epoch(_ist(10, 15)), now_ist=_ist(10, 15))
    assert sells == [] and alarms == []


def test_closed_segment_only_alarms(sells):
    with closing(main.get_db()) as c:
        alarms = main._untracked_fo_backcheck(c, [_pos()], [_order()], now_ts=_epoch(_ist(16, 0)), now_ist=_ist(16, 0))
    assert sells == [] and alarms and alarms[0]["qty"] == 175


def test_failed_sell_stays_alarmed(monkeypatch):
    monkeypatch.setattr(kotak_real_fo_orders, "place_real_fo_exit", lambda *a, **k: {"ok": False, "detail": "rejected"})
    with closing(main.get_db()) as c:
        alarms = main._untracked_fo_backcheck(c, [_pos()], [_order()], now_ts=_epoch(_ist(10, 15)), now_ist=_ist(10, 15))
    assert alarms and alarms[0]["heal"] == "sell_failed"


def test_squared_off_position_is_not_open(sells):
    with closing(main.get_db()) as c:
        assert main._untracked_fo_backcheck(c, [_pos(buy=175, sell=175)], [_order()], now_ts=_epoch(_ist(10, 40)),
                                            now_ist=_ist(10, 40)) == []
