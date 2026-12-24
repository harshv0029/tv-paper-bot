"""B-2179: a bonus or split between entry and exit is not a loss in updated_pfnet (TECHM 1:1 bonus, ex 30-Nov-2026)."""
import datetime as dt
import time

import pytest

import corporate_actions
import main


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "s.db"))
    main.init_db()
    monkeypatch.setattr(corporate_actions, "actions_for", lambda *a, **k: pytest.fail("no lookup expected"))
    c = main.get_db()
    yield c
    c.close()


D0, D1, EX = "2026-11-27", "2026-12-07", "2026-11-30"
TS = dt.datetime(2026, 12, 7, 4, 0, tzinfo=dt.timezone.utc).timestamp()


def _trade(c, entry, exit_px, table="real_positions_swing", direction="long", entry_day=D0, sym="TECHM-EQ"):
    c.execute("INSERT INTO real_closed_trades (src_table, direction, strategy_tag, symbol, kotak_trading_symbol, qty, entry_price, "
              "opened_at, entry_day, deleted_ts, exit_fill_price) VALUES (?, ?, 't', 'TECHM.NS', ?, 4, ?, 1, ?, ?, ?)",
              (table, direction, sym, entry, entry_day, TS, exit_px))
    c.commit()


def _event(c, factor=0.5, ex=EX):
    c.execute("INSERT INTO corporate_action_applied (symbol, ex_date, factor, applied_at) VALUES ('TECHM', ?, ?, 1)", (ex, factor))
    c.commit()


def _run(c, now=TS + 60):
    main._resolve_real_closed_trades(c, now_ts=now)
    r = dict(c.execute("SELECT * FROM real_closed_trades").fetchone())
    return r["status"], None if r["net_ret_pct"] is None else round(r["net_ret_pct"] + r["cost_pct"], 2), r["ca_factor"]


def test_techm_bonus_is_not_a_52_percent_loss(db):
    _event(db)
    _trade(db, 1847.60, 882.25)
    assert _run(db) == ("resolved", round((882.25 / 923.80 - 1) * 100, 2), 0.5)


def test_an_entry_the_bot_already_rebased_is_not_halved_twice(db):
    _event(db)
    _trade(db, 923.80, 882.25)
    assert _run(db) == ("resolved", round((882.25 / 923.80 - 1) * 100, 2), None)


def test_a_short_held_over_a_split(db):
    _event(db, 0.2)
    _trade(db, 1000.0, 190.0, "real_positions_swing_short", "short")
    assert _run(db) == ("resolved", 5.0, 0.2)


@pytest.mark.parametrize("ex", ["2026-11-27", "2026-12-08"])  # ex on the entry day: bought in the new scale; after the exit
def test_an_event_outside_the_holding_time_is_ignored(db, ex):
    _event(db, 0.8, ex)
    _trade(db, 1000.0, 830.0)
    assert _run(db) == ("resolved", -17.0, None)


@pytest.mark.parametrize("table,day,sym", [("real_fo_positions", D0, "NIFTY26DEC25500CE"), ("real_positions", D1, "TECHM-EQ")])
def test_options_and_same_day_trades_are_never_touched(db, table, day, sym):
    _trade(db, 200.0, 100.0, table, entry_day=day, sym=sym)
    assert _run(db) == ("resolved", -50.0, None)


def _lookup(monkeypatch, **res):
    asked = []
    monkeypatch.setattr(corporate_actions, "actions_for", lambda b, a, z: asked.append((b, str(a), str(z))) or res)
    return asked


def test_a_split_sized_gap_with_nothing_on_record_is_looked_up(db, monkeypatch):
    asked = _lookup(monkeypatch, checked=True, events=[{"ex_date": dt.date(2026, 11, 30), "factor": 0.5}])
    _trade(db, 1847.60, 926.20)
    assert _run(db)[0::2] == ("resolved", 0.5) and asked == [("TECHM", "2026-11-28", D1)]


def test_a_real_halving_counts_when_the_source_says_no_event(db, monkeypatch):
    _lookup(monkeypatch, checked=True, events=[])
    _trade(db, 1000.0, 500.0)
    assert _run(db) == ("resolved", -50.0, None)


def test_no_answer_waits_and_is_never_counted(db, monkeypatch):
    _lookup(monkeypatch, checked=False, events=[])
    _trade(db, 1847.60, 926.20)
    assert _run(db)[0] == "pending"
    assert _run(db, TS + main.UPDATED_PFNET_UNPRICED_AFTER_S + 1)[0] == "unpriced"


def test_no_database_lock_is_held_during_the_lookup(db, monkeypatch):
    import sqlite3
    free = []

    def look(*a):
        c = sqlite3.connect(main.DB_PATH, timeout=0)
        c.execute("BEGIN IMMEDIATE")
        c.close()
        free.append(1)
        return {"checked": True, "events": []}
    db.execute("INSERT INTO real_closed_trades (src_table, direction, symbol, kotak_trading_symbol, qty, entry_price, opened_at, "
               "entry_day, deleted_ts, exit_fill_price) VALUES ('real_positions', 'long', 'A', 'A-EQ', 1, 10, 2, ?, ?, 11)", (D1, TS))
    monkeypatch.setattr(corporate_actions, "actions_for", look)
    _trade(db, 1000.0, 500.0)
    main._resolve_real_closed_trades(db, now_ts=TS + 60)
    assert free == [1]


def test_an_unreadable_entry_day_waits_and_raises_nothing(db):
    _trade(db, 1000.0, 500.0, entry_day="(unknown)")
    assert _run(db)[0] == "pending"
