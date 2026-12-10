"""B-1945 (2026-12-09 10:49 IST): an ABB:CALL card 'skipped_after_entry_cutoff' (a 15:14+ attempt of the day before,
still inside the 24 h window) arrived as a NEW card, named by its leg key because the swing option leg logged no tag."""
import inspect

import main
from tests.test_b1933_telegram import _attempt, _setup


def test_previous_day_skip_not_sent_today_skip_sent(tmp_path, monkeypatch):
    sent = _setup(tmp_path, monkeypatch)
    now = 1_800_000_000.0  # 15-Jan-2027 ~13:30 IST
    with main.closing(main.get_db()) as c:
        _attempt(c, now - 20 * 3600, "OLD.NS", "skipped_after_entry_cutoff")  # yesterday ~17:30 IST
        _attempt(c, now - 60, "NEW.NS", "skipped_insufficient_funds")
        c.execute("INSERT INTO real_fo_trades (ts, day, leg_key, side, qty, price_est, status, detail) "
                  "VALUES (?, '2027-01-14', 'ABB:CALL', 'B', 1, 0, 'skipped_after_entry_cutoff', NULL)", (now - 20 * 3600,))
        c.commit()
        assert main._tg_cards_pass(c, now) == 1
    assert any("NEW.NS" in s for s in sent)
    assert not any("OLD.NS" in s or "ABB:CALL" in s for s in sent)


def test_swing_option_leg_skips_carry_the_strategy_tag():
    src = inspect.getsource(main._maybe_place_equity_option_leg)
    for st in ("skipped_already_open", "skipped_after_entry_cutoff", "skipped_no_live_tick"):
        assert f'"{st}", detail=f"swing strategy_tag={{strategy}}")' in src
