"""B-2113 (22-Dec, 38 of 38 index paper trades lost): the index and MCX engines read a bar that was still forming at the
download as finished, sold at an 18-minute-old price and saw 1h entries 47 minutes late."""
import datetime as dt
import time

import pandas as pd
import pytest

import index_intraday as ii
import main
import mcx_intraday as mi

DAY = dt.datetime(2026, 12, 22)


def at(h, m, s=0):
    return DAY.replace(hour=h, minute=m, second=s)


class Feed:
    """Yahoo as seen at `now`: 5m bars whose newest one is still forming. Price = minutes since midnight."""
    def __init__(self, open_min, tf_min):
        self.open_min, self.tf, self.now, self.calls = open_min, tf_min, None, 0

    def __call__(self, sym, tf):
        self.calls += 1
        n = self.now.hour * 60 + self.now.minute + self.now.second / 60
        idx, rows = [], []
        for back in (1, 0):  # a full day before, then today so far
            m = self.open_min
            while m < (n if back == 0 else 15 * 60 + 30):
                end = min(m + self.tf, n if back == 0 else 1e9)
                idx.append(DAY - dt.timedelta(days=back) + dt.timedelta(minutes=m))
                rows.append((float(m), float(end), float(m), float(end), 0.0))
                m += self.tf
        return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close", "Volume"], index=pd.DatetimeIndex(idx))


ENG = {"idx": (main._idx_ip_step, "_idx_ip_frame", ii, main._IDX_IP_FRAME_CACHE, main._IDX_IP_SEEN, main._IDX_IP_DECIDED,
               "index_intraday_paper_trades", "^NSEI", 9 * 60 + 15, "_idx_ip"),
       "mcx": (main._mcx_ip_step, "_mcx_ip_frame", mi, main._MCX_IP_FRAME_CACHE, main._MCX_IP_SEEN, main._MCX_IP_DECIDED,
               "mcx_intraday_paper_trades", "GC=F", 9 * 60, "_mcx_ip")}


@pytest.fixture(params=["idx", "mcx"])
def eng(request, monkeypatch, tmp_path):
    return _setup(request.param, monkeypatch, tmp_path)


def _setup(name, monkeypatch, tmp_path, tf="5m", fire=lambda ts: False):
    step, frame, mod, cache, seen, decided, table, sym, open_min, pre = ENG[name]
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / f"{name}{tf}.db"))
    main.init_db()
    for d in (cache, seen, decided, main._IP_FRAME_AT):
        d.clear()
    feed = Feed(open_min, ii.BAR_MIN[tf])
    cell = {"tag": f"a__b__long__{tf}__atr1__v1", "family": "a", "variant": "b", "sym": "nifty", "symbol": sym, "dir": "long",
            "tf": tf, "category": "buy", "atr_k": 1.0, "exit": "base", "pooled_pfnet": 1.1}
    seen_bars = []

    def evaluate(specs, c, comp):
        seen_bars.append((str(comp.index[-1])[11:16], float(comp["Close"].iloc[-1])))
        return fire(comp.index[-1]), comp, None
    monkeypatch.setattr(main, frame, feed)
    monkeypatch.setattr(mod, "load_cells", lambda path=None: [cell])
    monkeypatch.setattr(mod, "evaluate", evaluate)
    monkeypatch.setattr(mod, "atr_last", lambda *a: 500.0)
    monkeypatch.setattr(mod.sweep(), "MIN_BARS", 1)
    monkeypatch.setattr(main, "_IDX_IP_SPECS", {})
    monkeypatch.setattr(main, "_MCX_IP_SPECS", {})
    for f in ("_real_open", "_real_close"):
        monkeypatch.setattr(main, pre + f, lambda *a, **k: None)

    def run(h, m, s=20):
        feed.now = at(h, m, s)
        with main.closing(main.get_db()) as c:
            step(c, now=feed.now)

    def rows():
        with main.closing(main.get_db()) as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM {table}")]
    return type("E", (), dict(run=staticmethod(run), rows=staticmethod(rows), feed=feed, bars=seen_bars, tf=tf))


def test_a_bar_is_judged_only_with_its_final_price(eng):
    for m in range(0, 21):
        eng.run(12, m)
    assert eng.bars, "nothing was judged"
    for start, close in eng.bars:
        h, m = map(int, start.split(":"))
        assert close == h * 60 + m + 5 or start == "15:25"  # a full 5 minutes, never the first two
    assert eng.feed.calls <= 6  # still one download per bar


def test_index_1h_entry_is_taken_two_minutes_after_the_bar_not_47(monkeypatch, tmp_path):
    e = _setup("idx", monkeypatch, tmp_path, "1h", fire=lambda ts: str(ts)[5:16] == "12-22 11:15")
    opened = None
    for h, m in [(11, 30), (12, 5), (12, 14), (12, 15), (12, 16), (12, 17), (12, 18), (13, 3)]:
        e.run(h, m)
        if opened is None and e.rows():
            opened = (h, m)
    assert opened == (12, 17) and e.rows()[0]["entry_px"] == 12 * 60 + 15


def test_mcx_1h_and_4h_are_read_when_yahoos_half_hour_bar_closes(monkeypatch, tmp_path):
    """B-2242: Yahoo's hourly commodity bars start at hh:30 IST; the entry came 33 minutes after the bar's end."""
    monkeypatch.setitem(ENG, "mcx", ENG["mcx"][:8] + (9 * 60 + 30, "_mcx_ip"))
    e = _setup("mcx", monkeypatch, tmp_path, "1h", fire=lambda ts: str(ts)[5:16] == "12-22 11:30")
    opened = None
    for h, m in [(11, 33), (12, 2), (12, 29), (12, 31), (12, 32), (12, 33), (13, 2)]:
        e.run(h, m)
        if opened is None and e.rows():
            opened = (h, m)
    assert opened == (12, 32) and e.rows()[0]["entry_px"] == 12 * 60 + 30 and e.feed.calls <= 3


def test_index_clock_sell_uses_the_price_of_that_minute(monkeypatch, tmp_path):
    e = _setup("idx", monkeypatch, tmp_path, "1d", fire=lambda ts: False)
    monkeypatch.setattr(main, "_idx_ip_completed", lambda df, tf, until: df[df.index < DAY])
    with main.closing(main.get_db()) as c:
        c.execute("INSERT INTO index_intraday_paper_trades (tag, symbol, direction, tf, status, sig_bar_ts, entry_bar_ts, opened_ts, "
                  "entry_px, stop_px, state_json, last_bar_ts, last_px) VALUES ('a__b__long__1d__atr1__v1', '^NSEI', 'long', '1d', "
                  "'open', '2026-12-21 00:00:00', '2026-12-22 00:00:00', 1, 900, 1, "
                  "'{\"e\": 900, \"R\": 899, \"stop\": 1, \"tgt\": null, \"best\": 900, \"bars\": 0}', '2026-12-22 09:15:00', 900)")
        c.commit()
    e.feed.tf = 60
    e.run(15, 2)
    e.run(15, 21)
    r = e.rows()[0]
    assert r["status"] == "closed" and r["exit_px"] == pytest.approx(15 * 60 + 21, abs=1)  # was 15:02's price


def test_data_older_than_the_bucket_is_asked_again(monkeypatch):
    calls, cache = [], {}
    monkeypatch.setitem(main._DATA_CACHE, ("S", "p", "i"), (time.time() - 170, None))  # another caller's download, 3 min old
    args = (cache, "S", "5m", at(12, 7, 30), *main._ip_bar_bucket(at(12, 7, 30), 5, 555), lambda s, t: calls.append(1) or "df",
            ("S", "p", "i"))
    main._ip_frame_cached(*args)
    main._ip_frame_cached(*args)
    assert len(calls) == 2 and main._ip_seen_until("S", "5m", at(12, 8), True) < at(12, 5)
    monkeypatch.setitem(main._DATA_CACHE, ("S", "p", "i"), (time.time(), None))
    main._ip_frame_cached(*args)
    main._ip_frame_cached(*args)
    assert len(calls) == 3


def test_buckets_follow_the_bar_grid():
    b = main._ip_bar_bucket
    assert b(at(12, 16), 60, 555)[0] != b(at(12, 17), 60, 555)[0] == b(at(13, 16), 60, 555)[0]
    assert b(at(9, 16), 60, 555) == ("2026-12-22:pre", 0) and b(at(9, 17), 60, 555) == ("2026-12-22:0", 557)
    assert b(at(15, 20), 60, 555, 920) == ("2026-12-22:flat", 920) and b(at(13, 17), 240, 555)[1] == 13 * 60 + 17
