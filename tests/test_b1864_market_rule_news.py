"""B-1864 (user 2026-12-03): NSE's revised closing auction from 07-Dec-2026 never reached Claude through View 5. View 5
now looks for exchange/regulator rule changes, keeps 45 days, and /market-rule-news flags each one not yet reviewed."""
import json
import time
from unittest.mock import patch

import main
import news_signals

CAS = "NSE Revises Closing Auction Session and F&O Trading Hours from December 7 - Markets Today"


def test_rule_topics_catch_the_cas_headline():
    assert "session_timings" in news_signals.rule_topics(CAS)
    assert news_signals.rule_topics("SEBI revises lot size for index derivatives, effective January")
    assert "charges" in news_signals.rule_topics("STT on F&O hiked: what changes for traders from April 1")
    assert "holidays" in news_signals.rule_topics("NSE announces special trading session on Saturday, mock trading")


def test_rule_topics_ignore_ordinary_market_news():
    for t in ("Sensex, Nifty end lower for third day as bank stocks drag ahead of RBI policy",
              "Razorpay files updated DRHP with SEBI for IPO; plans Rs 2,700 crore fresh issue",
              "Infosys shares jump 4% after order win"):
        assert news_signals.rule_topics(t) == []


def _rss(items):
    body = "".join(f"<item><title>{t.replace('&', '&amp;')}</title><pubDate>{p}</pubDate><link>https://x/{i}</link></item>"
                   for i, (t, p) in enumerate(items))
    return f"<rss><channel>{body}</channel></rss>"


def test_rule_items_keep_45_days_and_dedupe():
    now = time.time()
    fresh = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(now - 26 * 86400))
    old = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(now - 60 * 86400))
    xml = _rss([(CAS, fresh), (CAS.replace(" - Markets Today", " - Mint"), fresh),
                ("SEBI changes expiry day for weekly options from September", old),
                ("Nifty ends flat", fresh)])
    news_signals._cache.pop("rules", None)
    news_signals._cache.pop("market", None)
    with patch.object(news_signals, "_fetch", return_value=xml):
        items = news_signals.rule_items(now=now)
    news_signals._cache.pop("rules", None)
    news_signals._cache.pop("market", None)
    assert [i["title"] for i in items] == [CAS]  # 26 days old kept, 60 days dropped, publisher copy deduped
    assert items[0]["age_d"] == 26.0


def test_endpoint_flags_unreviewed_items(tmp_path, monkeypatch):
    item = {"title": CAS, "key": news_signals.rule_key(CAS), "ts": time.time() - 3600, "age_d": 0.0,
            "source": "x", "link": "", "topics": ["session_timings"]}
    other = dict(item, title="SEBI revises lot size, effective January", key="sebi revises lot size effective january")
    seen = tmp_path / "seen.json"
    seen.write_text(json.dumps({"seen": [{"key": item["key"], "item": "B-1862"}]}))
    monkeypatch.setattr(main, "MARKET_RULE_SEEN_FILE", str(seen))
    with patch.object(news_signals, "rule_items", return_value=[dict(item), dict(other)]):
        d = main.market_rule_news_view()
    assert d["new_count"] == 1
    assert [i["new"] for i in d["items"]] == [False, True]
    assert d["items"][0]["ts_ist"]
