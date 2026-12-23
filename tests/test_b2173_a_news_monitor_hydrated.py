"""B-1832: /news-monitor says whether its tables are restored, and evidence keeps each headline's own time."""
import json
import time

import main
import news_signals


def test_hydrated_flag_follows_the_news_tables(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "n.db"))
    main.init_db()
    monkeypatch.setattr(main.news_signals, "market_and_sector_scores", lambda *a, **k: {"market": {}, "sectors": {}, "headlines": []})
    monkeypatch.setattr(main.news_signals, "feed", lambda n: [])
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "https://x.invalid")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", {"news_signal_events"})
    d = main.news_monitor_view()
    assert d["hydrated"] is False and d["restore_pending"] == ["news_trades", "news_paper_variants"]
    main._generic_mirror_hydrated.update(("news_trades", "news_paper_variants"))
    d = main.news_monitor_view()
    assert d["hydrated"] is True and d["restore_pending"] == []
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "_generic_mirror_hydrated", set())
    assert main.news_monitor_view()["hydrated"] is True  # no Upstash = nothing to wait for


def test_evidence_stores_the_headline_time_without_changing_the_score():
    now = time.time()
    ts = now - 7200
    agg = news_signals.aggregate([{"title": "ABC wins large order, profit surges", "ts": ts, "source": "Reuters", "link": "l"},
                                  {"title": "ABC profit surges", "ts": None, "source": "Reuters", "link": "l"}], now=now)
    ev = json.loads(main._news_evidence(agg))
    assert sorted(str(e["ts"]) for e in ev) == sorted([str(ts), "None"])
    assert all(e["age_h"] is not None for e in ev)
