"""B-1928 (user 2026-12-08 "Yes"): a hard news event counts for a stock only when it sits in that stock's own clause of
a multi-company headline. 08-Dec: the real BHARATFORG short was covered on Data Patterns' "upper circuit"."""
import news_signals as ns

H = "Data Patterns hits 10% upper circuit, Bharat Forge, BEML rally on Rs 15,000-crore fighter aircraft project win"


def test_other_company_event_is_not_this_stocks():
    assert ns.subject_text(H, "BHARATFORG.NS") == "Bharat Forge, BEML rally on Rs 15,000-crore fighter aircraft project win"
    assert ns.subject_text(H, "DATAPATTNS.NS") == "Data Patterns hits 10% upper circuit"


def test_shared_list_and_single_company_headlines_unchanged():
    t = "Bharat Forge and BEML hit upper circuit after defence order"
    assert ns.subject_text(t, "BHARATFORG.NS") == t
    t = "Bharat Forge Q2 results: future outlook strong, stock hits upper circuit"  # "future" lower-case: not a company
    assert ns.subject_text(t, "BHARATFORG.NS") == t
    assert ns.subject_text("Markets rally on RBI cut", "BHARATFORG.NS") == "Markets rally on RBI cut"


def test_company_name_drops_empty_parens():
    assert ns.company_name("DATAPATTNS.NS") == "Data Patterns"


def test_aggregate_reads_hard_events_from_the_subject_only(monkeypatch):
    items = [{"title": H, "ts": None, "source": "moneycontrol"}, {"title": H, "ts": None, "source": "economictimes"}]
    monkeypatch.setattr(ns, "_fetch", lambda url: "")
    monkeypatch.setattr(ns, "parse_rss", lambda xml, src: [dict(i) for i in items])
    monkeypatch.setattr(ns, "_cached", lambda key, loader: loader())
    bf = ns.aggregate(ns.stock_items("BHARATFORG.NS"), now=1.0)
    assert bf["hard_pos"] == [] and not ns.confirmation(bf, "short")["actionable"]  # no news exit of the short
    dp = ns.aggregate(ns.stock_items("DATAPATTNS.NS"), now=1.0)
    assert [h[0] for h in dp["hard_pos"]] == ["upper circuit", "upper circuit"]
    assert ns.confirmation(dp, "short")["actionable"]
