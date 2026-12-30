"""B-2260: View 4 follows Kotak's tax report: no lot left open that Kotak shows closed, no weekend fills, and an older
copy of the fill ledger never replaces a fuller row. Run: pytest tests/test_b2260_kotak_truth.py"""
import datetime as dt
import json
import sqlite3
from pathlib import Path

import main
import roc_kpis

NOTE = json.loads(Path(__file__).resolve().parents[1].joinpath("docs", "kotak_contract_note_fills.json").read_text())


def _r(day, sym, bq, ba, sq, sa, prod="MIS"):
    return {"day": day, "trdsym": sym, "prod": prod, "source": "kotak_positions", "seg": "nse_cm", "buy_qty": bq,
            "buy_amt": ba, "sell_qty": sq, "sell_amt": sa, "updated_at": 1.0}


def test_the_three_half_captured_trades_close_at_kotaks_prices():
    live = [_r("2026-12-01", "TMPV-EQ", 0, 0, 3, 810.6), _r("2026-12-02", "PAYTM-EQ", 1, 1750.8, 0, 0),
            _r("2026-12-07", "KALYANKJIL-EQ", 5, 3468.5, 6, 4233.9),
            _r("2026-12-05", "GAIL-EQ", 0, 0, 9, 1641.87, "CNC")]
    closed, open_lots, _ = roc_kpis.match_round_trips(roc_kpis.merge_contract_note_fills(live, NOTE))
    assert not [o for o in open_lots if o["symbol"] in ("TMPV-EQ", "PAYTM-EQ", "KALYANKJIL-EQ")]
    g = {t["symbol"]: t["gross_pnl_inr"] for t in closed if t["exit_day"] in ("2026-12-01", "2026-12-02", "2026-12-07")}
    assert (g["PAYTM-EQ"], g["TMPV-EQ"]) == (-14.1, -5.1)
    assert [t["gross_pnl_inr"] for t in closed if t["symbol"] == "KALYANKJIL-EQ" and t["exit_day"] == "2026-12-07"] == [71.7]
    assert not [t for t in closed if t["exit_day"] in ("2026-12-05", "2026-12-06")]


def test_an_older_remote_row_does_not_replace_a_fuller_local_row(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    cols = list(_r("", "", 0, 0, 0, 0))
    conn.execute(f"CREATE TABLE kotak_fill_ledger ({','.join(cols)}, PRIMARY KEY(day, trdsym, prod, source))")
    full, old = _r("2026-12-02", "PAYTM-EQ", 1, 1750.8, 1, 1736.7), _r("2026-12-02", "PAYTM-EQ", 1, 1750.8, 0, 0)
    ins = f"INSERT INTO kotak_fill_ledger ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})"
    conn.execute(ins, tuple(full.values()))
    main._generic_merge_log_table(conn, "kotak_fill_ledger", [old], set(cols))
    assert [r["sell_qty"] for r in conn.execute("SELECT * FROM kotak_fill_ledger")] == [1]
    conn.execute("UPDATE kotak_fill_ledger SET sell_qty = 0, sell_amt = 0")
    main._generic_merge_log_table(conn, "kotak_fill_ledger", [full], set(cols))
    assert [r["sell_qty"] for r in conn.execute("SELECT * FROM kotak_fill_ledger")] == [1]


def test_no_fills_are_stored_on_a_weekend(monkeypatch):
    monkeypatch.setattr(main, "get_db", lambda: (_ for _ in ()).throw(AssertionError("must not write")))
    row = {"trdSym": "GAIL-EQ", "prod": "CNC", "exSeg": "nse_cm", "flSellQty": "9", "sellAmt": "1641.87"}
    assert main._capture_kotak_fill_ledger([row], dt.datetime(2026, 12, 5, 11, 0)) == 0
