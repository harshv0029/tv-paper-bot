"""B-1672: an open intraday (MIS) leg counts as its margin plus profit in the account value. B-1918: the rule-change list
answers from the last read copy while the feeds are read again behind it."""
import threading
import time

import pytest

import main
import news_signals as ns


@pytest.fixture
def cap(monkeypatch):
    monkeypatch.setitem(main._real_capital_cache, "value", 8000.0)
    monkeypatch.setattr(main, "_real_fund_flows", lambda: {"deposits_inr": 10000.0, "payouts_inr": 0.0,
                                                           "net_deposited_inr": 10000.0, "last_date": "2026-12-01"})
    return lambda raw: monkeypatch.setitem(main._real_capital_cache, "raw", raw)


LONG = {"entry_price": 100, "qty": 100, "current_price": 101, "category": "buy", "side": "long"}      # Rs10,000 bought, Rs2,000 margin
SHORT = {"entry_price": 100, "qty": 100, "current_price": 101, "category": "short_sell", "side": "short"}


def test_mis_leg_is_margin_plus_open_profit(cap):
    cap({"Net": "8000", "MrgnVarMisPrsnt": "1500", "MrgnScrpBsktMisPrsnt": "500", "MrgnScrpBsktCncPrsnt": "4932.6"})
    assert main._capital_split([LONG])["gain_vs_deposits_inr"] == 100   # was 8,100
    assert main._capital_split([SHORT])["gain_vs_deposits_inr"] == -100
    c = main._capital_split([dict(LONG, category="swing")])
    assert c["market_value_inr"] == 10100 and c["mis_margin_inr"] is None  # delivery keeps its full value


def test_margin_not_in_kotaks_answer_is_flagged(cap):
    cap({"Net": "8000", "MrgnVarMisPrsnt": "0"})
    c = main._capital_split([LONG])
    assert c["market_value_inr"] == 10100 and c["gain_unverified"] is True and c["mis_margin_inr"] is None


def test_rule_list_does_not_wait_for_the_feeds(monkeypatch):
    gate, item = threading.Event(), {"title": "NSE revises lot size", "ts": time.time(), "source": "x", "link": "l"}
    monkeypatch.setattr(ns, "_cache", {"rules": (time.time() - 5000, [item]), "market": (time.time() - 5000, [])})
    monkeypatch.setattr(ns, "_warming", set())
    calls = []
    monkeypatch.setattr(ns, "_fetch", lambda url: calls.append(url) or gate.wait(5) and "" or "")
    t = time.time()
    a, b = ns.rule_items(stale_ok=True), ns.rule_items(stale_ok=True)
    assert time.time() - t < 1 and len(a) == len(b) == 1
    assert ns._warming == {"rules"}  # one background read, not two
    gate.set()
    for _ in range(100):
        if not ns._warming:
            break
        time.sleep(0.05)
    assert not ns._warming and time.time() - ns._cache["rules"][0] < 60 and calls


def test_first_read_still_waits(monkeypatch):
    monkeypatch.setattr(ns, "_cache", {})
    monkeypatch.setattr(ns, "_fetch", lambda url: "")
    assert ns.rule_items(stale_ok=True) == []
