"""B-2096: the NIFTY / SENSEX paper trades are listed on View 6, on demand, display only."""
import main

H = open("static/trade-view6.html").read()
JS = H[H.index("// B-2096"):H.index("// B-2176: Nifty commentary (display only")]


def test_nothing_is_loaded_until_the_block_is_opened():
    assert '<details id="ixp"' in H and '<details id="ixp" open' not in H
    assert H.count("/index-intraday-paper") == 1 and "if (!box.open" in JS and "\n  load();" not in JS


def test_the_page_reads_only_fields_the_server_sends(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v.db"))
    main.init_db()
    with main.closing(main.get_db()) as c:
        c.execute("INSERT INTO index_intraday_paper_trades (tag, sym, symbol, direction, tf, status, sig_bar_ts, entry_bar_ts, opened_ts, "
                  "entry_px, last_px) VALUES ('t', 'nifty', '^NSEI', 'long', '5m', 'open', 's', '2026-12-22 10:00:00', 1, 100, 101)")
        c.commit()
    d = main.index_intraday_paper(limit=200)
    for f in ("status", "sym", "direction", "tf", "entry_bar_ts", "entry_px", "exit_bar_ts", "exit_px", "last_px", "close_reason", "net_pct", "tag"):
        assert f in d["open"][0] and ("r." + f) in JS
    assert set(("closed", "win_pct", "sum_net_pct")) <= set(d["summary"])


def test_the_cost_shown_for_open_trades_is_the_engine_cost():
    assert f"COST = {main.ROUND_TRIP_COST_PCT}" in JS
