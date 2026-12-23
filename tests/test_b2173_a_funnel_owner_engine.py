"""B-2009: /entry-funnel counts a 1h macddiv entry under the engine that owns it (swing), not the registry's 'buy'."""
import main

TAG = "macddiv__line_any__long__1h__atr3_w5__nonovl__v2"


def _setup(monkeypatch, tmp_path, acts):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "f.db"))
    main.init_db()
    monkeypatch.setattr(main, "strategy_scan_activity", lambda include_unwired=False: {"strategies": acts})
    conn = main.get_db()
    main._log_real_attempt(conn, "AAA.NS", "B", "placed", strategy=TAG)
    main._log_real_attempt(conn, "BBB.NS", "B", "skipped_insufficient_real_qty", strategy=TAG)
    main._log_real_attempt(conn, "CCC.NS", "B", "placed", strategy="intraday_long")
    main._log_real_attempt(conn, "DDD.NS", "S", "placed", strategy="x__short__v1")
    conn.close()


def test_swing_engine_entries_counted_as_swing_everywhere(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [{"strategy_tag": TAG, "categories": ["buy"], "status": "live_wired",
                                    "scans_today": 7, "successful_entries_today": 2}])
    d = main.entry_funnel(rejects=5)
    for block in (d["categories"], d["rolling_24h"]["categories"]):
        assert (block["swing"]["placed"], block["swing"]["blocked"]) == (1, 1)
        assert (block["buy"]["placed"], block["buy"]["blocked"]) == (1, 0)  # the intraday buy stays
        assert block["short_sell"]["placed"] == 1
    assert d["categories"]["swing"]["scans_today"] == 7 and d["categories"]["buy"]["scans_today"] == 0
    assert [r["symbol"] for r in d["categories"]["swing"]["recent_rejects"]] == ["BBB.NS"]
    assert d["categories"]["buy"]["recent_rejects"] == []


def test_tag_missing_from_the_activity_list_still_goes_to_its_engine(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [])
    d = main.entry_funnel()["categories"]
    assert d["swing"]["placed"] == 1 and d["buy"]["placed"] == 1
