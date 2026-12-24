"""B-388 / B-366: the 5-level order book of the quotes the tape already reads is recorded per minute, and nothing trades on it."""
import datetime as dt
import json
import re

import main

REAL_CHAIN = main._fno_kotak_chain
NOW = dt.datetime(2026, 12, 24, 10, 0)


def _q(tok, bid=100.0, ask=100.5, two_sided=True):
    lv = lambda p, s: [{"price": str(p + s * 0.05 * i), "quantity": str(100 * (i + 1)), "orders": "3"} for i in range(5)]
    return {"exchange_token": tok, "ltp": "100.2", "last_volume": "5000", "per_change": "1.5", "open_int": "9000",
            "depth": {"buy": lv(bid, -1), "sell": lv(ask, 1) if two_sided else [{"price": "0", "quantity": "0"}] * 5}}


def test_book_is_best_prices_and_five_level_totals():
    assert main._fno_book(_q("1")) == [100.0, 100.5, 1500, 1500]
    assert main._fno_book(_q("1", two_sided=False)) is None
    assert main._fno_book({}) is None and main._fno_book(None) is None


def test_tape_row_carries_the_book_of_the_same_quotes(monkeypatch):
    exp = dt.date(2026, 12, 29)
    monkeypatch.setattr(main, "_FNO_BOOK", {"old": (0, [1, 2, 3, 4])})
    monkeypatch.setattr(main, "ist_now", lambda: NOW)
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: ([(exp, 25500.0, "CE", "1", 65), (exp, 25500.0, "PE", "2", 65)], None))
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (25510.0, 0.1))
    calls = []
    monkeypatch.setattr(main, "_fno_quotes_with_future", lambda u, t, s: calls.append(list(t)) or {"1": _q("1"), "2": _q("2", two_sided=False)})
    rows, err = REAL_CHAIN("NIFTY")
    assert err is None
    assert len(calls) == 1 and "old" not in main._FNO_BOOK and all("book" not in r for r in rows)
    p = main._fno_tape_payload({}, {}, {"NIFTY": (rows, 25500.0)}, None, NOW)
    assert [r[0] for r in p["rows"]["NIFTY"]] == [r["contract"] for r in rows]
    assert p["book"]["NIFTY"] == [[100.0, 100.5, 1500, 1500], None]
    json.dumps(p)


def test_no_book_no_key():
    assert "book" not in main._fno_tape_payload({}, {}, {}, None, NOW)


def test_record_only():
    src = open(main.__file__).read()
    assert len(re.findall(r"_FNO_BOOK\b", src)) == 6  # definition, writer, pruning, tape payload: no entry or exit reads it
