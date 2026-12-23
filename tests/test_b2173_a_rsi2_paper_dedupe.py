"""B-1748: the RSI2 option paper engine opens one leg per underlying per signal and always records the closing sell."""
import datetime as dt

import pandas as pd
import pytest

import fo_option_strategy
import kotak_fo_candle_feed
import main


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "r.db"))
    main.init_db()
    monkeypatch.setattr(main, "_fo_options_scan_last_ts", 0.0)
    monkeypatch.setattr(main, "_fo_rsi2_no_signal_fp", {})
    monkeypatch.setattr(kotak_fo_candle_feed, "fo_candle_fingerprint", lambda *a, **k: None)
    c = main.get_db()
    yield c
    c.close()


def _desc(i, u="SENSEX", expiry="2099-12-30"):
    return {"kind": "option", "underlying": u, "right": "call", "strike": 81800.0 + 100 * i, "expiry": expiry,
            "expiry_class": "weekly", "kotak_trading_symbol": f"{u}{i}CE", "lot_size": 20}


def _trades(db, action):
    return db.execute("SELECT symbol, price FROM trades WHERE strategy = 'rsi2_premium_reversion' AND action = ? ORDER BY id",
                      (action,)).fetchall()


def test_twelve_strikes_firing_together_open_one_position_per_underlying(db, monkeypatch):
    uni = {("bse_fo", f"s{i}"): _desc(i) for i in range(12)}
    uni[("nse_fo", "n0")] = _desc(0, "NIFTY")
    rsi = {t: 9.0 for _s, t in uni}
    rsi["s7"] = 1.5
    monkeypatch.setattr(kotak_fo_candle_feed, "get_cached_fo_universe", lambda: uni)
    monkeypatch.setattr(kotak_fo_candle_feed, "read_fo_candles_as_df", lambda t: pd.DataFrame({
        "Date": [pd.Timestamp("2026-12-22T04:00:00", tz="UTC")], "Close": [100.0], "tok": [t]}))
    monkeypatch.setattr(fo_option_strategy, "rsi2_mean_reversion_entry_signal", lambda df: {
        "entry_price": 100.0, "stop_loss": 90.0, "rsi2": rsi[df["tok"][0]], "atr": 5.0,
        "entry_bar_ts": pd.Timestamp("2026-12-22T04:00:00", tz="UTC")})
    main._run_fo_options_scan(db)
    assert sorted(r["symbol"] for r in _trades(db, "buy")) == ["NIFTY0CE:RSI2FO", "SENSEX7CE:RSI2FO"]
    main._fo_options_scan_last_ts = 0.0
    main._run_fo_options_scan(db)  # still open: no second leg of the same underlying
    assert len(_trades(db, "buy")) == 2


def _open(db, expiry):
    main._open_fo_option_paper_position(db, "s1", "bse_fo", _desc(1, expiry=expiry), {
        "entry_price": 100.0, "stop_loss": 90.0, "rsi2": 5.0, "entry_bar_ts": pd.Timestamp("2026-11-18T03:50:00", tz="UTC")})
    return db.execute("SELECT * FROM signal_state_fo_options").fetchone()


@pytest.mark.parametrize("df,price,reason", [(pd.DataFrame({"Close": [40.0]}), 40.0, "expiry_close"),
                                             (None, 100.0, "expiry_close_no_price")])
def test_expired_cash_settled_leg_gets_its_sell_row(db, monkeypatch, df, price, reason):
    row = _open(db, "2026-11-20")
    monkeypatch.setattr(kotak_fo_candle_feed, "read_fo_candles_as_df", lambda t: df)
    main._manage_open_fo_option_position(db, row, None)
    s = db.execute("SELECT price, raw_payload FROM trades WHERE action = 'sell'").fetchall()
    assert len(s) == 1 and s[0]["price"] == price and f'"{reason}"' in s[0]["raw_payload"]
    assert db.execute("SELECT COUNT(*) FROM signal_state_fo_options").fetchone()[0] == 0


def test_expiry_day_boundary():
    at = lambda h, m, d=22: dt.datetime(2026, 12, d, h, m)  # noqa: E731
    f = main._fo_rsi2_expiry_close_due
    assert not f("2026-12-22", "bse_fo", at(15, 19)) and f("2026-12-22", "bse_fo", at(15, 20))
    assert not f("2026-12-22", "mcx_fo", at(15, 20)) and f("2026-12-22", "mcx_fo", at(23, 0))
    assert f("2026-12-21", "mcx_fo", at(9, 0)) and not f("2026-12-23", "bse_fo", at(15, 25)) and not f("bad", "bse_fo")


def test_exit_still_works_when_the_entry_bar_was_lost_in_a_restart(db, monkeypatch):
    row = _open(db, "2099-12-30")
    dates = pd.date_range("2026-11-20T04:00:00", periods=30, freq="5min", tz="UTC")  # the restore kept only later bars
    df = pd.DataFrame({"Date": dates, "Open": 95.0, "High": 95.0, "Low": 80.0, "Close": [95.0] * 29 + [80.0]})
    monkeypatch.setattr(kotak_fo_candle_feed, "read_fo_candles_as_df", lambda t: df)
    main._manage_open_fo_option_position(db, row, None)
    assert [r["price"] for r in _trades(db, "sell")] == [80.0]
