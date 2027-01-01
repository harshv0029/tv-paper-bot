"""B-1930 (user 2026-12-08): Views 8/9 PAPER stock futures (+ protective option) that follow the equity paper trades."""
import datetime as dt
import os

import fno_futhedge as ffh
import main

NOW = dt.datetime(2026, 12, 9, 10, 0)
NOW_TS = main.FNO_FUT_SINCE_TS + 10 * 3600
LEGS = {"BEL": {"future": {"token": "F1", "kotak_trading_symbol": "BEL26DECFUT", "lot_size": 1425, "expiry": "2026-12-29"},
                "put": {400.0: {"token": "P400", "kotak_trading_symbol": "BEL26DEC400PE", "right": "put", "strike": 400.0},
                        390.0: {"token": "P390", "kotak_trading_symbol": "BEL26DEC390PE", "right": "put", "strike": 390.0},
                        380.0: {"token": "P380", "kotak_trading_symbol": "BEL26DEC380PE", "right": "put", "strike": 380.0}},
                "call": {410.0: {"token": "C410", "kotak_trading_symbol": "BEL26DEC410CE", "right": "call", "strike": 410.0}}}}


def _setup(tmp_path, monkeypatch, viable=True, prices=None):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "v89.db"))
    main.init_db()
    main._FNO_FUT_DECIDED.clear()
    main._FNO_FUT_SKIPS.clear()
    px = prices if prices is not None else {"F1": 405.0, "P400": 8.0, "P390": 4.0, "P380": 2.0, "C410": 7.0}
    monkeypatch.setattr(main, "_is_strategy_viable_for_real_money", lambda tag, check_switch=True: viable)
    monkeypatch.setattr(main, "_is_strategy_paper_viable", lambda tag, v=None: viable)
    monkeypatch.setattr(main, "_fno_fut_legs", lambda: LEGS)
    monkeypatch.setattr(main, "_fno_fut_price", lambda tok, now_ts, fresh_s=600: px.get(str(tok)) if tok else None)
    return px


def _swing(c, sym="BEL.NS", ts=None):
    c.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty, entry_ts)"
              " VALUES (?, 'gap__runaway__long__1d__atr4_h20__v1', '2026-12-09', 405.65, 390.0, 18, ?)",
              (sym, ts or NOW_TS - 60))
    c.commit()


def test_pure_logic():
    assert ffh.pick_hedge_strike([380, 390, 400, 410], 405.0, "long", 0) == 400.0
    assert ffh.pick_hedge_strike([380, 390, 400, 410], 405.0, "long", 2) == 380.0
    assert ffh.pick_hedge_strike([400, 410, 420], 405.0, "short", 0) == 410.0
    assert ffh.pick_hedge_strike([400, 410], 405.0, "short", 2) is None
    r = ffh.trade_result("long", 100, 400.0, 404.0)
    assert r["gross_inr"] == 400.0 and 40 < r["cost_inr"] < 80 and r["net_inr"] == round(400.0 - r["cost_inr"], 2)
    h = ffh.trade_result("short", 100, 400.0, 404.0, 7.0, 9.0)  # hedge call gains while the short future loses
    assert h["gross_inr"] == -400.0 + 200.0 and h["capital_inr"] == 0.2 * 400 * 100 + 700
    s = ffh.summarize([{"tag": "a", "status": "closed", "net_inr": 10, "net_pct": 1},
                       {"tag": "a", "status": "closed", "net_inr": -5, "net_pct": -0.5}, {"tag": "a", "status": "open"}])
    assert s["a"]["trades"] == 2 and s["a"]["pf_net"] == 2.0 and s["a"]["win_pct"] == 50.0


def test_swing_entry_opens_views_8_and_9_and_closes_with_the_paper_exit(tmp_path, monkeypatch):
    px = _setup(tmp_path, monkeypatch)
    with main.closing(main.get_db()) as c:
        _swing(c)
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)["opened"] == 3
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)["opened"] == 0  # judged once, unique per source trade
        rows = {r["tag"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
        v8 = rows["eqtrig_fut__mirror__both__src__fut1lot__v1"]
        assert v8["view"] == 8 and v8["direction"] == "long" and v8["fut_entry"] == 405.0 and v8["opt_token"] is None
        atm = rows["eqtrig_futhedge__atm__both__src__fut1lot_opt1lot__v1"]
        assert atm["view"] == 9 and atm["opt_right"] == "put" and atm["opt_strike"] == 400.0 and atm["opt_entry"] == 8.0
        assert rows["eqtrig_futhedge__otm2__both__src__fut1lot_opt1lot__v1"]["opt_strike"] == 380.0
        px.update({"F1": 410.0, "P400": 5.0, "P380": 1.0})
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS + 60)["closed"] == 0  # paper trade still open
        c.execute("DELETE FROM signal_state_swing")  # the swing paper exit
        c.commit()
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS + 120)["closed"] == 3
        out = {r["tag"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
    v8 = out["eqtrig_fut__mirror__both__src__fut1lot__v1"]
    assert v8["status"] == "closed" and v8["close_reason"] == "source_paper_exit" and v8["fut_exit"] == 410.0
    assert v8["gross_inr"] == 5.0 * 1425
    atm = out["eqtrig_futhedge__atm__both__src__fut1lot_opt1lot__v1"]
    assert atm["gross_inr"] == 5.0 * 1425 - 3.0 * 1425 and atm["net_inr"] < atm["gross_inr"]


def test_skips_are_logged_never_silent(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, viable=False)
    with main.closing(main.get_db()) as c:
        _swing(c)
        _swing(c, sym="NOTFNO.NS")
        c.execute("INSERT INTO signal_state_swing_short (symbol, strategy, entry_day, entry_price, initial_stop_loss, qty,"
                  " entry_ts) VALUES ('BEL.NS', 's', '2026-12-08', 1, 2, 1, ?)", (main.FNO_FUT_SINCE_TS - 3600,))
        c.commit()
        main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)
        assert c.execute("SELECT COUNT(*) FROM fno_fut_paper_trades").fetchone()[0] == 0
    why = {(s["engine"], s["symbol"]): s["reason"] for s in main._FNO_FUT_SKIPS}
    assert why == {("swing", "BEL.NS"): "skipped_strategy_not_viable", ("swing", "NOTFNO.NS"): "skipped_no_fno",
                   ("swing_short", "BEL.NS"): "skipped_before_view89_start"}


def test_short_entry_hedges_with_a_call_and_closes_at_intraday_eod(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with main.closing(main.get_db()) as c:
        c.execute("INSERT INTO signal_state_short (symbol, day, status, entry_price, stop_loss, initial_stop_loss, qty,"
                  " entry_ts, strategy) VALUES ('BEL.NS', '2026-12-09', 'short', 405, 410, 410, 18, ?, 'x')",
                  (NOW_TS - 60,))
        c.commit()
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)["opened"] == 2  # otm2 call missing from the chain
        assert {r[0] for r in c.execute("SELECT opt_right FROM fno_fut_paper_trades")} == {None, "call"}
        late = NOW.replace(hour=15, minute=21)
        assert main._fno_fut_step(c, now=late, now_ts=NOW_TS + 60)["closed"] == 2
        assert {r[0] for r in c.execute("SELECT close_reason FROM fno_fut_paper_trades")} == {"intraday_eod"}
    assert any(s["reason"] == "skipped_no_hedge_strike" for s in main._FNO_FUT_SKIPS)


def test_no_price_waits_then_closes_at_last_mark(tmp_path, monkeypatch):
    px = _setup(tmp_path, monkeypatch)
    with main.closing(main.get_db()) as c:
        _swing(c)
        main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)
        c.execute("DELETE FROM signal_state_swing")
        c.commit()
        px.clear()
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS + 60)["closed"] == 0
        assert main._fno_fut_step(c, now=NOW, now_ts=NOW_TS + 3700)["closed"] == 3
        assert {r[0] for r in c.execute("SELECT close_reason FROM fno_fut_paper_trades")} == {"source_paper_exit_last_mark"}


def test_table_is_mirrored_and_restored_after_a_wipe(tmp_path, monkeypatch):
    assert "fno_fut_paper_trades" in main._GENERIC_MIRROR_TABLES
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "r.db"))
    main.init_db()
    rows = [{"id": 1, "view": 8, "tag": "t", "day": "2026-12-09", "status": "open", "src_engine": "swing",
             "symbol": "BEL.NS", "direction": "long", "src_entry_ts": 1.0, "opened_ts": 2.0, "lot_size": 1425,
             "fut_entry": 405.0}]
    monkeypatch.setattr(main, "_upstash_get", lambda k: main.json.dumps({"chunks": 1}) if k.endswith("meta") else "x")
    monkeypatch.setattr(main, "_generic_mirror_decode", lambda m, parts: rows)
    with main.closing(main.get_db()) as c:
        assert main._generic_hydrate_table(c, "fno_fut_paper_trades") is True
        assert c.execute("SELECT COUNT(*) FROM fno_fut_paper_trades").fetchone()[0] == 1


def test_endpoint_pages_tabs_and_speed_check(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with main.closing(main.get_db()) as c:
        _swing(c)
        main._fno_fut_step(c, now=NOW, now_ts=NOW_TS)
    d8, d9 = main.fno_fut_paper(view=8), main.fno_fut_paper(view=9)
    assert d8["paper_only"] and len(d8["open"]) == 1 and len(d9["open"]) == 2 and len(d9["variants"]) == 4 + 6 + 1  # B-2344 +1; B-2081: +2 fut_hedge_iv; B-2194: +6 index breakouts with a hedge
    assert "fut_token" not in d8["open"][0] and d8["open"][0]["open_mtm"]["gross_inr"] == 0.0
    root = os.path.dirname(main.__file__)
    for v in (8, 9):
        html = open(os.path.join(root, "static", f"trade-view{v}.html")).read()
        assert f"/fno-fut-paper?view='+V" in html and f"const V={v}" in html and "</style>" in html
    tabs = open(os.path.join(root, "static", "trade-view-tabs.html")).read()
    assert 'data-src="/trade-view8"' in tabs and 'data-src="/trade-view9"' in tabs
    assert "/fno-fut-paper?view=9" in open(os.path.join(root, "scripts", "view_speed.py")).read()
