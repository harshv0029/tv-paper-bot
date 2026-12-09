"""B-1942: a Telegram card sent later than its attempt shows the attempt's own IST time."""
import inspect

import main
import telegram_notify as t


def _card(**kw):
    c = {"strategy": "s", "symbol": "ABC", "category": "Swing", "entry": 10, "executed": False,
         "reason": "market closed", "when_ist": "10:31"}
    c.update(kw)
    return c


def test_attempt_time_line_when_different():
    assert "Attempted at 00:05 IST" in t.card_text(_card(attempt_ist="00:05"), is_new=True)


def test_no_line_when_same_or_missing():
    assert "Attempted at" not in t.card_text(_card(attempt_ist="10:31"), is_new=True)
    assert "Attempted at" not in t.card_text(_card(), is_new=True)


def test_cards_pass_passes_attempt_time():
    src = inspect.getsource(main._tg_cards_pass)
    assert "attempt_ist=attempt_ist" in src and "%d-%b %H:%M" in src
