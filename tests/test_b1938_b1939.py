"""B-1938 grey Telegram card for a forced paper qty of 1; B-1939 previous-day index ATR for the open."""
import datetime as dt
import sqlite3
from contextlib import closing
import main
import telegram_notify as tgn


def test_grey_card_lines():
    card = {"strategy": "s", "symbol": "TCS.NS", "executed": False, "reason": "skipped_insufficient_real_qty",
            "paper_qty_forced": True}
    lines = tgn.card_text(card, is_new=True).split("\n")
    assert all(x.startswith(tgn.GREY + " <i>") and x.endswith("</i>") for x in lines)


def test_executed_stays_green_and_plain_not_grey():
    assert tgn.card_text({"executed": True, "paper_qty_forced": True}).startswith(tgn.GREEN)
    assert tgn.GREY not in tgn.card_text({"executed": False, "reason": "x"})


def test_swing_size_flag_and_stamp():
    main._SWING_QTY_TLS.forced = False
    assert "_SWING_QTY_TLS.forced = True" in __import__("inspect").getsource(main._swing_position_size)
    assert "_SWING_QTY_TLS.stamp" in __import__("inspect").getsource(main._maybe_place_real_swing_entry)
    assert "paper qty forced to 1" in main._tg_reason("skipped_insufficient_real_qty", "x paper_qty_forced_1")


def _db(monkeypatch, tmp_path):
    path = str(tmp_path / "t.db")
    monkeypatch.setattr(main, "get_db", lambda: sqlite3.connect(path))
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    main._FNO_PREV_ATR.update(loaded=False, data=None)


def test_prev_atr_save_and_use_next_morning(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_nse_regular_trading_day", lambda now: True)
    monkeypatch.setattr(main, "_fno_idx_atr5m", lambda u, ts: 12.5 if u == "NIFTY" else None)
    assert not main._fno_prev_atr_maybe_save(now=dt.datetime(2026, 12, 9, 15, 20))
    assert main._fno_prev_atr_maybe_save(now=dt.datetime(2026, 12, 9, 15, 26))
    assert not main._fno_prev_atr_maybe_save(now=dt.datetime(2026, 12, 9, 15, 27))  # once a day
    main._FNO_PREV_ATR.update(loaded=False, data=None)  # restart: reload from DB
    assert main._fno_prev_atr("NIFTY", now=dt.datetime(2026, 12, 10, 9, 16)) == 12.5
    assert main._fno_prev_atr("NIFTY", now=dt.datetime(2026, 12, 10, 9, 50)) is None  # after 09:45
    assert main._fno_prev_atr("NIFTY", now=dt.datetime(2026, 12, 9, 15, 28)) is None  # same day
    assert main._fno_prev_atr("NIFTY", now=dt.datetime(2026, 12, 20, 9, 16)) is None  # too old
    assert main._fno_prev_atr("BANKNIFTY", now=dt.datetime(2026, 12, 10, 9, 16)) is None


def test_atr_stop_falls_back_to_prev_day(monkeypatch):
    monkeypatch.setattr(main, "_fno_idx_atr5m", lambda u, ts: None)
    monkeypatch.setattr(main, "_fno_prev_atr", lambda u, now=None: 10.0)
    stop, d = main._fno_atr_stop_price({"atr_stop_k": 1.0}, "NIFTY", 100.0, 0.5, 0.0)
    assert stop == 95.0 and d["atr_src"] == "prev_day"
