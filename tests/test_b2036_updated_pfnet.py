"""B-2036 (user 2026-12-17): updated_pfnet = (backtest net wins + real net wins) / (backtest net losses + real net
losses); when set it replaces the backtest PFnet in every viability threshold, else the backtest PFnet is used."""
import time
from contextlib import closing

import pytest

import main
import strategy_registry as sr


@pytest.fixture(autouse=True)
def _clean():
    saved = dict(sr.UPDATED_PFNET)
    sr.UPDATED_PFNET.clear()
    with closing(main.get_db()) as c:
        for t in ("real_closed_trades", "kotak_fill_ledger", "real_positions", "real_positions_short",
                  "real_fo_positions"):
            c.execute(f"DELETE FROM {t}")
        c.execute("DELETE FROM real_closed_trades")  # rows the deletes above just produced
        c.commit()
    yield
    sr.UPDATED_PFNET.clear()
    sr.UPDATED_PFNET.update(saved)


def _strat(name="b2036_t", pfnet=1.3, pfgross=1.6, win=50.0, n=100, ac=sr.AssetClass.FUTURES, sw=None, sl=None):
    return sr.StrategyDef(name=name, asset_class=ac, categories=(sr.TradeCategory.BUY,), timeframe="1d",
                          status=sr.StrategyStatus.RESEARCH,
                          metrics=sr.Metrics(pfnet=pfnet, pfgross=pfgross, win_rate_pct=win, n_trades=n,
                                             sum_net_win_pct=sw, sum_net_loss_pct=sl))


def test_reconstructed_sums_reproduce_the_runs_pfnet():
    d = _strat()
    w, l, exact = sr.backtest_net_sums(d)
    assert exact is False and abs(w / l - sr.effective_pfnet(d)) < 1e-3


def test_exact_sums_used_at_base_cost_only(monkeypatch):
    monkeypatch.setattr(sr, "PRODUCT_COST_PCT", {"equity_swing": 0.35})  # conftest zeroes the table
    assert sr.backtest_net_sums(_strat(sw=120.0, sl=80.0)) == (120.0, 80.0, True)
    # equity swing is re-priced off 0.8%, so the 0.8% sums are not used as-is there
    eq = _strat(ac=sr.AssetClass.EQUITY_SWING, sw=120.0, sl=80.0)
    assert sr.backtest_net_sums(eq)[2] is False


def test_no_inputs_no_sums():
    assert sr.backtest_net_sums(_strat(pfgross=None)) is None


def test_combine_pfnet():
    assert sr.combine_pfnet(150.0, 100.0) == 1.5
    assert sr.combine_pfnet(5.0, 0.0) == 999.0 and sr.combine_pfnet(0.0, 0.0) is None


def test_viability_uses_updated_pfnet_when_set_else_backtest(monkeypatch):
    monkeypatch.setattr(sr, "VIABLE_STACK_ACTIVE", False)
    d = _strat(pfnet=1.3)
    assert sr.viability_pfnet(d) == 1.3 and d.is_viable() is True
    sr.UPDATED_PFNET[d.name] = 0.97
    assert sr.viability_pfnet(d) == 0.97 and d.is_viable() is False
    assert d.is_wired() is True  # wiring stays on the backtest PFnet


def test_explorer_stack_slots_judge_updated_pfnet(monkeypatch):
    d = _strat(name="b2036_slot", pfnet=1.30, n=200)
    d2 = sr.StrategyDef(**{**d.__dict__, "metrics": sr.Metrics(**{**d.metrics.__dict__, "avg_held_hrs": 5.0})})
    monkeypatch.setattr(sr, "REGISTRY", [d2])
    monkeypatch.setattr(sr, "_EPF_TABLE", None)
    crit = {"pf_min": 1.23, "pf_max": 99.0, "min_trades": 30, "max_hold_hrs": None}
    assert "b2036_slot" in main._names_meeting_criteria(crit)
    sr.UPDATED_PFNET["b2036_slot"] = 1.10  # real trades pulled it under 1.23
    assert "b2036_slot" not in main._names_meeting_criteria(crit)
    sr.UPDATED_PFNET["b2036_slot"] = 1.40
    assert "b2036_slot" in main._names_meeting_criteria(crit)


def _fill(c, sym, day, bq=0, ba=0, sq=0, sa=0):
    c.execute("INSERT OR REPLACE INTO kotak_fill_ledger (day, trdsym, prod, source, seg, buy_qty, buy_amt, sell_qty, "
              "sell_amt, updated_at) VALUES (?, ?, 'MIS', 'kotak_positions', 'nse_cm', ?, ?, ?, ?, ?)",
              (day, sym, bq, ba, sq, sa, time.time()))


def _today():
    return main.ist_now().strftime("%Y-%m-%d")


def _add_long(c, sym="ABC", strategy="gap_and_go", px=100.0, opened=1000.0):
    c.execute("INSERT INTO real_positions (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, "
              "day, strategy) VALUES (?, ?, 10, ?, 'x', ?, ?, ?)", (sym, sym + "-EQ", px, opened, _today(), strategy))


def test_trigger_captures_a_close_and_kotak_fill_prices_it():
    with closing(main.get_db()) as c:
        _add_long(c)
        c.execute("DELETE FROM real_positions WHERE symbol='ABC'")
        _fill(c, "ABC-EQ", _today(), bq=10, ba=1000, sq=10, sa=1050)
        c.commit()
        out = main._resolve_real_closed_trades(c, now_ts=time.time() + 901)
        r = dict(c.execute("SELECT * FROM real_closed_trades").fetchone())
    assert out["resolved"] == 1 and r["status"] == "resolved" and r["exit_price"] == 105.0
    assert r["registry_name"] == main._STRATEGY_TAG_TO_REGISTRY_NAME["gap_and_go"]
    assert abs(r["net_ret_pct"] - (5.0 - r["cost_pct"])) < 1e-6


def test_short_close_uses_the_buy_side():
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_positions_short (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, "
                  "opened_at, day, strategy) VALUES ('SH', 'SH-EQ', 5, 200, 'x', 1, ?, 'gap_and_go')", (_today(),))
        c.execute("DELETE FROM real_positions_short")
        _fill(c, "SH-EQ", _today(), bq=5, ba=900, sq=5, sa=1000)
        c.commit()
        main._resolve_real_closed_trades(c, now_ts=time.time() + 901)
        r = dict(c.execute("SELECT * FROM real_closed_trades").fetchone())
    assert r["direction"] == "short" and abs(r["net_ret_pct"] - (10.0 - r["cost_pct"])) < 1e-6


def test_rewrite_is_not_a_close():
    with closing(main.get_db()) as c:
        _add_long(c)
        c.execute("DELETE FROM real_positions")
        _add_long(c)  # the same row written back (restore / rewrite from Kotak)
        c.commit()
        out = main._resolve_real_closed_trades(c)
        n = c.execute("SELECT COUNT(*) FROM real_closed_trades").fetchone()[0]
    assert out["rewrite"] == 1 and n == 0


def test_no_fill_waits_then_unpriced_never_counted():
    with closing(main.get_db()) as c:
        _add_long(c)
        c.execute("DELETE FROM real_positions")
        c.commit()
        assert main._resolve_real_closed_trades(c)["waiting"] == 1
        assert main._resolve_real_closed_trades(c, now_ts=time.time() + 27 * 3600)["unpriced"] == 1
        main._refresh_updated_pfnet(c)
    assert sr.UPDATED_PFNET == {}


def test_fo_leg_close_is_captured_with_its_tag():
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_fo_positions (leg_key, underlying, strategy_tag, kotak_trading_symbol, "
                  "instrument_token, exchange_segment, qty, entry_price, entry_order_id, opened_at, day) "
                  "VALUES ('GOLD:CALL', 'GOLD', 'single_leg_mcx_ip_t1', 'GOLDOPT', '1', 'mcx_fo', 1, 50, 'x', 5, ?)",
                  (_today(),))
        c.execute("DELETE FROM real_fo_positions")
        c.commit()
        r = dict(c.execute("SELECT * FROM real_closed_trades").fetchone())
    assert r["src_table"] == "real_fo_positions" and r["strategy_tag"] == "single_leg_mcx_ip_t1"
    assert r["symbol"] == "GOLD:CALL"


def test_refresh_pools_backtest_and_real_and_drives_the_gate(monkeypatch):
    d = _strat(name="b2036_pool", sw=130.0, sl=100.0, pfnet=1.3, ac=sr.AssetClass.FUTURES)
    monkeypatch.setattr(main, "_registry_entry", lambda n: d if n == "b2036_pool" else None)
    v0 = sr.UPDATED_PFNET_VERSION[0]
    with closing(main.get_db()) as c:
        for i, ret in enumerate((-20.0, -15.0, 5.0)):
            c.execute("INSERT INTO real_closed_trades (src_table, direction, registry_name, kotak_trading_symbol, "
                      "opened_at, deleted_ts, status, net_ret_pct) VALUES ('real_positions', 'long', 'b2036_pool', "
                      "'Z', ?, 1, 'resolved', ?)", (i, ret))
        c.commit()
        rows = main._refresh_updated_pfnet(c)
    assert rows["b2036_pool"]["updated_pfnet"] == round(135.0 / 135.0, 3) == 1.0
    assert sr.UPDATED_PFNET["b2036_pool"] == 1.0 and sr.UPDATED_PFNET_VERSION[0] == v0 + 1
    monkeypatch.setattr(sr, "VIABLE_STACK_ACTIVE", False)
    assert d.is_viable() is False  # 1.3 backtest, but 1.0 with the real losses: not > 1.00


def test_no_backtest_sums_keeps_backtest_pfnet(monkeypatch):
    d = _strat(name="b2036_nosums", pfgross=None)
    monkeypatch.setattr(main, "_registry_entry", lambda n: d if n == "b2036_nosums" else None)
    with closing(main.get_db()) as c:
        c.execute("INSERT INTO real_closed_trades (src_table, direction, registry_name, kotak_trading_symbol, "
                  "opened_at, deleted_ts, status, net_ret_pct) VALUES ('real_positions', 'long', 'b2036_nosums', "
                  "'Z', 1, 1, 'resolved', -3)")
        c.commit()
        rows = main._refresh_updated_pfnet(c)
    assert rows["b2036_nosums"]["reason"] == "no_backtest_sums" and "b2036_nosums" not in sr.UPDATED_PFNET
    assert sr.viability_pfnet(d) == 1.3


def test_endpoint_has_no_order_ids_and_table_is_mirrored():
    with closing(main.get_db()) as c:
        _add_long(c)
        c.execute("DELETE FROM real_positions")
        c.commit()
    body = main.get_updated_pfnet()
    assert body["counts"].get("pending") == 1 and "entry_order_id" not in str(body)
    assert "real_closed_trades" in main._GENERIC_MIRROR_TABLES


def test_mcx_cells_carry_the_sweeps_exact_sums():
    tag = next(iter(main._MCX_IP_REAL_CELLS))
    d = next(s for s in sr.REGISTRY if s.name == tag)
    assert d.metrics.sum_net_win_pct is not None and sr.backtest_net_sums(d)[2] is True


def test_closed_trades_restored_after_a_wipe(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "r.db"))
    main.init_db()
    rows = [{"id": 1, "src_table": "real_positions", "direction": "long", "strategy_tag": "gap_and_go",
             "registry_name": "gap_and_go_swing", "kotak_trading_symbol": "ABC-EQ", "opened_at": 1.0,
             "deleted_ts": 2.0, "status": "resolved", "net_ret_pct": 1.5}]
    monkeypatch.setattr(main, "_upstash_get", lambda k: main.json.dumps({"chunks": 1}) if k.endswith("meta") else "x")
    monkeypatch.setattr(main, "_generic_mirror_decode", lambda m, parts: rows)
    with closing(main.get_db()) as c:
        assert main._generic_hydrate_table(c, "real_closed_trades") is True
        assert c.execute("SELECT net_ret_pct FROM real_closed_trades").fetchone()[0] == 1.5
