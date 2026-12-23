"""B-2040: adoption takes the NEWEST completed entry order, not the first one in Kotak's order book."""
import itertools
from unittest.mock import patch

import pytest

import main


def _o(oid, side, at, px, qty=7, bot=True, prod="MIS"):
    return {"trdSym": "CGPOWER-EQ", "trnsTp": side, "prcTp": "MKT", "ordSt": "complete", "nOrdNo": oid, "prod": prod,
            "avgPrc": str(px), "fldQty": qty, "qty": qty, "ordDtTm": f"17-Dec-2026 {at}",
            "algId": "99999" if bot else "NA", "ordSrc": "ADMINCPPAPI_NEOTRADEAPI" if bot else "ADMINCPPAPI_MOB"}


def _adopt(monkeypatch, tmp_path, book, short=True, n=[0]):
    n[0] += 1
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / f"a{n[0]}.db"))
    main.init_db()
    b, s = (9, 16) if short else (16, 9)
    pos = {"exSeg": "nse_cm", "trdSym": "CGPOWER-EQ", "flBuyQty": b, "flSellQty": s, "buyAmt": b * 830.0,
           "sellAmt": s * 816.0, "prod": "MIS"}
    import kotak_real_orders as kro
    for m in ("place_real_stop_loss", "place_real_short_stop_loss", "ensure_resting_sl", "place_real_target"):
        monkeypatch.setattr(kro, m, lambda *a, **k: {"ok": False, "detail": "test"})
    monkeypatch.setattr(main, "_maybe_place_real_short_exit", lambda *a, **k: None)
    monkeypatch.setattr(main, "_maybe_place_real_exit", lambda *a, **k: None)
    with patch("kotak_neo.positions", return_value={"data": [pos]}), patch("kotak_neo.holdings", return_value={"data": []}), \
         patch("kotak_neo.limits", return_value={"Net": "1000"}), patch("kotak_neo.order_report", return_value={"data": book}), \
         patch("kotak_neo.login", side_effect=RuntimeError("test")):
        r = main._reconcile_real_positions_core(adopt="*")
    a = [x for x in r["adopted"] if x["kotak_trading_symbol"] == "CGPOWER-EQ"]
    assert len(a) == 1
    c = main.get_db()
    row = c.execute(f"SELECT entry_order_id, entry_price FROM {'real_positions_short' if short else 'real_positions'}").fetchone()
    c.close()
    return row["entry_order_id"], row["entry_price"]


@pytest.mark.parametrize("short", [True, False])
def test_re_entry_is_adopted_with_its_own_order_and_price_in_any_book_order(monkeypatch, tmp_path, short):
    ent, ext = ("S", "B") if short else ("B", "S")
    book = [_o("1", ent, "09:22:10", 814.20, 9), _o("2", ext, "09:46:00", 830.60, 9), _o("3", ent, "09:57:05", 819.03)]
    for perm in itertools.permutations(book):
        assert _adopt(monkeypatch, tmp_path, list(perm), short) == ("3", 819.03)


def test_app_order_still_preferred_over_a_newer_manual_one_and_manual_only_uses_the_newest(monkeypatch, tmp_path):
    assert _adopt(monkeypatch, tmp_path, [_o("m", "S", "10:30:00", 820.0, bot=False), _o("3", "S", "09:57:05", 819.03)])[0] == "3"
    assert _adopt(monkeypatch, tmp_path, [_o("m1", "S", "09:20:00", 810.0, bot=False),
                                          _o("m2", "S", "10:30:00", 820.0, bot=False)])[0] == "m2"


def test_unreadable_time_keeps_the_first_order(monkeypatch, tmp_path):
    book = [dict(_o("1", "S", "x", 814.2), ordDtTm=None), dict(_o("2", "S", "x", 819.0), ordDtTm="?")]
    assert _adopt(monkeypatch, tmp_path, book)[0] == "1"
    assert main._kotak_order_ts({"ordDtTm": "17-Dec-2026 09:57:05"}) == 1797481625.0
