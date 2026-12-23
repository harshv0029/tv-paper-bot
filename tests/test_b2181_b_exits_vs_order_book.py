"""B-2181: swing-short, straddle and kill-switch exits are checked against Kotak's order book like the other engines, so a
stop that filled while positions() lags never gets a second order."""
import time

import pytest

import kotak_real_orders as kro
import main

T = "ABC-EQ"
TODAY = main.ist_now().strftime("%Y-%m-%d")


def _o(side, qty, prod="NRML", **k):
    return {"trdSym": T, "trnsTp": side, "fldQty": qty, "prod": prod, "ordSt": "complete", "nOrdNo": side, **k}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "x.db"))
    main.init_db()
    st = {"book": [], "still": True, "sent": [], "cancel": {"ok": True, "cancelled": ["9"], "remaining": []}, "cover_ok": True}

    def read(method, *a, **k):
        if st["book"] is None:
            raise RuntimeError("down")
        return {"data": st["book"]}
    monkeypatch.setattr(kro, "_kotak_read", read)
    monkeypatch.setattr(kro, "cancel_all_open_buys", lambda sym, exit_qty=0, product=None: st["cancel"] if product == "NRML" else {"ok": False})
    monkeypatch.setattr(kro, "cancel_all_open_sells", lambda *a, **k: st["cancel"])
    monkeypatch.setattr(kro, "place_real_exit", lambda s, q, **k: st["sent"].append(("S", q)) or {"ok": True, "order_id": "1", "qty": q, "fill_price": 10.0, "fill_price_confirmed": True})
    monkeypatch.setattr(kro, "place_real_short_cover", lambda s, q, **k: st["sent"].append(("B", q)) or (
        {"ok": True, "order_id": "1", "qty": q, "fill_price": 10.0, "fill_price_confirmed": True} if st["cover_ok"] else {"ok": False, "detail": "no"}))
    monkeypatch.setattr(main, "_kotak_symbol_still_open", lambda *a, **k: st["still"])
    monkeypatch.setattr(main, "_kotak_symbol_still_open_short", lambda *a, **k: st["still"])
    monkeypatch.setattr(main, "_real_swing_exit_session_open", lambda ts=None: True)
    c = main.get_db()
    yield c, st
    c.close()


def _short(c, day, qty=5):
    c.execute("INSERT INTO real_positions_swing_short (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss, sl_order_id, sl_trigger_price) "
              "VALUES ('ABC.NS', ?, ?, 100, ?, ?, 105, '9', 105)", (T, qty, time.time(), day))
    c.commit()


def _left(c, t="real_positions_swing_short"):
    return c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]


@pytest.mark.parametrize("day,book,still,sent,left", [
    ("2026-01-01", [], True, [5], 0),                              # carried in, nothing bought back: normal cover
    ("2026-01-01", [_o("B", 5)], True, [], 0),                     # its stop filled just now, positions lag: no second BUY
    ("2026-01-01", [_o("B", 2)], True, [3], 0),                    # part bought back: only the rest
    ("2026-01-01", [_o("B", 5, "CNC")], True, [5], 0),             # a delivery buy of the same stock is not a cover
    ("2026-01-01", [_o("B", 5, None)], True, [5], 0),              # product unknown: proves nothing, as before
    ("2026-01-01", None, True, [5], 0),                            # book unreadable after a confirmed cancel: as before
    ("2026-01-01", [], False, [], 0),                              # Kotak says flat, nothing entered today: row cleared
    (TODAY, [_o("S", 5)], False, [5], 0),                          # positions lag today's entry: still covered (was: row dropped)
    (TODAY, [_o("S", 5), _o("B", 5)], True, [], 0),
])
def test_swing_short_cover(env, day, book, still, sent, left):
    c, st = env
    _short(c, day)
    st["book"], st["still"] = book, still
    main._maybe_place_real_swing_short_exit(c, "ABC.NS", reason="t")
    assert st["sent"] == [("B", q) for q in sent] and _left(c) == left


def test_swing_short_no_cover_while_a_buy_is_still_live_and_stop_is_healed(env):
    c, st = env
    _short(c, "2026-01-01")
    st["cancel"] = {"ok": False, "cancelled": ["9"], "remaining": ["8"], "detail": "open buy order(s) still live after cancel"}
    main._maybe_place_real_swing_short_exit(c, "ABC.NS", reason="t")
    r = c.execute("SELECT * FROM real_positions_swing_short").fetchone()
    assert st["sent"] == [] and r["sl_order_id"] is None  # the 5-min heal places a new stop
    assert c.execute("SELECT COUNT(*) FROM real_order_events WHERE event = 'cover_deferred'").fetchone()[0] == 1


def test_swing_short_failed_cover_lets_the_stop_come_back_at_once(env):
    c, st = env
    _short(c, "2026-01-01")
    kro.note_exit_in_flight(T, "B", 5, cancel_mark=True)
    st["cover_ok"] = False
    main._maybe_place_real_swing_short_exit(c, "ABC.NS", reason="t")
    assert _left(c) == 1 and kro._exit_in_flight(T, "B") is None


def _long(c, product="MIS"):
    c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, product) VALUES ('ABC.NS', ?, 5, 100, ?, ?, ?)",
              (T, time.time(), TODAY, product))
    c.commit()


@pytest.mark.parametrize("product,book,still,sent", [
    ("MIS", [_o("B", 5, "MIS")], True, [5]), ("MIS", [_o("B", 5, "MIS"), _o("S", 5, "MIS")], True, []),
    ("MIS", [_o("B", 5, "MIS"), _o("S", 2, "MIS")], True, [3]), ("MIS", [_o("B", 5, "MIS")], False, [5]),
    ("MIS", None, True, [5]), ("MIS", None, False, []), ("CNC", [_o("B", 5, "CNC"), _o("S", 5, "CNC")], True, [5])])
def test_kill_switch_long(env, product, book, still, sent):
    c, st = env
    _long(c, product)
    st["book"], st["still"] = book, still
    main._force_close_all_positions(c, "test")
    assert st["sent"] == [("S", q) for q in sent] and _left(c, "real_positions") == 0


def test_kill_switch_also_closes_swing_shorts(env):
    c, st = env
    _short(c, "2026-01-01")
    main._force_close_all_positions(c, "test")
    assert st["sent"] == [("B", 5)] and _left(c) == 0


def test_straddle_legs_use_the_checked_option_exit(env, monkeypatch):
    import kotak_real_fo_orders as kfo
    c, st = env
    for r in ("CE", "PE"):
        c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, instrument_token, day, kotak_trading_symbol, exchange_segment, qty, "
                  "entry_price, opened_at) VALUES (?, 'NIFTY', 'long_straddle', '1', 'd', ?, 'nse_fo', 75, 100, ?)",
                  (f"NIFTY:STRADDLE-{r}", f"NIFTY{r}", time.time() - 600))
    c.commit()
    # the CE leg was already sold in the book while positions lag; the PE leg is open
    monkeypatch.setattr(kfo, "fetch_kotak_option_state", lambda sym: {
        "ok": True, "live_sls": [], "net_qty": 0 if sym == "NIFTYCE" else 75, "book_net": 0 if sym == "NIFTYCE" else 75, "book_buy": 75})
    monkeypatch.setattr(main, "_cancel_live_option_sls", lambda *a, **k: [])
    sent = []
    monkeypatch.setattr(kfo, "place_real_fo_exit", lambda sym, seg, q: sent.append((sym, q)) or {"ok": True, "order_id": "1"})
    main._close_real_straddle_legs(c, "NIFTY", "straddle paper exit: eod_squareoff")
    assert sent == [("NIFTYPE", 75)] and _left(c, "real_fo_positions") == 0
