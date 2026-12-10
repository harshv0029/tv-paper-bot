"""B-1969 (user 2026-12-10 16:11 IST card ADANIPORTS 'skipped_market_closed', labelled intraday buy: "Why this getting
triggered now? Beyond office hour"): an NSE trigger skipped only because the market is closed is queued for the 09:15
open replay (B-1512) and is carded when that replay attempts it, not off-hours; 1h/4h/1d tags are labelled swing."""
import main
from tests.test_b1933_telegram import _attempt, _setup


def test_market_closed_skip_is_not_carded_but_other_skips_are(tmp_path, monkeypatch):
    sent = _setup(tmp_path, monkeypatch)
    now = 1_800_000_000.0
    with main.closing(main.get_db()) as c:
        _attempt(c, now - 120, "ADANIPORTS.NS", "skipped_market_closed")
        _attempt(c, now - 60, "NEW.NS", "skipped_insufficient_funds")
        c.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, qty, price_est, status, detail) "
                  "VALUES (?, '2027-01-15', 'ABB:CALL', 'B', 1, 0, 'skipped_market_closed', NULL)", (now - 60,))
        c.commit()
        assert main._tg_cards_pass(c, now) == 1
    assert any("NEW.NS" in s for s in sent)
    assert not any("ADANIPORTS" in s or "ABB:CALL" in s for s in sent)


def test_hourly_and_daily_tags_are_labelled_swing():
    assert main._tg_category("macddiv__hist_any__long__1h__atr3_w5__nonovl__v2", "B") == "swing"
    assert main._tg_category("x__y__short__4h__p__v1", "S") == "swing_short"
    assert main._tg_category("x__y__long__5m__p__v1", "B") != "swing"
