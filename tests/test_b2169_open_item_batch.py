"""B-2169 real risk never above 1%, B-2008 / B-1738 fill price in the order log, B-2100 rename, B-1841 all-tags page,
B-2070 / B-2017 journal workflows."""
import pathlib
from contextlib import closing

import pytest

import main
import nse_fo_chain

R = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def net(monkeypatch):
    monkeypatch.setattr(main, "_refresh_real_capital_cache", lambda *a, **k: None)
    monkeypatch.setattr(main, "get_scheduler_capital_inr", lambda *a, **k: 40000.0)
    monkeypatch.setattr(main, "_swing_stopout_cluster", lambda c: False)


@pytest.mark.parametrize("short", [False, True])
def test_two_percent_symbol_sized_at_one_percent(net, short):
    ltp, stop = 100.0, (104.0 if short else 96.0)  # usable 20,000: 1% = Rs200, Rs4 a share -> 50, not 100
    assert main.NSE_STOCK_PARAM_OVERRIDES["RELIANCE.NS"]["risk_pct"] == 2.0  # the paper engine keeps its own setting
    assert main._real_swing_qty_by_risk(None, "RELIANCE.NS", ltp, stop, short=short) == 50
    assert main._real_qty_by_risk(ltp, stop, 2.0, short=short) == 50
    assert main._real_intraday_qty_basis("RELIANCE.NS", "any-tag", 999, ltp, stop, short)[0] == 50


def test_lower_risk_setting_is_kept(net):
    assert main._real_qty_by_risk(100.0, 96.0, 0.5) == 25


def test_paper_sized_tags_capped_only_for_two_percent_symbols(net):
    tag = "orb-universal-score"
    assert main._real_intraday_qty_basis("RELIANCE.NS", tag, 90, 100.0, 96.0, False)[0] == 50
    assert main._real_intraday_qty_basis("RELIANCE.NS", tag, 30, 100.0, 96.0, False) [0] == 30
    one = next(s for s in main.NSE_STOCK_UNIVERSE if s not in main.NSE_STOCK_PARAM_OVERRIDES)
    assert main._real_intraday_qty_basis(one, tag, 90, 100.0, 96.0, False) == (90, "paper qty")


def test_fill_note():
    assert main._fill_note({"fill_price": 101.5, "qty": 12}) == ", 12 @ Rs101.50"
    for r in (None, {}, {"fill_price": None, "qty": 3}):
        assert main._fill_note(r) == ", fill price not confirmed by Kotak yet"


def test_icici_life_rename():
    assert "ICICILIFE" in nse_fo_chain.STOCK_FO_UNDERLYINGS and "ICICIPRULI" not in nse_fo_chain.STOCK_FO_UNDERLYINGS
    assert "ICICILIFE.NS" in main.NSE_STOCK_UNIVERSE and "ICICIPRULI.NS" not in main.NSE_STOCK_UNIVERSE


def test_all_tags_page():
    main.init_db()
    with closing(main.get_db()) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(fno_momo_paper_trades)")}
        assert {"id", "tag", "price_path"} <= cols or {"id", "tag"} <= cols
    a = main.fno_momo_paper(limit=5, tag="all")
    assert a["tag"] == "all" and a["n"] == len(a["trades"]) <= 5
    assert all("price_path" not in r for r in a["trades"])


@pytest.mark.parametrize("w", ["table-git-sync", "tracked-union-sync", "kotak-sl-snapshot", "fno-tape-journal"])
def test_journal_workflows_can_push_and_retry(w):
    t = (R / ".github" / "workflows" / f"{w}.yml").read_text()
    assert "contents: write" in t and "for i in 1 2 3 4" in t and "exit 1" in t
