"""B-2112 (user 2026-12-22 "Yes"): a stock's short name inside ANOTHER company's name is not a headline about the stock.
22-Dec: BANKINDIA was shorted on Bank of Maharashtra's fraud news because its stored short name was "Bank of"."""
import pytest
import news_signals as ns


def rel(title, sym):
    return ns.is_relevant(title, sym, ns.company_name(sym))


@pytest.mark.parametrize("title,sym", [
    ("Bank of Maharashtra shares fall 4% after Rs 200-crore fraud report", "BANKINDIA.NS"),
    ("Bank of Baroda Q3 profit rises", "BANKINDIA.NS"),
    ("Bank of China cuts rates", "BANKINDIA.NS"),
    ("State Bank of India shares hit record high", "BANKINDIA.NS"),
    ("Reserve Bank of India fines lender", "BANKINDIA.NS"),
    ("State Bank of Pakistan holds rate", "SBIN.NS"),
    ("Adani Energy bags Rs 5,000-crore order", "ADANIENT.NS"),
    ("Aditya Birla Capital shares jump", "BIRLACORPN.NS"),
    ("Reliance Power shares crash", "RELIANCE.NS"),
    ("NTPC Green shares surge on order win", "NTPC.NS"),
    ("ITC Hotels shares slide", "ITC.NS"),
    ("Siemens Energy wins order", "SIEMENS.NS"),
    ("South Indian Bank Q3 profit up", "INDIANB.NS"),
    ("Oil prices jump, shares of refiners fall", "OIL.NS"),
    ("Indian Oil shares gain", "OIL.NS"),
    ("Coal output rises 6%", "COALINDIA.NS"),
])
def test_other_company_is_rejected(title, sym):
    assert not rel(title, sym)


@pytest.mark.parametrize("title,sym", [
    ("Bank of India shares slip on fraud report", "BANKINDIA.NS"),
    ("Bank of Maharashtra shares fall 4% after fraud report", "MAHABANK.NS"),
    ("State Bank of India shares hit record high", "SBIN.NS"),
    ("Bank of Maharashtra, Bank of India shares fall", "BANKINDIA.NS"),
    ("Adani Enterprises shares rise", "ADANIENT.NS"),
    ("Adani Energy and Adani Enterprises shares rise", "ADANIENT.NS"),
    ("Reliance Industries Q3 profit up", "RELIANCE.NS"),
    ("Reliance shares hit record", "RELIANCE.NS"),
    ("NTPC shares gain", "NTPC.NS"),
    ("Mahindra & Mahindra sales jump", "M&M.NS"),
    ("Oil India shares gain", "OIL.NS"),
    ("OIL stock up 3%", "OIL.NS"),
    ("Coal India output rises 6%", "COALINDIA.NS"),
    ("Solar Industries wins defence order", "SOLARINDS.NS"),
    ("Steel Authority of India Q3 loss", "SAIL.NS"),
    ("Tata Motors sales rise", "TMCV.NS"),
])
def test_own_headline_still_counts(title, sym):
    assert rel(title, sym)


def test_every_listed_company_matches_its_own_full_name_only_for_itself():
    ns.company_name("_")
    bad = [s for s, raw in ns._names_cache.items()
           if len(ns.company_name(s) or "") >= 3 and ns._full_name(ns._names_cache[s]).lower().find((ns.company_name(s) or "").lower()) >= 0
           and not rel(ns._full_name(raw) + " shares rise", s)]
    assert bad == []


def test_hard_event_of_the_longer_name_stays_out_of_this_stocks_clause():
    t = "Adani Energy hits upper circuit; Adani Enterprises shares flat"
    assert ns.subject_text(t, "ADANIENT.NS") == "Adani Enterprises shares flat"
    t = "State Bank of India fraud case widens; Bank of India shares flat"
    assert ns.subject_text(t, "BANKINDIA.NS") == "Bank of India shares flat"
