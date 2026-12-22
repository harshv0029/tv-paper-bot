"""B-2013: scripts/orderlog.py - counts, filters, IST times, masking, read-only."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import orderlog as ol  # noqa: E402

OID = "261207000123456"
ROWS = [
    {"id": 2, "ts": 1796601600.0, "symbol": "BEL.NS", "kotak_trading_symbol": "BEL-EQ", "leg": "sl", "event": "placed",
     "order_id": OID, "prev_state": "none", "new_state": "resting", "detail": f"reason: order {OID} ucc: AB12C placed"},
    {"id": 1, "ts": 1796540400.0, "symbol": "PNB.NS", "kotak_trading_symbol": "PNB-EQ", "leg": "entry",
     "event": "skipped_daily_cap", "order_id": None, "prev_state": None, "new_state": None,
     "detail": "reason: Daily Cap used; clientId=XY999, mobile: 9876543210"},
]


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "log.json"
    p.write_text(json.dumps({"count": 3, "events": ROWS + [dict(ROWS[0], id=9)]}))
    return str(p)


def test_counts_ist_dedupe_and_file_untouched(path, capsys):
    before = open(path).read()
    assert ol.main([path]) == 0
    out = capsys.readouterr().out
    assert out.startswith("2 events, 2026-12-06 12:30:00 to 2026-12-07 05:30:00 IST")  # the re-saved copy counts once
    assert "by event: skipped_daily_cap 1, placed 1" in out and "by symbol: PNB.NS 1, BEL.NS 1" in out
    assert "rows (" not in out and open(path).read() == before


def test_filters(path):
    rows = ol.load(path)
    names = lambda **k: [r["symbol"] for r in ol.pick(rows, **k)]  # noqa: E731
    assert names(symbol="bel") == names(symbol="BEL.NS") == names(symbol="BEL-EQ") == ["BEL.NS"]
    assert names(event="placed") == ["BEL.NS"] and names(event="skipped*") == ["PNB.NS"]
    assert names(day="2026-12-06") == ["PNB.NS"] and names(reason="daily cap") == ["PNB.NS"]
    assert names(symbol="BE") == names(event="place") == names(symbol="BEL", event="skipped*") == []


def test_ids_and_client_values_are_never_printed(path, capsys):
    assert ol.main([path, "--day", "2026-12-07", "--width", "500"]) == 0
    assert ol.main([path, "--day", "2026-12-06", "--width", "500"]) == 0
    out = capsys.readouterr().out
    assert "placed <id>" in out and "order <id>" in out and "<client>" in out
    assert not any(x in out for x in (OID, "AB12C", "XY999", "9876543210"))
    assert ol.mask("trigger 1234.55 qty 1500 on 2026-12-07") == "trigger 1234.55 qty 1500 on 2026-12-07"
    assert ol.mask("SENSEX26D0383100PE.NS") == "SENSEX26D0383100PE.NS"


def test_real_archive_never_shows_an_order_id():
    rows = ol.load(ol.DEFAULT)
    assert rows
    assert not any(str(r["order_id"]) in ol.line(r, 10 ** 6) for r in rows if r.get("order_id"))


def test_bad_file_is_an_error_not_a_crash(tmp_path, capsys):
    p = tmp_path / "x.json"
    p.write_text("{}")
    assert ol.main([str(p)]) == 2 and ol.main([str(tmp_path / "none.json")]) == 2
