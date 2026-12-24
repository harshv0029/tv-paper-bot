"""B-2202: a real trade closed today shows the strategy that sent its order, not the paper swing holder of the stock."""
import os
import tempfile
from contextlib import closing

import main


def _db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "get_real_trades_today_list", lambda: [
        {"symbol": "YESBANK-EQ", "exit_time_utc": main.time.time(), "entry_price_native": 20.0,
         "exit_price_native": 20.5, "qty": 100, "pnl_inr": -50.0}])


def _entry(conn, side, strategy, ts, status="confirmed"):
    conn.execute("INSERT INTO real_trades (ts, day, symbol, kotak_trading_symbol, side, qty, status, strategy) "
                 "VALUES (?,?,?,?,?,?,?,?)", (ts, "d", "YESBANK.NS", "YESBANK-EQ", side, 100, status, strategy))
    conn.commit()


def _shown():
    return main.get_real_trades_today()["trades"][0]["strategy"]


def test_short_of_today_beats_an_older_buy(monkeypatch):
    _db(monkeypatch)
    now = main.time.time()
    with closing(main.get_db()) as conn:
        _entry(conn, "B", "volume_profile_poc", now - 3 * 86400)
        _entry(conn, "S", "kalman_short", now)
        _entry(conn, "B", "refused_one", now, status="skipped_strategy_not_viable")
    assert _shown() == "kalman_short"


def test_order_log_names_it_when_the_trade_row_has_no_strategy(monkeypatch):
    _db(monkeypatch)
    now = main.time.time()
    with closing(main.get_db()) as conn:
        _entry(conn, "S", None, now)
        conn.execute("INSERT INTO real_order_events (ts, symbol, kotak_trading_symbol, leg, event, detail) VALUES "
                     "(?,?,?,?,?,?)", (now, "YESBANK.NS", "YESBANK-EQ", "short_entry", "confirmed",
                                       "reason=signal from strategy kalman_short at 20.5"))
        conn.commit()
    assert _shown() == "kalman_short"


def test_holding_bought_earlier_keeps_its_own_strategy(monkeypatch):
    _db(monkeypatch)
    with closing(main.get_db()) as conn:
        _entry(conn, "B", "swing_buy", main.time.time() - 3 * 86400)
    assert _shown() == "swing_buy"
