"""B-2254 (user 2026-12-29): news opens no real position, long or short; bad news still exits real holdings of every
share engine, whichever strategy opened them, and an older real news position keeps its own exit."""
import time
from contextlib import closing
from unittest.mock import patch

import pytest

import main
from tests.test_swing_ltp_trail_and_nykaa import _db

SYM = main.WATCHLIST[0]["symbol"]


def test_switch_is_off():
    assert main.NEWS_REAL_ENTRIES is False


@pytest.mark.parametrize("direction,stop,side", [("long", 97.0, "B"), ("short", 103.0, "S")])
def test_no_real_order_and_the_paper_owner_stays(direction, stop, side):
    _db()
    with closing(main.get_db()) as c, patch.object(main, "_maybe_place_real_swing_entry") as swing, \
            patch.object(main, "_maybe_place_real_short_entry") as short, \
            patch.object(main, "_news_take_paper_owner") as owner, \
            patch.object(main, "_log_real_attempt") as log:
        assert main._news_real_open(c, SYM, direction, 100.0, stop, time.time()) is False
        for f in (swing, short, owner):
            f.assert_not_called()
        assert log.call_args[0][1:4] == (SYM, side, "skipped_news_paper_only")
        assert log.call_args[1]["strategy"] == main.NEWS_TRADE_TAGS[direction]


@pytest.mark.parametrize("direction", ["long", "short"])
def test_paper_news_trade_still_opens(direction):
    _db()
    from tests.test_news_trades_b1541 import GOOD2, _agg
    sign = 1 if direction == "long" else -1
    act = {"actionable": True, "event": "order win", "publishers": ["a", "b"], "headline": "h"}
    none = dict(act, actionable=False)
    want = "short" if direction == "long" else "long"
    with closing(main.get_db()) as c, patch.object(main.news_signals, "confirmation", side_effect=lambda s, d: act if d == want else none), \
            patch.object(main, "_maybe_place_real_swing_entry") as swing, patch.object(main, "_maybe_place_real_short_entry") as short, \
            patch.object(main, "_news_paused", return_value=None):
        acts = main._news_trades_step(c, SYM, dict(_agg(GOOD2), score=0.8 * sign), time.time(), 100.0)
        assert (SYM, direction, "open") in acts and (SYM, direction, "real_open") not in acts
        assert c.execute("SELECT mode FROM news_trades WHERE direction = ?", (direction,)).fetchone()[0] == "paper"
        swing.assert_not_called()
        short.assert_not_called()


@pytest.mark.parametrize("table,direction,cat,fn", main._NEWS_EXIT_ENGINES)
def test_bad_news_still_exits_every_real_share_holding(table, direction, cat, fn):
    """buy, intraday short, swing and swing short: closed by the holding's own engine, whatever strategy opened it."""
    _db()
    real_execute = {"rows": [{"symbol": "HELD.NS"}]}

    class Conn:  # the four tables have different columns; only the symbol matters here
        def __init__(self, c):
            self.c = c

        def execute(self, q, *a):
            if q.startswith("SELECT symbol FROM real_positions"):
                rows = real_execute["rows"] if q.endswith(" " + table) else []
                return type("R", (), {"fetchall": lambda s: rows})()
            return self.c.execute(q, *a)

        def commit(self):
            self.c.commit()

    asked = []

    def blocks(sym, d, respect_pause=True):
        asked.append((sym, d, respect_pause))
        return "fraud confirmed by a, b"

    with closing(main.get_db()) as c, patch.object(main, "_news_blocks_entry", side_effect=blocks), patch.object(main, fn) as ex:
        done = main._news_exit_real_holdings(Conn(c), time.time())
        assert done == [("HELD.NS", direction, cat)] and asked == [("HELD.NS", direction, False)]
        assert ex.call_args[0][1] == "HELD.NS" and ex.call_args[1]["reason"].startswith("news_exit: fraud")
        assert main._news_exit_real_holdings(Conn(c), time.time()) == []  # once a day


def test_an_older_real_news_buy_keeps_its_exit():
    _db()
    tag = main.NEWS_TRADE_TAGS["long"]
    with closing(main.get_db()) as c, patch.object(main, "_maybe_place_real_swing_exit") as ex, \
            patch.object(main, "_sync_signal_state_swing_external"):
        c.execute("INSERT INTO real_positions_swing (symbol, kotak_trading_symbol, qty, entry_price, entry_order_id, opened_at, day, stop_loss, strategy) "
                  "VALUES ('HELD.NS', 'HELD-EQ', 1, 100.0, 'o1', 1.0, '2026-12-29', 97.0, ?)", (tag,))
        c.commit()
        assert main._news_real_close(c, "HELD.NS", "long", "news reversed: fraud") is True
        ex.assert_called_once()
