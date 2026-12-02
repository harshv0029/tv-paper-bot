"""B-1828 (2026-12-02 IST): "Indigo Paints" buyback news opened INDIGO.NS (InterGlobe Aviation) because the bare
ticker "indigo" matched as a whole word. A ticker-only match no longer counts when the headline names another listed
company whose name contains that ticker word."""
import news_signals as ns


def test_other_company_name_with_ticker_word_is_rejected():
    assert not ns.is_relevant("Indigo Paints board approves share buyback", "INDIGO.NS")
    assert ns.is_relevant("Indigo Paints board approves share buyback", "INDIGOPNTS.NS", "Indigo Paints")


def test_plain_ticker_and_own_name_still_match():
    assert ns.is_relevant("IndiGo shares jump as traffic rises", "INDIGO.NS")
    assert ns.is_relevant("InterGlobe Aviation Q2 profit rises", "INDIGO.NS", "InterGlobe Aviation")
    assert ns.is_relevant("Indigo Paints and InterGlobe Aviation in focus", "INDIGO.NS", "InterGlobe Aviation")


def test_short_ticker_and_unrelated_title():
    assert not ns.is_relevant("Markets fall", "INDIGO.NS")
