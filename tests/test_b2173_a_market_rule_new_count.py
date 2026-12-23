"""B-1864: /market-rule-news counts and lists every unreviewed item, not only those inside the first `limit`."""
import json
import time

import main
import news_signals


def _items(n):
    return [{"title": f"SEBI rule {i}", "key": f"sebi rule {i}", "ts": time.time() - i * 60, "age_d": 0.0, "source": "x",
             "link": "", "topics": ["charges"]} for i in range(n)]


def test_new_count_is_not_capped_by_the_limit(monkeypatch, tmp_path):
    f = tmp_path / "seen.json"
    f.write_text(json.dumps({"seen": [{"key": f"sebi rule {i}", "seen_ist": f"2026-12-2{i % 3} 16:15"} for i in range(70)]}))
    monkeypatch.setattr(main, "MARKET_RULE_SEEN_FILE", str(f))
    monkeypatch.setattr(news_signals, "rule_items", lambda **k: _items(75))
    d = main.market_rule_news_view()  # items 70-74 are unreviewed and sit past the default 60
    assert d["new_count"] == 5 and d["total"] == 75
    assert [i["key"] for i in d["items"] if i["new"]] == [f"sebi rule {i}" for i in range(70, 75)]
    assert len(d["items"]) == 65 and all(i["ts_ist"] for i in d["items"])
    assert (d["seen_count"], d["seen_last_ist"]) == (70, "2026-12-22 16:15")


def test_missing_seen_file_means_everything_is_new(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "MARKET_RULE_SEEN_FILE", str(tmp_path / "none.json"))
    monkeypatch.setattr(news_signals, "rule_items", lambda **k: _items(80))
    d = main.market_rule_news_view()
    assert d["new_count"] == d["total"] == 80 and d["seen_count"] == 0


def test_shipped_seen_file_keys_match_the_live_key_rule():
    rows = json.load(open(main.MARKET_RULE_SEEN_FILE))["seen"]
    bad = [r["key"] for r in rows if r.get("title") and news_signals.rule_key(r["title"]) != r["key"]]
    assert bad == []  # a key written by hand that differs from rule_key(title) would stay `new` for ever
