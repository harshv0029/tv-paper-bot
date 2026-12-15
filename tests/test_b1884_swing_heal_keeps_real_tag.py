"""B-1884 (user 2026-12-07 "Why so many exit in swing trading today without hitting SL"): 8 real swing longs lost
their rows, heal re-created them with the placeholder tag holding_atr_stop, the 10-second tracked_union refresh copied
that placeholder over the real tag, and the B-1637 sweep sold them as "unknown tag". Now the real tag wins."""
import datetime as dt
import json
from contextlib import closing

import pytest

import main

REAL = "gap__runaway__long__1d__atr4_h20__v1"


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    monkeypatch.setattr(main, "_TRACKED_UNION_JOURNAL", str(tmp_path / "tu.json"))
    main.init_db()
    main._orphan_swing_done.clear()
    with closing(main.get_db()) as c:
        yield c


def _swing(c, strategy, day="2026-12-07", opened=1.0):
    c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, "
              "stop_loss, sl_order_id, strategy) VALUES ('GAIL.NS','GAIL-EQ',10,100.0,?,?,90.0,'SL1',?)",
              (opened, day, strategy))
    c.commit()


def _tu(c, strategy=REAL, day="2026-12-01", opened=111.0):
    c.execute("INSERT INTO tracked_union (kotak_trading_symbol, symbol, qty, is_short, owner, strategy, opened_at, day, "
              "entry_price, stop_loss) VALUES ('GAIL-EQ','GAIL.NS',10,0,'swing',?,?,?,100.0,90.0)", (strategy, opened, day))
    c.commit()


def _row(c):
    return c.execute("SELECT * FROM real_positions_swing WHERE symbol = 'GAIL.NS'").fetchone()


def test_known_tag_from_tracked_union_then_journal(db, tmp_path):
    assert main._swing_known_tag(db, "GAIL-EQ") is None
    (tmp_path / "tu.json").write_text(json.dumps({"rows": [{"kotak_trading_symbol": "GAIL-EQ", "strategy": REAL,
                                                            "opened_at": 5.0, "day": "2026-11-30"}]}))
    assert main._swing_known_tag(db, "GAIL-EQ")["strategy"] == REAL
    _tu(db, strategy="holding_atr_stop")  # a placeholder in the union never counts
    assert main._swing_known_tag(db, "GAIL-EQ")["day"] == "2026-11-30"


def test_refresh_does_not_overwrite_real_tag_and_repairs_row(db, monkeypatch):
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: 0)
    _tu(db)
    _swing(db, "holding_atr_stop")
    main._tracked_union_refresh_local()
    with closing(main.get_db()) as c:
        assert c.execute("SELECT strategy FROM tracked_union").fetchone()["strategy"] == REAL
        r = _row(c)
    assert r["strategy"] == REAL and r["day"] == "2026-12-01" and r["opened_at"] == 111.0


def test_sweep_restores_tag_so_holding_is_not_sold(db, monkeypatch):
    sold = []
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 7, 9, 27))
    monkeypatch.setattr(main, "_nse_closed_day", lambda n: False)
    monkeypatch.setattr(main, "_swing_market_exit_now", lambda c, s, why, **k: sold.append(s) or {"symbol": s})
    _tu(db, day="2026-12-04")
    _swing(db, "holding_atr_stop")
    main._swing_time_exit_sweep(db)
    assert sold == [] and _row(db)["strategy"] == REAL


def test_sweep_holds_unknown_heal_row_today_exits_next_day(db, monkeypatch):
    sold = []
    monkeypatch.setattr(main, "_nse_closed_day", lambda n: False)
    monkeypatch.setattr(main, "_swing_market_exit_now", lambda c, s, why, **k: sold.append(s) or {"symbol": s})
    _swing(db, "holding_atr_stop", day="2026-12-07")
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 7, 9, 27))
    main._swing_time_exit_sweep(db)
    assert sold == []  # heal set the placeholder today and no real tag is known: SL stays, no instant exit
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 8, 9, 27))
    main._swing_time_exit_sweep(db)
    assert sold == ["GAIL.NS"]  # B-1637 user rule still applies to a genuinely unknown holding
