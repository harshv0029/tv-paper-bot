"""B-1269: open gold options count at rupee value (quoted per 10 g) in the B-1952 cash budget."""
import pytest

import main


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    with main.closing(main.get_db()) as c:
        yield c


def test_gold_cash_in_use_counts_rupees(conn, monkeypatch):
    monkeypatch.setitem(main._real_capital_cache, "value", 50000.0)
    conn.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, exchange_segment, "
                 "expiry, strike, lot_size, qty, entry_price, entry_order_id, opened_at, day) VALUES "
                 "('GOLDM:CALL','GOLDM','single_leg_x','GOLDM27JAN150000CE','1','mcx_fo','2027-01-27',150000,100,100,900,'1',1,'2026-12-28')")
    budget, why = main._single_leg_cash_budget(conn)
    assert "open legs Rs9000" in why and budget == 20500.0  # 100 g x 900 per 10 g = Rs9,000, not 90,000
