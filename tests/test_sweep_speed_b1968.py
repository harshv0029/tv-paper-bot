"""B-1968 step 3: pinned sweep frames last the whole bar; today's P&L and Upstash totals are memoised exactly."""
import os
import tempfile
import time
from contextlib import closing
from unittest.mock import patch

import pandas as pd

import data_fetch
import main


def test_pinned_frame_survives_past_cache_ttl_within_the_bar():
    df = pd.DataFrame({"Close": [1.0]})
    key = ("ABC.NS", "5d", "5m")
    tok = data_fetch._PINNED_FRAMES.set({key: (time.time() - 250, df)})  # older than 180 s, younger than one bar
    try:
        with patch.object(data_fetch.yf, "download", side_effect=AssertionError("must not refetch")):
            assert data_fetch.fetch_ohlc(*key)["Close"].iloc[0] == 1.0
    finally:
        data_fetch._PINNED_FRAMES.reset(tok)


def test_pinned_frame_older_than_a_bar_is_not_used():
    key = ("ABC.NS", "5d", "5m")
    tok = data_fetch._PINNED_FRAMES.set({key: (time.time() - 301, pd.DataFrame({"Close": [1.0]}))})
    calls = []
    try:
        with patch.object(data_fetch.yf, "download", side_effect=lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(RuntimeError("x"))):
            try:
                data_fetch.fetch_ohlc(*key)
            except Exception:
                pass
    finally:
        data_fetch._PINNED_FRAMES.reset(tok)
    assert calls, "an expired pin must fall through to a fresh fetch"


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    main.DB_PATH = path
    main.init_db()


def test_today_pnl_memo_reused_until_a_trade_row_changes():
    _fresh_db()
    calls = []
    real = main._today_realized_pnl_uncached
    with patch.object(main, "_today_realized_pnl_uncached", side_effect=lambda c, s: calls.append(1) or real(c, s)):
        with closing(main.get_db()) as conn:
            a = main.today_realized_pnl(conn, 0.0)
            b = main.today_realized_pnl(conn, 0.0)
            assert a == b and len(calls) == 1
            conn.execute("INSERT INTO short_trades_closed (ts, symbol, qty, entry_price, exit_price, pnl_inr) VALUES (?, 'X.NS', 1, 10, 15, -5.0)", (time.time(),))
            conn.commit()
            main.today_realized_pnl(conn, 0.0)
            assert len(calls) == 2, "a new closed trade must force a fresh figure"
            main._TODAY_PNL_MEMO["v"] = (main._TODAY_PNL_MEMO["v"][0], time.time() - 10, 123.0)
            main.today_realized_pnl(conn, 0.0)
            assert len(calls) == 3, "the memo expires after TODAY_PNL_MEMO_SECONDS"


def test_upstash_totals_memo_exact_after_meter():
    main._upstash_meter("fam:a", 100, "get")
    _, b1, o1 = main._upstash_usage_totals()
    _, b2, _ = main._upstash_usage_totals()
    assert b1 == b2
    main._upstash_meter("fam:a", 50, "set")
    _, b3, o3 = main._upstash_usage_totals()
    assert b3 == b1 + 50 and o3 == o1 + 1
