"""B-1817 (2026-12-02 11:38 and 12:28 IST, SENSEX 82800 PE View 6 legs): a paper exit inside the 120 s fresh-entry
window re-sold a leg Kotak had already sold (SL fill / first exit); Kotak RMS rejected both SELLs for margin, else each
would have opened a naked short option. Kotak's order book now confirms a flat leg, so nothing is re-sold."""
import os
import tempfile
import time
from contextlib import closing

import pytest

import kotak_neo
import kotak_real_fo_orders as kfo
import main
import nse_fo_chain

SYM = "SENSEX26D0382800PE"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    fd, p = tempfile.mkstemp(suffix=".db"); os.close(fd)
    main.DB_PATH = p; main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **kw: None)
    monkeypatch.setattr(main, "_cancel_live_option_sls", lambda *a, **k: [])
    sent = []
    monkeypatch.setattr(kfo, "place_real_fo_exit", lambda s, seg, q: sent.append(q) or {"ok": True, "order_id": "X"})
    yield sent


def _leg(conn, opened_ago=30):
    conn.execute(
        "INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, instrument_token, "
        "exchange_segment, expiry, strike, lot_size, qty, entry_price, entry_order_id, opened_at, day, "
        "sl_order_id, sl_trigger_price, peak_price) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("V6:SENSEX 82800 PE", "SENSEX", "single_leg_v6:x", SYM, "9", "bse_fo", "2099-12-03", 82800, 20, 20, 155.35,
         "E1", time.time() - opened_ago, "2026-12-02", None, None, 155.35))
    conn.commit()
    return conn.execute("SELECT * FROM real_fo_positions").fetchone()


def _rows():
    with closing(main.get_db()) as c:
        return c.execute("SELECT COUNT(*) FROM real_fo_positions").fetchone()[0]


def test_fresh_leg_already_sold_is_not_resold(monkeypatch, _env):
    monkeypatch.setattr(kfo, "fetch_kotak_option_state", lambda s: {
        "ok": True, "net_qty": 0, "live_sls": [], "book_buy": 20, "book_net": 0})
    with closing(main.get_db()) as c:
        assert main._close_real_fo_option_leg(c, _leg(c), "View 6 paper exit trailing_sl")
        c.commit()
    assert _env == [] and _rows() == 0


def test_positions_lag_but_book_shows_holding_sells_book_qty(monkeypatch, _env):
    monkeypatch.setattr(kfo, "fetch_kotak_option_state", lambda s: {
        "ok": True, "net_qty": 0, "live_sls": [], "book_buy": 20, "book_net": 20})
    with closing(main.get_db()) as c:
        main._close_real_fo_option_leg(c, _leg(c), "exit")
    assert _env == [20]


def test_pending_exit_counts_so_no_second_sell(monkeypatch, _env):
    rows = [{"trdSym": SYM, "trnsTp": "B", "fldQty": "20", "qty": "20", "prcTp": "L", "ordSt": "complete", "nOrdNo": "1"},
            {"trdSym": SYM, "trnsTp": "S", "fldQty": "0", "qty": "20", "prcTp": "L", "ordSt": "open", "nOrdNo": "2"}]

    class C:
        def positions(self):
            return {"data": [{"trdSym": SYM, "flBuyQty": "0", "flSellQty": "0"}]}

        def order_report(self):
            return {"data": rows}
    monkeypatch.setattr(kotak_neo, "login", lambda: C())
    st = kfo.fetch_kotak_option_state(SYM)
    assert st["book_buy"] == 20 and st["book_net"] == 0
    monkeypatch.setattr(kfo, "fetch_kotak_option_state", lambda s: st)
    with closing(main.get_db()) as c:
        main._close_real_fo_option_leg(c, _leg(c), "second exit path")
    assert _env == []


def test_sync_closes_fresh_leg_stopped_out(monkeypatch, _env):
    monkeypatch.setattr(kfo, "fetch_kotak_option_state", lambda s: {
        "ok": True, "net_qty": 0, "live_sls": [], "book_buy": 20, "book_net": 0})
    monkeypatch.setattr(nse_fo_chain, "must_force_close_before_expiry", lambda u, e: False)
    with closing(main.get_db()) as c:
        _leg(c)
        assert main._sync_real_fo_option_sl(c, "V6:SENSEX 82800 PE", reason="t") != "fresh_entry_awaiting_position"
    assert _rows() == 0 and _env == []


def test_fresh_entry_not_yet_visible_still_waits(monkeypatch, _env):
    monkeypatch.setattr(kfo, "fetch_kotak_option_state", lambda s: {
        "ok": True, "net_qty": 0, "live_sls": [], "book_buy": 0, "book_net": 0})
    with closing(main.get_db()) as c:
        _leg(c)
        assert main._sync_real_fo_option_sl(c, "V6:SENSEX 82800 PE", reason="t") == "fresh_entry_awaiting_position"
    assert _rows() == 1
