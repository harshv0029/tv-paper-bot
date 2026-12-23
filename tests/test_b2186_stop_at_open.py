"""B-2186: at the 09:15 IST open the resting stop comes back at last night's trailed level even right after a restart (no tick
and no last close in memory yet), for every trailing swing tag; only ever raised, never above a known price."""
import datetime as dt
import sqlite3
from contextlib import closing
from unittest.mock import MagicMock

import pytest

import main

Z = "ZYDUSLIFE.NS"
ONEIL = "oneil_rsscreen__top__long__1d__atr2_h40_rs90_rsn200_srcmain__nonovl__v2"
TRAILING = sorted((main.SWING_TRAILING_STOP_TAGS | set(main.SWING_1H_PEAK_LTP_TRAIL_CELLS) | {ONEIL} | {
    t for t, v in main.SWING_EXIT_VARIANTS.items() if any(main.swing_exit_mode_rule(c[0]) for c in v)}))


def ts(day, hhmm):
    return (dt.datetime.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M") - dt.datetime(1970, 1, 1)).total_seconds() - 19800


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "s.db"))
    main.init_db()
    monkeypatch.setattr(main, "_swing_live_ltp", lambda s: 0.0)
    main._SWING_LAST_CLOSE.clear()
    with closing(main.get_db()) as c:
        yield c
    main._SWING_LAST_CLOSE.clear()


def hold(c, sym=Z, tag=ONEIL, entry=1207.73, init=1123.70, stored=1145.70):
    c.execute("INSERT INTO signal_state_swing (symbol, strategy, entry_day, entry_price, initial_stop_loss, gap_low, qty, "
              "entry_ts, fx_to_inr) VALUES (?,?,'2026-12-15',?,?,1,1,1,1.0)", (sym, tag, entry, init))
    c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, opened_at, day, stop_loss, "
              "strategy) VALUES (?,?,1,?,1,'2026-12-15',?,?)", (sym, sym.replace(".NS", "-EQ"), entry, stored, tag))
    c.commit()


def event(c, day, hhmm, leg, ev, state="", sym=Z):
    c.execute("INSERT INTO real_order_events (ts, symbol, leg, event, new_state) VALUES (?,?,?,?,?)",
              (ts(day, hhmm), sym, leg, ev, state))
    c.commit()


def zydus(c):
    """The rows of 15 to 22 Dec 2026 in the order log."""
    event(c, "2026-12-15", "09:20", "entry", "confirmed", "long 1 @ Rs1207.73")
    event(c, "2026-12-21", "09:15", "sl", "placed", "resting SELL trigger Rs1209.70")
    event(c, "2026-12-21", "09:17", "sl", "trailed", "resting SELL trigger Rs1271.60")
    event(c, "2026-12-22", "09:15", "sl", "placed", "resting SELL trigger Rs1200.40")
    event(c, "2026-12-22", "15:31", "sl", "cleared_no_live_sl_at_kotak", "none")


def test_open_pass_after_a_restart_uses_last_nights_level(db, monkeypatch):
    hold(db), zydus(db)
    import kotak_neo
    for n in ("login", "pin_order_session"):
        monkeypatch.setattr(kotak_neo, n, MagicMock(), raising=False)
    monkeypatch.setattr(main, "_corporate_actions_daily", lambda: None)
    monkeypatch.setattr(main, "_kotak_holdings_open_by_trdsym", lambda: {})
    assert main._open_protect_prearm()["rows"][0]["stop"] == 1271.60  # was 1145.70, resting at the band floor


@pytest.mark.parametrize("tag", TRAILING)
def test_every_trailing_tag_is_never_lower_than_last_night(db, tag):
    hold(db, "T.NS", tag, 100.0, 90.0, 90.0)
    event(db, "2026-12-22", "11:00", "sl", "trailed", "resting SELL trigger Rs104.50", "T.NS")
    assert main._swing_stop_floored(db, "T.NS", 90.0) >= 104.50


def test_missing_peak_with_a_live_price_and_never_above_the_market(db, monkeypatch):
    hold(db), zydus(db)
    monkeypatch.setattr(main, "_swing_live_ltp", lambda s: 1333.8)
    assert main._swing_stop_floored(db, Z, 1145.70) == 1271.60
    monkeypatch.setattr(main, "_swing_live_ltp", lambda s: 1260.0)  # opened under it: the breach sweep sells, no stop above price
    assert main._swing_stop_floored(db, Z, 1145.70) == 1145.70


def test_only_raises(db):
    hold(db), zydus(db)
    assert main._swing_stop_floored(db, Z, 1290.0) == 1290.0


@pytest.mark.parametrize("what", ["new position", "sold since", "bonus", "older entry", "band floor only"])
def test_a_level_of_another_position_is_not_used(db, what):
    hold(db)
    if what == "band floor only":
        event(db, "2026-12-21", "09:15", "sl", "placed", "resting SELL trigger Rs1209.70")
    elif what == "older entry":
        event(db, "2026-12-10", "10:00", "sl", "trailed", "resting SELL trigger Rs1271.60")
    else:
        zydus(db)
    if what == "new position":
        event(db, "2026-12-22", "10:00", "entry", "confirmed", "long 1")
    if what == "sold since":
        event(db, "2026-12-22", "10:00", "sl", "filled", "filled @ Rs1271")
    if what == "bonus":
        db.execute("INSERT INTO corporate_action_applied (symbol, ex_date, factor, applied_at) VALUES (?, '2026-12-23', 2, ?)",
                   (Z, ts("2026-12-23", "08:30")))
        db.commit()
    assert main._swing_stop_floored(db, Z, 1145.70) == 1145.70


def test_unreadable_order_log_keeps_the_old_answer():
    c = sqlite3.connect(":memory:")
    assert main._swing_last_trailed_level(c, Z, "2026-12-15") is None
