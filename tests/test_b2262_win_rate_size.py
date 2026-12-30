"""B-2262 (user 2026-12-30): every real order is floor(win rate x risk-adjusted quantity), win rate over all closed real trades of the
strategy; under 5 closed trades the full quantity; no more halving."""
import inspect
import sqlite3
from contextlib import closing

import pytest

import fo_directional
import fo_optsale_real
import fo_ratio_real
import fo_strangle_real
import main


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "w.db"))
    main.init_db()
    with closing(main.get_db()) as c:
        yield c


def _closed(c, tag, rets, table="real_positions", status="resolved", name=None, key=None, qty=1, px=100.0):
    for r in rets:
        n = c.execute("SELECT COUNT(*) FROM real_closed_trades").fetchone()[0]
        c.execute("INSERT INTO real_closed_trades (src_table, direction, strategy_tag, registry_name, symbol, kotak_trading_symbol, qty, entry_price, "
                  "opened_at, deleted_ts, status, net_ret_pct, src_key) VALUES (?, 'long', ?, ?, 'X', ?, ?, ?, ?, 1, ?, ?, ?)",
                  (table, tag, name, f"X{n}", qty, px, float(n), status, r, key))
    c.commit()


@pytest.mark.parametrize("wins,losses,qty,want", [(1, 3, 10, 10), (3, 2, 10, 6), (5, 3, 9, 5), (0, 5, 10, 0), (5, 0, 7, 7), (1, 4, 4, 0), (3, 2, 5, 3)])
def test_floor_of_win_rate_and_full_size_under_five(conn, wins, losses, qty, want):
    _closed(conn, "t", [1.0] * wins + [-1.0] * losses)
    got, note = main._win_rate_qty(conn, "t", qty)
    assert got == want
    assert bool(note) == (wins + losses >= 5)


def test_a_trade_that_only_pays_its_charges_is_not_a_win_and_open_ones_do_not_count(conn):
    _closed(conn, "t", [1, 1, 1, 0.0, -1])
    _closed(conn, "t", [None, None], status="pending")
    _closed(conn, "other", [1] * 9)
    assert main._real_win_record(conn, "t") == (3, 5)


def test_whole_lots_only(conn):
    _closed(conn, "t", [1, 1, 1, -1, -1])
    assert main._win_rate_qty(conn, "t", 150, lot=50)[0] == 50      # 3 lots x 60% = 1.8
    assert main._win_rate_qty(conn, "t", 50, lot=50)[0] == 0
    assert "60%" in main._win_rate_lot_block(conn, "t")
    assert main._win_rate_lot_block(conn, "unknown") == ""


def test_the_same_strategy_traded_as_a_commodity_option_shares_its_record(conn):
    _closed(conn, "single_leg_mcx_ip_abc", [1, 1], name="abc", table="real_fo_positions")
    _closed(conn, "abc", [-1, -1, -1], name="abc")
    assert main._real_win_record(conn, "abc") == (2, 5)


def test_legs_of_one_sold_set_are_one_trade_judged_on_their_sum(conn):
    _closed(conn, "s", [40.0], key="s|1|NIFTY", qty=65, table="real_fo_dir_positions")
    _closed(conn, "s", [-30.0], key="s|1|NIFTY", qty=65, table="real_fo_dir_positions")
    assert main._real_win_record(conn, "s") == (1, 1)
    _closed(conn, "s", [10.0], key="s|2|NIFTY")
    _closed(conn, "s", [None], key="s|2|NIFTY", status="pending")
    assert main._real_win_record(conn, "s") == (1, 1)


def _leg(c, src, key):
    r = dict(leg_key="k" + src, kind="option", side="S", src=src, src_key=key, underlying="NIFTY", strategy_tag="s", kotak_trading_symbol="N" + src,
             instrument_token="1", exchange_segment="nse_fo", tick=0.05, qty=65, entry_price=50.0, opened_at=1.0, day="2026-12-30", state="open", stop_price=100.0)
    c.execute(f"INSERT INTO real_fo_dir_positions ({','.join(r)}) VALUES ({','.join('?' * len(r))})", tuple(r.values()))


def test_the_closing_trigger_keeps_the_set_of_a_sold_leg_also_on_an_old_database(conn):
    conn.execute("DROP TRIGGER trg_rct_real_fo_dir_positions")
    conn.execute("CREATE TRIGGER trg_rct_real_fo_dir_positions AFTER DELETE ON real_fo_dir_positions BEGIN SELECT 1; END")
    main._init_real_closed_trades(conn)
    _leg(conn, "strangle", "s|1|NIFTY")
    _leg(conn, "view6", "NIFTY")
    conn.execute("DELETE FROM real_fo_dir_positions")
    assert dict(conn.execute("SELECT kotak_trading_symbol, src_key FROM real_closed_trades").fetchall()) == {"Nstrangle": "s|1|NIFTY", "Nview6": None}


def test_an_unreadable_record_keeps_the_risk_quantity():
    assert main._win_rate_qty(sqlite3.connect(":memory:"), "t", 7) == (7, "")
    assert main._win_rate_qty(None, None, 7) == (7, "")


def test_every_category_uses_it_and_nothing_halves():
    for fn in (main._maybe_place_real_entry, main._maybe_place_real_short_entry, main._maybe_place_real_swing_entry,
               main._maybe_place_real_swing_short_entry, main._real_fo_buy_contract_unlocked, main._news_real_open, main._swing_too_small):
        assert "_win_rate_qty(" in inspect.getsource(fn), fn.__name__
    for fn in (fo_strangle_real._enter, fo_ratio_real._enter, fo_optsale_real._enter, fo_directional.try_future, fo_directional.try_sell_option):
        assert "_win_rate_lot_block(" in inspect.getsource(fn), fn.__name__
    assert not hasattr(main, "_swing_stopout_cluster")


def test_option_size_is_cut_after_every_cap_and_before_the_order():
    src = inspect.getsource(main._real_fo_buy_contract_unlocked)
    assert src.index("_lots_fit = ") < src.index("_win_rate_qty(") < src.index("check_margin_affordable(") < src.index("place_real_fo_entry(")
    assert main._real_qty_skip_status(5, True) == "skipped_win_rate_size_zero"


def test_a_delivery_buy_the_win_rate_makes_too_small_is_refused_first(conn, monkeypatch):
    monkeypatch.setattr(main, "get_scheduler_capital_inr", lambda: 100000.0)
    assert main._swing_too_small(conn, "TCS.NS", 1000.0, 950.0, "t") is None       # 10 shares
    _closed(conn, "t", [1, 1, -1, -1, -1])
    assert main._swing_too_small(conn, "TCS.NS", 1000.0, 950.0, "t")[0] == "skipped_dp_min_notional"   # 4 shares = Rs4,000
    _closed(conn, "z", [-1] * 5)
    assert main._swing_too_small(conn, "TCS.NS", 1000.0, 950.0, "z")[0] == "skipped_win_rate_size_zero"


def test_updated_pfnet_page_shows_the_win_rates(conn):
    _closed(conn, "t", [1, -1, -1, -1, -1])
    _closed(conn, "u", [-1])
    t = main.get_updated_pfnet()["win_rate_sizing"]
    assert t["t"] == {"closed": 5, "wins": 1, "win_pct": 20.0, "size_pct": 20.0} and t["u"]["size_pct"] == 100.0
