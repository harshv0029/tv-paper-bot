"""B-1867: View 5 news-trade PAPER variants (other stops, trails, holds, entry filters). Separate table, no real path."""
import inspect
import os
import tempfile
import time
from contextlib import closing

import main
import strategy_registry as sr
from tests.test_news_trades_b1541 import BAD2, CALM, GOOD2, GOOD3, _agg

REAL_SYNC = main.sync_generic_tables_external


def _conn():
    import sqlite3
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    src = open("main.py").read()
    i = src.index("CREATE TABLE IF NOT EXISTS news_paper_variants (")
    c.execute(src[i:src.index('"""', i)])
    return c


def _v(tag):
    return next(v for v in main.NEWS_VARIANTS if v["tag"] == tag)


def _row(c, tag):
    return c.execute("SELECT * FROM news_paper_variants WHERE tag = ? ORDER BY id DESC", (tag,)).fetchone()


def test_grid_shape_tags_and_registry():
    g = main.NEWS_VARIANTS
    assert len(g) == 58 and len(main.NEWS_VARIANT_TAGS) == 58  # B-1926: + 6 solo
    assert not set(main.NEWS_TRADE_TAGS.values()) & main.NEWS_VARIANT_TAGS  # base tags untouched
    names = {d.name for d in sr.REGISTRY}
    assert main.NEWS_VARIANT_TAGS <= names
    assert "news_event__confirmed_pub3__long__1d__s5_t1p5_h3d__v1" in main.NEWS_VARIANT_TAGS
    assert "news_event__confirmed_react__short__1d__s3_t0p5_h7d__v1" in main.NEWS_VARIANT_TAGS


def test_no_real_path():
    src = inspect.getsource(main._news_variants_step)
    for bad in ("_news_real_open", "_news_real_close", "real_positions", "signal_state", "_maybe_place", "news_trades "):
        assert bad not in src


def test_open_filters_trail_and_close(monkeypatch):
    monkeypatch.setattr(main, "_news_market_reacting", lambda *a, **k: (False, "no"))
    c, t = _conn(), time.time()
    acts = main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), t, 100.0)
    tags = {a[1] for a in acts if a[2] == "open"}
    assert all("_all__long" in x or "_solo__long" in x for x in tags) and len(tags) == 11  # 2 publishers: no pub3, react False, no short; B-1926 solo (1+ publisher) opens too
    tg = "news_event__confirmed_all__long__1d__s2_t1p0_h2d__v1"
    assert _row(c, tg)["stop_price"] == 98.0
    main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), t + 60, 105.0)  # best 105 -> stop 105 - 1.0 = 104
    assert _row(c, tg)["stop_price"] == 104.0 and _row(c, tg)["status"] == "open"
    acts = main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), t + 120, 103.9)
    r = _row(c, tg)
    assert r["status"] == "closed" and r["close_reason"].startswith("stop hit") and r["pnl_pct"] == 3.1  # 3.9 - 0.8
    # 1.5% trail variant still open (stop 105 - 1.5 = 103.5)
    assert _row(c, "news_event__confirmed_all__long__1d__s2_t1p5_h2d__v1")["status"] == "open"
    # pub3 opens on 3 publishers; react follows the reaction test
    monkeypatch.setattr(main, "_news_market_reacting", lambda *a, **k: (True, "yes"))
    acts = main._news_variants_step(c, "ABC.NS", _agg(GOOD3), t, 50.0)
    opened = {a[1] for a in acts if a[2] == "open"}
    assert any("_pub3__long" in x for x in opened) and any("_react__long" in x for x in opened)


def test_max_hold_sentiment_and_short_stop(monkeypatch):
    monkeypatch.setattr(main, "_news_market_reacting", lambda *a, **k: (False, "no"))
    c, t = _conn(), time.time()
    main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), t, 100.0)
    main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), t + 2 * 86400 + 1, 100.5)
    assert _row(c, "news_event__confirmed_all__long__1d__s2_t1p0_h2d__v1")["close_reason"] == "max hold 2d reached"
    assert _row(c, "news_event__confirmed_all__long__1d__s2_t1p0_h3d__v1")["status"] == "open"
    main._news_variants_step(c, "XYZ.NS", _agg(CALM), t + 2 * 86400 + 60, 100.5)
    assert _row(c, "news_event__confirmed_all__long__1d__s2_t1p0_h3d__v1")["close_reason"].startswith("sentiment weak")
    # shorts: 5% stop variant survives a 3% move against, 2% does not (time chosen before the 14:50 IST flatten)
    t0 = (int(t // 86400) * 86400) + 5 * 3600 - 19800 + 86400  # 05:00 IST next day
    main._news_variants_step(c, "QQQ.NS", _agg(BAD2), t0, 100.0)
    main._news_variants_step(c, "QQQ.NS", _agg(BAD2), t0 + 60, 103.0)
    assert _row(c, "news_event__confirmed_all__short__1d__s2_t1p0_h2d__v1")["close_reason"].startswith("stop hit")
    assert _row(c, "news_event__confirmed_all__short__1d__s5_t1p0_h2d__v1")["status"] == "open"


def test_never_raises_and_no_tick_no_action():
    c = _conn()
    assert main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), time.time(), 0.0) == []
    assert main._news_variants_step(None, "XYZ.NS", _agg(GOOD2), time.time(), 100.0) == []


def test_stats():
    rows = [{"tag": "a", "direction": "long", "status": "closed", "pnl_pct": 2.0},
            {"tag": "a", "direction": "long", "status": "closed", "pnl_pct": -1.0},
            {"tag": "b", "direction": "short", "status": "open", "pnl_pct": None}]
    s = main._news_variant_stats(rows)
    assert s[0]["tag"] == "a" and s[0]["closed"] == 2 and s[0]["win_pct"] == 50.0 and s[0]["total_net_pct"] == 1.0
    assert s[1]["open"] == 1 and s[1]["avg_net_pct"] is None


def test_mirrored_and_restored_after_wipe(monkeypatch):
    t = "news_paper_variants"
    assert t in main._GENERIC_MIRROR_TABLES and t in main._GENERIC_MIRROR_UPSTASH_TABLES
    assert main._GENERIC_MIRROR_MERGE_LOG_TABLES[t] == ("tag", "opened_ts", "symbol")
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(main, "sync_generic_tables_external", REAL_SYNC)
    monkeypatch.setattr(main, "_news_market_reacting", lambda *a, **k: (False, "no"))
    monkeypatch.setattr(main, "_news_pause_seeded", [True])  # B-2187: before the news history is back nothing opens
    main._generic_mirror_hydrated.clear()
    main._generic_mirror_last_hash.clear()
    with closing(main.get_db()) as c:
        c.execute("DELETE FROM news_paper_variants")  # shared suite DB: an earlier test's open row would be stopped out
        c.commit()
        main._news_variants_step(c, "XYZ.NS", _agg(GOOD2), time.time(), 100.0)
    main._generic_mirror_hydrated.add(t)
    REAL_SYNC(only=(t,))
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    main._generic_mirror_hydrated.clear()
    main.hydrate_generic_tables_from_external(only=(t,))
    with closing(main.get_db()) as c:
        n = c.execute("SELECT COUNT(*) FROM news_paper_variants WHERE status = 'open'").fetchone()[0]
    assert n == 11  # B-1926: + 3 solo long
