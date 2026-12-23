"""B-1820: an intraday (MIS) exit is checked against Kotak's order book, so a stop that filled while positions() lags
never gets a second order, and a lagging "flat" never drops a position the book shows open."""
import time

import pytest

import kotak_real_orders as kro
import main

T = "ABC-EQ"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "x.db"))
    main.init_db()
    st = {"book": [], "still": True, "sent": [], "raise": False}

    def read(method, *a, **k):
        if st["raise"]:
            raise RuntimeError("down")
        return {"data": st["book"]}
    monkeypatch.setattr(kro, "_kotak_read", read)
    ok = lambda *a, **k: {"ok": True, "cancelled": [], "remaining": []}  # noqa: E731
    monkeypatch.setattr(kro, "cancel_all_open_sells", ok)
    monkeypatch.setattr(kro, "cancel_all_open_buys", ok)
    sent = lambda side: lambda sym, qty, **k: st["sent"].append((side, qty)) or {"ok": True, "order_id": "1", "qty": qty, "fill_price": 10.0, "fill_price_confirmed": True}  # noqa: E731,E501
    monkeypatch.setattr(kro, "place_real_exit", sent("S"))
    monkeypatch.setattr(kro, "place_real_short_cover", sent("B"))
    monkeypatch.setattr(main, "_kotak_symbol_still_open", lambda *a, **k: st["still"])
    monkeypatch.setattr(main, "_kotak_symbol_still_open_short", lambda *a, **k: st["still"])
    monkeypatch.setattr(main, "_nse_closed_for_short_cover", lambda: False)
    monkeypatch.setattr(main, "_reconcile_real_qty_short", lambda c, r: r)
    c = main.get_db()
    c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, product) "
              "VALUES ('ABC.NS', ?, 5, 100, ?, 'd', 'MIS')", (T, time.time()))
    c.execute("INSERT INTO real_positions_short (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day) "
              "VALUES ('ABC.NS', ?, 5, 100, ?, 'd')", (T, time.time()))
    c.commit()
    yield c, st
    c.close()


def _o(side, qty, prod="MIS"):
    return {"trdSym": T, "trnsTp": side, "fldQty": qty, "prod": prod, "ordSt": "complete", "nOrdNo": side}


CASES = [("long", main._maybe_place_real_exit, "real_positions", "B", "S"),
         ("short", main._maybe_place_real_short_exit, "real_positions_short", "S", "B")]


@pytest.mark.parametrize("name,exit_fn,table,ent,ext", CASES)
@pytest.mark.parametrize("book,still,sent,row_left", [
    ("both5", True, [], 0),        # the stop filled, positions still show it open -> no second order
    ("entry5", True, [5], 0),      # normal exit
    ("entry5_exit2", True, [3], 0),  # part already filled -> only the rest
    ("entry5", False, [5], 0),     # positions lag the fresh entry -> exit still sent (was: row dropped, shares left bare)
    ("both5", False, [], 0),       # really closed
    ("cnc_only", True, [5], 0),    # a CNC order of the same stock proves nothing about the MIS position
    ("raise", True, [5], 0),       # book unreadable -> as before
])
def test_exit_against_the_order_book(env, name, exit_fn, table, ent, ext, book, still, sent, row_left):
    c, st = env
    st["still"], st["raise"] = still, book == "raise"
    st["book"] = {"both5": [_o(ent, 5), _o(ext, 5)], "entry5": [_o(ent, 5)], "entry5_exit2": [_o(ent, 5), _o(ext, 2)],
                  "cnc_only": [_o(ent, 5, "CNC"), _o(ext, 5, "CNC")]}.get(book, [])
    exit_fn(c, "ABC.NS", reason="t")
    assert st["sent"] == [(ext, q) for q in sent]
    assert c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == row_left


def test_cnc_exit_is_unchanged(env):
    c, st = env
    c.execute("UPDATE real_positions SET product = NULL")
    c.commit()
    st["book"] = [_o("B", 5, "CNC"), _o("S", 5, "CNC")]
    main._maybe_place_real_exit(c, "ABC.NS", reason="t")
    assert st["sent"] == [("S", 5)]


def test_untracked_fo_leg_already_sold_in_the_book_is_not_sold_again(env, monkeypatch):
    import kotak_real_fo_orders
    c, _ = env
    sent = []
    monkeypatch.setattr(kotak_real_fo_orders, "place_real_fo_exit", lambda *a, **k: sent.append(a) or {"ok": True, "order_id": "1"})
    monkeypatch.setattr(main, "_kotak_bot_buy_ts", lambda *a: time.time() - 600)
    monkeypatch.setattr(main, "_fo_segment_open", lambda *a, **k: True)
    pos = [{"exSeg": "nse_fo", "trdSym": "OPT", "flBuyQty": 75, "flSellQty": 0, "prod": "NRML"}]
    b = [dict(_o("B", 75), trdSym="OPT"), dict(_o("S", 75), trdSym="OPT")]
    out = main._untracked_fo_backcheck(c, pos, b)
    assert sent == [] and out[0]["heal"] == "skipped_book_flat"
    main._untracked_fo_backcheck(c, pos, b[:1])
    assert len(sent) == 1
