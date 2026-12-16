"""B-2026 (user 2026-12-16): the held check nets Kotak live per product at the moment of entry (CNC vs CNC, MIS vs MIS).
MAHABANK 16-Dec: 2 swing (CNC) shares held, intraday MIS buy at 09:22 was skipped; it must fire."""
import sqlite3
import sys
import types

import pytest

import main


def _db():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE real_positions (symbol TEXT PRIMARY KEY, product TEXT)")
    for t in ("real_positions_short", "real_positions_swing", "real_positions_swing_short"):
        c.execute(f"CREATE TABLE {t} (symbol TEXT PRIMARY KEY)")
    return c


@pytest.fixture
def kotak(monkeypatch):
    st = {"pos": [], "hold": [], "fail": False}
    m = types.ModuleType("kotak_neo")

    def positions():
        if st["fail"]:
            raise RuntimeError("down")
        return {"data": st["pos"]}
    m.positions = positions
    m.holdings = lambda: {"data": st["hold"]}
    monkeypatch.setitem(sys.modules, "kotak_neo", m)
    return st


def _pos(prod, buy, sell, seg="nse_cm", sym="MAHABANK-EQ"):
    return {"trdSym": sym, "exSeg": seg, "prod": prod, "flBuyQty": str(buy), "flSellQty": str(sell)}


HOLD = {"exchangeSegment": "nse_cm", "symbol": "MAHABANK", "series": "EQ", "quantity": 2}


def test_mis_buy_fires_while_cnc_holding_is_held(kotak):
    c = _db()
    c.execute("INSERT INTO real_positions_swing VALUES ('MAHABANK.NS')")
    kotak["hold"] = [HOLD]
    assert main._symbol_held_for_product(c, "MAHABANK.NS", "MAHABANK-EQ", "MIS") is None
    assert "CNC net qty 2" in main._symbol_held_for_product(c, "MAHABANK.NS", "MAHABANK-EQ", "CNC")


def test_cnc_holding_sold_today_nets_to_zero(kotak):
    kotak["hold"] = [HOLD]
    kotak["pos"] = [_pos("CNC", 0, 2)]
    assert main._kotak_product_net_qty("MAHABANK-EQ", "CNC") == 0
    assert main._symbol_held_for_product(_db(), "MAHABANK.NS", "MAHABANK-EQ", "CNC") is None


def test_open_mis_blocks_mis_only(kotak):
    kotak["pos"] = [_pos("MIS", 5, 0), _pos("NRML", 50, 0, seg="nse_fo")]
    assert "MIS net qty 5" in main._symbol_held_for_product(_db(), "MAHABANK.NS", "MAHABANK-EQ", "MIS")
    assert main._symbol_held_for_product(_db(), "MAHABANK.NS", "MAHABANK-EQ", "CNC") is None  # F&O never counts


def test_same_product_app_row_still_blocks(kotak):
    c = _db()
    c.execute("INSERT INTO real_positions VALUES ('MAHABANK.NS', 'MIS')")
    assert main._symbol_held_for_product(c, "MAHABANK.NS", "MAHABANK-EQ", "MIS") == "real_positions"
    assert main._symbol_held_for_product(c, "MAHABANK.NS", "MAHABANK-EQ", "CNC") is None


def test_kotak_read_failure_falls_back_to_any_table(kotak):
    c = _db()
    c.execute("INSERT INTO real_positions_swing VALUES ('MAHABANK.NS')")
    kotak["fail"] = True
    assert main._symbol_held_for_product(c, "MAHABANK.NS", "MAHABANK-EQ", "MIS") == "real_positions_swing"
    assert main._symbol_held_for_product(c, "MAHABANK.NS", None, "MIS") == "real_positions_swing"
