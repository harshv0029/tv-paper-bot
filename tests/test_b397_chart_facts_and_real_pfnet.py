"""B-397: each executed trade keeps the chart values of the last close before it, and the strategy lookup shows its own real result."""
import time
from contextlib import closing

import numpy as np
import pandas as pd
import pytest

import main
import trend_flags as tf


def frame(n=300, end="2026-12-22"):
    d = pd.bdate_range(end=end, periods=n)
    c = 1000 + 2.0 * np.arange(n) + 5 * np.sin(np.arange(n))
    v = np.full(n, 1000.0)
    v[-1] = 2500.0
    return pd.DataFrame({"Date": d, "Open": c, "High": c + 10, "Low": c - 10, "Close": c, "Volume": v})


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    main.init_db()
    with closing(main.get_db()) as c:
        yield c


def test_facts_use_only_bars_before_the_trade_day():
    df = frame()
    f = tf.flag_for_day(df, "2026-12-23")
    assert f["vol_ratio"] == 2.5 and 50 < f["rsi14"] <= 100 and f["atr_pct"] > 0
    assert f["from_high20"] < 0 and f["from_high250"] == f["from_high20"] and f["from_avg200"] > 0
    df.loc[df.Date >= "2026-12-22", ["High", "Low", "Close", "Volume"]] = 1.0
    g = tf.flag_for_day(df, "2026-12-22")
    assert g["vol_ratio"] == 1.0 and g["close"] > 1000
    assert "from_avg200" not in tf.flag_for_day(frame(100), "2026-12-23")


def test_facts_text_is_plain_and_skips_missing_values():
    t = tf.facts_text({"state": "up", "rsi14": 61.4, "atr_pct": 2.31, "vol_ratio": None, "from_high20": -1.2})
    assert t == "uptrend, RSI 14 61, daily range 2.3% of price, -1.2% from the 20-day high"
    assert tf.facts_text({"state": "unknown"}) is None


def test_an_old_table_gets_the_columns_and_the_collector_fills_them(conn):
    conn.execute("DROP TABLE trend_day_flags")
    conn.execute("CREATE TABLE trend_day_flags (day TEXT NOT NULL, symbol TEXT NOT NULL, state TEXT NOT NULL, bars INTEGER, close REAL, "
                 "ema_fast REAL, ema_slow REAL, ema_slow_prev REAL, adx REAL, computed_ts REAL, PRIMARY KEY (day, symbol))")
    conn.execute("INSERT INTO trend_day_flags (day, symbol, state) VALUES ('2026-12-01', 'OLD.NS', 'up')")
    conn.commit()
    main.init_db()
    conn.execute("INSERT INTO trades (ts, symbol, action, qty, price, fx_to_inr, strategy) VALUES (?, 'TCS.NS', 'buy', 1, 100, 1, 'x')", (time.time(),))
    conn.commit()
    day = main.ist_now().strftime("%Y-%m-%d")
    end = (pd.Timestamp(day) - pd.offsets.BDay(1)).strftime("%Y-%m-%d")
    out = tf.collect(conn, lambda s: frame(end=end), main._trend_flags_index_map(), time.time() - 86400)
    row = conn.execute("SELECT * FROM trend_day_flags WHERE symbol = 'TCS.NS'").fetchone()
    assert out["stored"] == 1 and row["vol_ratio"] == 2.5 and row["rsi14"] is not None
    assert conn.execute("SELECT rsi14 FROM trend_day_flags WHERE symbol = 'OLD.NS'").fetchone()[0] is None
    t = tf.joined(conn, main._trend_flags_index_map(), time.time() - 86400)["trades"][0]
    assert t["at_entry"].startswith("uptrend, RSI 14")


def test_strategy_lookup_shows_real_result(monkeypatch):
    name = next(iter(set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())))
    monkeypatch.setitem(main._UPDATED_PFNET_STATUS, "rows", {name: {"real_n": 5, "real_win_pct": 3.0, "real_loss_pct": 2.0},
                                                             "gone": {"real_n": 1, "real_win_pct": 1.0, "real_loss_pct": 0.0}})
    info = main.strategy_info(wired=1)
    assert info[name]["real_n"] == 5 and info[name]["real_pfnet"] == 1.5 and "gone" not in info


def test_record_only():
    src = open(main.__file__).read()
    assert src.count("facts_text(") == 1  # one display use, no entry, sizing or exit path reads the facts
