"""B-2040 part 3: each closed real trade is priced from its own exit orders, not the day's average of the contract."""
import time

import pytest

import main

SYM = "NIFTY26DEC25500CE"


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "x.db"))
    main.init_db()
    c = main.get_db()
    c.execute("INSERT INTO kotak_fill_ledger (day, trdsym, prod, source, seg, buy_qty, buy_amt, sell_qty, sell_amt, updated_at) "
              "VALUES (?, ?, 'NRML', 'kotak_positions', 'nse_fo', 130, 13000, 130, 14300, 1)", (main.ist_now().strftime("%Y-%m-%d"), SYM))
    yield c
    c.close()


def _closed(c, opened, table="real_fo_positions", qty=65, direction="long", deleted=None, sym=SYM):
    c.execute("INSERT INTO real_closed_trades (src_table, direction, strategy_tag, symbol, kotak_trading_symbol, qty, entry_price, "
              "opened_at, deleted_ts) VALUES (?, ?, 't', 'leg', ?, ?, 100, ?, ?)", (table, direction, sym, qty, opened, deleted or time.time()))
    c.commit()
    return c.execute("SELECT max(id) FROM real_closed_trades").fetchone()[0]


def _sold(c, oid, ts):
    c.execute("INSERT INTO real_fo_trades (ts, day, leg_key, kotak_trading_symbol, side, qty, status, order_id) "
              "VALUES (?, 'd', 'leg', ?, 'S', 65, 'confirmed', ?)", (ts, SYM, oid))
    c.commit()


def _book(oid, px, qty=65, side="S", st="complete", sym=SYM):
    return {"nOrdNo": oid, "avgPrc": str(px), "fldQty": str(qty), "trnsTp": side, "ordSt": st, "trdSym": sym}


def _row(c, i):
    return dict(c.execute("SELECT * FROM real_closed_trades WHERE id = ?", (i,)).fetchone())


def test_two_trades_of_one_contract_get_their_own_exit(db):
    t = time.time()
    a = _closed(db, t - 3000, deleted=t - 2000)
    b = _closed(db, t - 1500, deleted=t - 100)
    _sold(db, "1", t - 2001)
    _sold(db, "2", t - 101)
    assert main._match_exit_fills(db, [_book("1", 90), _book("2", 130)]) == 2
    assert main._resolve_real_closed_trades(db)["resolved"] == 2
    assert [(_row(db, i)["exit_price"], _row(db, i)["exit_src"]) for i in (a, b)] == [(90.0, "order"), (130.0, "order")]


def test_no_own_order_waits_then_uses_the_day_average_and_says_so(db):
    i = _closed(db, time.time() - 500)
    assert main._match_exit_fills(db, [_book("9", 90)]) == 0
    assert main._resolve_real_closed_trades(db)["waiting"] == 1
    assert main._resolve_real_closed_trades(db, now_ts=time.time() + 901)["resolved"] == 1
    assert (_row(db, i)["exit_price"], _row(db, i)["exit_src"]) == (110.0, "day_average")


@pytest.mark.parametrize("o", [_book("1", 90, qty=30), _book("1", 90, side="B"), _book("1", 90, st="cancelled"), _book("1", 90, sym="OTHER"),
                               _book("1", None), _book("1", 90, qty=130)])
def test_a_fill_that_is_not_exactly_this_trade_is_not_used(db, o):
    t = time.time()
    i = _closed(db, t - 500)
    _sold(db, "1", t - 1)
    assert main._match_exit_fills(db, [o]) == 0 and _row(db, i)["exit_fill_price"] is None


def test_an_equity_stop_filled_at_the_exchange_and_a_short_cover(db):
    t = time.time()
    a = _closed(db, t - 500, "real_positions", 10, sym="AB-EQ")
    b = _closed(db, t - 500, "real_positions_swing_short", 5, "short", sym="CD-EQ")
    for sym, leg, oid in (("AB-EQ", "sl", "1"), ("CD-EQ", "short_cover", "2")):
        main._log_real_order_event(db, "x", leg, "placed", kotak_trading_symbol=sym, order_id=oid, reason="t")
    main._match_exit_fills(db, [_book("1", 95, 10, sym="AB-EQ"), _book("2", 98, 5, "B", sym="CD-EQ")])
    assert _row(db, a)["exit_fill_price"] == 95 and _row(db, b)["exit_fill_price"] == 98


def test_split_exit_is_weighted_and_an_order_is_used_once(db):
    t = time.time()
    a = _closed(db, t - 500)
    _sold(db, "1", t - 3)
    _sold(db, "2", t - 2)
    main._match_exit_fills(db, [_book("1", 100, 40), _book("2", 113, 25)])
    assert _row(db, a)["exit_fill_price"] == 105.0
    b = _closed(db, t - 499)
    assert main._match_exit_fills(db, [_book("1", 100, 40), _book("2", 113, 25)]) == 0 and _row(db, b)["exit_fill_price"] is None


def test_old_database_gets_the_columns_and_the_export_hides_order_ids(db):
    for c in ("exit_order_id", "exit_fill_price", "exit_src"):
        db.execute(f"ALTER TABLE real_closed_trades DROP COLUMN {c}")
    main._init_real_closed_trades(db)
    assert "exit_src" in {r[1] for r in db.execute("PRAGMA table_info(real_closed_trades)")}
    import inspect
    assert '"exit_order_id"' in inspect.getsource(main.paper_archive_export)


def test_the_five_minute_reconcile_calls_it():
    import inspect
    assert "_match_exit_fills(conn, order_rows)" in inspect.getsource(main._reconcile_real_positions_core)
