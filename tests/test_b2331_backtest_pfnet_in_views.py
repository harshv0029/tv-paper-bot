"""B-2331 (user 2027-01-01): a rule that was backtested shows its backtest PFnet and trades in every view that lists rules."""
import os

import main
import strategy_registry as sr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUT = "ivrv_gamma__postholiday_none_c0945__long_opt__15m__atr4d0_close__v1"  # View 6 rule 189


def _src(n):
    return open(os.path.join(ROOT, "static", f"trade-view{n}.html"), encoding="utf-8").read()


def test_value_is_the_one_the_judge_uses_and_absent_when_not_backtested():
    d = main._registry_entry(PUT)
    assert main._backtest_kpi(PUT) == {"pfnet": round(sr.effective_pfnet(d), 3), "n": d.metrics.n_trades}
    assert main._backtest_kpi(PUT)["pfnet"] > 1 and main._backtest_kpi(PUT)["n"] == 81
    assert main._backtest_kpi("fno_mostactive_momo__top3_max_gain__long_opt__5m__trail2__v1") is None
    assert main._backtest_kpi(None) is None and main._backtest_kpi("no such rule") is None


def test_real_position_tags_go_through_the_same_map_as_the_gate():
    tag, name = next((t, n) for t, n in main._STRATEGY_TAG_TO_REGISTRY_NAME.items() if t != n and main._registry_entry(t) is None
                     and main._registry_entry(n) is not None and sr.effective_pfnet(main._registry_entry(n)) is not None)
    assert main._backtest_kpi(tag) == main._backtest_kpi(name) is not None


def test_view6_says_189_is_judged_on_its_backtest(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    j = main.fno_momo_paper(limit=1, tag=PUT)
    assert j["variants"][PUT]["bt"]["n"] == 81 and j["variants"][PUT]["judged_on_backtest"] is True
    assert j["backtest"]["status"] == "done" and "judged on that backtest" in j["backtest"]["why"]
    other = main.fno_momo_paper(limit=1)
    assert other["backtest"]["status"] == "none" and "No backtest exists" in other["backtest"]["why"]


def test_views_7_8_9_carry_it(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    assert all("bt" in v for v in main.fno_ml_paper()["variants"].values())
    for view in (8, 9):
        vs = main.fno_fut_paper(view=view)["variants"]
        assert vs and all("bt" in v for v in vs)
    assert any(v["bt"] for v in main.fno_fut_paper(view=8)["variants"])


def test_pages_show_it():
    for n in (5, 6, 7, 8, 9):
        assert "Backtest PFnet" in _src(n), n
    assert "backtest PFnet" in _src(4) and "on its backtest" in _src(6)
