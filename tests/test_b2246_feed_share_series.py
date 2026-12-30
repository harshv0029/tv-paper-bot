"""B-2246: the live price feed follows the ordinary share (-EQ), never a bond of the same company that Kotak lists first
(MOTHERSON-D1, 28 and 29-Dec-2026: price 0, every real buy refused as skipped_no_live_tick)."""
import datetime
import time
from unittest.mock import MagicMock

import pytest

import kotak_live_feed as feed
import main


def _row(name, trd, token):
    return {"pSymbolName": name, "pTrdSymbol": trd, "pSymbol": token}


def _resolve(rows, syms):
    client = MagicMock()
    client.search_scrip.return_value = rows
    return feed.resolve_tokens(client, syms)


@pytest.mark.parametrize("order", [1, -1])
def test_ordinary_share_wins_in_any_order(order):
    rows = [_row("MOTHERSON", "MOTHERSON-D1", "25510"), _row("MOTHERSON", "MOTHERSON-EQ", "4204"),
            _row("MOTHERSON", "MOTHERSON-BE", "9")][::order]
    assert _resolve(rows, ["MOTHERSON.NS"])["MOTHERSON.NS"] == ("nse_cm", "4204")


def test_trade_to_trade_share_beats_a_bond_and_a_lone_other_series_still_resolves():
    rows = [_row("ABC", "ABC-N1", "1"), _row("ABC", "ABC-BE", "2"), _row("XYZ", "XYZ-RR", "3")]
    out = _resolve(rows, ["ABC.NS", "XYZ.NS"])
    assert out["ABC.NS"] == ("nse_cm", "2") and out["XYZ.NS"] == ("nse_cm", "3")


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(feed, "_live_ticks", {
        "MOTHERSON.NS": {"ltp": 0.0, "trading_symbol": "MOTHERSON-D1"},
        "TCS.NS": {"ltp": 3000.0, "trading_symbol": "TCS-EQ"},
        "ABC.NS": {"ltp": 0.0, "trading_symbol": "ABC-EQ"}})
    monkeypatch.setattr(feed, "_feed_status", {
        "subscribed_symbols": ["MOTHERSON.NS", "TCS.NS", "ABC.NS", "NEW.NS", "^NSEI", "GC=F"],
        "started_at_utc": time.time() - 3600})


def test_feed_check_names_the_wrong_series_always_and_a_missing_price_only_in_market_hours(live):
    assert feed.feed_check(False)["wrong"] == {"MOTHERSON.NS": "wrong series MOTHERSON-D1"}
    r = feed.feed_check(True)
    assert r["ok"] is False and r["wrong_count"] == 3
    assert r["wrong"]["ABC.NS"] == r["wrong"]["NEW.NS"] == "no price" and "TCS.NS" not in r["wrong"]


@pytest.mark.parametrize("hm,expected", [((9, 10), False), ((11, 0), True), ((15, 30), False)])
def test_health_expects_prices_only_while_the_market_is_open(live, hm, expected):
    r = main._feed_check(datetime.datetime(2026, 12, 29, *hm))
    assert r["prices_expected"] is expected and r["wrong_count"] == (3 if expected else 1)


def test_health_waits_for_a_feed_that_just_started(live, monkeypatch):
    feed._feed_status["started_at_utc"] = time.time() - 60
    assert main._feed_check(datetime.datetime(2026, 12, 29, 11, 0))["prices_expected"] is False
