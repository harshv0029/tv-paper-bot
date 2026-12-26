"""B-1896 A2: books 7-12 same-day cells and multi-day shorts on paper (book_paper.py). A stop from entry is a must (user 23-Dec-2026)."""
import datetime as dt
import inspect
import os
import sys

import numpy as np
import pandas as pd
import pytest

import book_paper as K
import book_panel as BP
import book789
import main
import strategy_registry as sr
from tests.test_b1896_a2_panel import _frames

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import book789_main_replay_job as job  # noqa: E402



@pytest.fixture
def live_cost(monkeypatch):
    monkeypatch.setattr(sr, "PRODUCT_COST_PCT", {"equity_intraday": 0.10, "equity_swing": 0.35})     # conftest empties the table
    monkeypatch.setattr(K, "_CELLS", {})


PAIRS = [(k, x) for k in (0.5, 1.5, 4.0) for x in book789.EXITS_EXT]


def _slow(f, p, j, sg, side, flat, k, ex, hold):
    """The replay's own bar-by-bar walk with the square-off mask as its day-end flag."""
    a = p.T - p.n[j]
    pre = {"sig": np.where(flat[a:, j], 0, sg["sig"][a:, j]), "atr": BP.atr14(p)[a:, j], "xl": sg["xl"][a:, j], "xs": sg["xs"][a:, j], "eod": flat[a:, j]}
    bars = {x: f[x].to_numpy(float) for x in ("Open", "High", "Low", "Close")}
    got = job.walk(main, bars, pre, k, 1 if side == "long" else -1, hold, ex)
    return [(e, xi, round(g, 10)) for e, xi, g, why in got if why != "data_end"]


@pytest.mark.parametrize("tf,side", [("15m", "long"), ("15m", "short"), ("1d", "short"), ("1d", "long")])
def test_trades_equal_the_replay_walk(tf, side, monkeypatch):
    monkeypatch.setitem(K.CUTOFF_MIN, side, 24 * 60)                 # the entry cut-off has its own test
    frames, bench = _frames(tf, n=560, S=3)
    p = BP.Panel(frames, tf, 10 ** 6, bench)
    flat, n = K.flat_mask(p, side), 0
    for key in (("ltcm_relval", "converge", 2.0), ("afml_cusum", "rev", 2.0)):
        sg = BP.signals(p, *key)
        rows = [(f"{k}{x}", k, x, book789.HOLD[tf]) for k, x in PAIRS]
        i, j, px, xb, taken = K.key_trades(p, sg, side, rows)
        g = K.net_pct(p, side, i, j, px) / 100
        for col, s in enumerate(p.syms):
            a = p.T - p.n[col]
            for c, (k, ex) in enumerate(PAIRS):
                on = np.flatnonzero((j == col) & taken[:, c] & (xb[:, c] >= 0))
                fast = [(int(i[e]) + 1 - a, int(xb[e, c]) - a, round(float(g[e, c]), 10)) for e in on]
                slow = _slow(frames[s], p, col, sg, side, flat, k, ex, book789.HOLD[tf])
                cut = p.T - a - 1 if len(fast) == len(slow) else max((x[0] for x in slow), default=0)
                assert [x for x in fast if x[0] < cut] == [x for x in slow if x[0] < cut], (key, s, k, ex)
                n += len(slow)
    assert n > 300


def test_every_wired_variant_has_a_stop_from_entry(live_cost):
    """User 23-Dec-2026: "SL is must have"."""
    every = {t: main._book_parse_tag(t) for t in K.tags(main)}
    assert len(every) > 2500 and [t for t, c in every.items() if not K.has_stop(c)] == []
    for t, c in list(main.BOOK_DAILY_CELLS.items()) + list(main.BOOK_BARS_CELLS.items()):
        assert K.has_stop(c), t
    # and in the calculation: a price running away leaves every pair at its stop, none open
    for side, step in (("long", 0.97), ("short", 1.03)):
        c = np.r_[np.full(200, 100.0), 100 * step ** np.arange(1, 60)]
        f = pd.DataFrame({"Open": np.r_[100, c[:-1]], "High": np.maximum(c, np.r_[100, c[:-1]]) + 1, "Low": np.minimum(c, np.r_[100, c[:-1]]) - 1, "Close": c,
                          "Volume": 1.0}, index=pd.bdate_range("2024-01-01", periods=len(c)))
        p = BP.Panel({"A": f}, "1d", 10 ** 6)
        pairs = [(k, x) for k in book789.ATR_KS_EXT for x in book789.EXITS_EXT]
        none = np.zeros(p.c.shape, bool)
        px, xb = K.outcomes(p, none, none, np.array([199]), np.array([0]), side, [k for k, _ in pairs], [x for _, x in pairs], 50)
        assert (xb > 0).all() and (xb < 199 + 25).all() and (K.net_pct(p, side, np.array([199]), np.array([0]), px) < 0).all()


def test_a_cell_without_a_stop_is_not_wired(monkeypatch):
    good = main._book_parse_tag("afml_ffd__revert__short__5m__atr2d5_d0d3_exitfixed_hold40__v1")
    bad = (*good[:6], 0.0, *good[7:])
    assert K.has_stop(good) and not K.has_stop(bad)
    monkeypatch.setattr(K, "_CELLS", {})
    monkeypatch.setattr(main, "_book_cells_for", lambda tfs, d: {"good": good, "bad": bad} if (tfs, d) == (("5m",), "short") else {})
    assert K.tags(main) == {"good"}


def test_every_owed_registry_row_is_wired_here(live_cost):
    owed = {s.name for s in sr.REGISTRY if s.source in ("book789.py", "book1012.py") and s.is_wired()} - set(main.BOOK_DAILY_CELLS) - set(main.BOOK_BARS_CELLS)
    assert owed == K.tags(main)


@pytest.mark.parametrize("side,category", [("long", "buy"), ("short", "short_sell")])
def test_coverage_line_per_category(side, category, live_cost):
    """buy = 5m / 15m; short = 1m / 5m / 15m same-day + 1h / 4h / 1d paper; swing buys (1h / 4h / 1d) stay in the swing engine;
    futures, options, MCX, currency, bidirectional: no books 7-12 cell exists."""
    mine = {t for (tf, d), g in K.cells(main).items() if d == side for v in g.values() for t, *_ in v}
    cats = {s.categories[0].value for s in sr.REGISTRY if s.name in mine}
    assert mine and cats == {category}


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "k.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set(K.TABLES))
    for k, v in {"running": False, "last_error": None, "last_try": 0.0, "tries": [None, 0], "last": None}.items():
        monkeypatch.setitem(K.HEALTH, k, v)
    with main.closing(main.get_db()) as c:
        yield c


CELLS = {("15m", "short"): {("afml_cusum", "rev", 2.0): [("s15", 1.5, "fixed", 40), ("s15b", 4.0, "trail", 40)]},
         ("1d", "short"): {("afml_cusum", "rev", 2.0): [("d1", 1.5, "tgt1r", 20)]}}


@pytest.fixture
def market(db, monkeypatch):
    """12 stocks; days = the weekdays of the made-up candles."""
    a, bench = _frames("15m", n=750, S=5)
    b, _ = _frames("1d", n=750, S=5)
    for f in b.values():
        f.index = pd.bdate_range(end=max(x.index[-1] for x in a.values()).normalize(), periods=len(f))
    monkeypatch.setattr(K, "_CELLS", CELLS)
    monkeypatch.setattr(main, "SWING_WATCHLIST", sorted(a))
    monkeypatch.setattr(main, "is_nse_trading_day", lambda d=None: pd.Timestamp(d).dayofweek < 5)
    monkeypatch.setattr(K, "load", lambda m, s, need, day: {} if s not in a else {
        "15m": a[s][a[s].index < pd.Timestamp(day) + pd.Timedelta(days=1)], "1d": b[s][b[s].index < pd.Timestamp(day)]})
    days = sorted({str(x.date()) for x in a["S0"].index})
    return db, days


def _stats(c):
    return {r["tag"]: tuple(r)[1:8] for r in c.execute(f"SELECT * FROM {K.STATS} ORDER BY tag")}


def test_day_by_day_and_catch_up(market):
    """The totals of ten daily passes, a repeated pass changes nothing, and missed days are caught up to the same totals."""
    c, days = market
    for d in days[-10:]:
        assert K.run_day(main, c, d)["status"] == "done"
    one = _stats(c)
    assert set(one) == {"s15", "s15b", "d1"} and all(v[0] > 0 for v in one.values()) and sum(v[0] for v in one.values()) > 50
    assert K.run_day(main, c, days[-1])["status"] == "already done" and _stats(c) == one
    assert c.execute(f"SELECT COUNT(*) FROM {K.EVENTS} WHERE tf = '15m' AND still_open = 1").fetchone()[0] == 0        # same day
    for t in K.TABLES:
        c.execute(f"DELETE FROM {t}")
    K.run_day(main, c, days[-10])
    K.run_day(main, c, days[-1])                                       # nine days missed
    two = _stats(c)
    assert {t: v[:2] for t, v in two.items()} == {t: v[:2] for t, v in one.items()}
    np.testing.assert_allclose([v[2:6] for v in two.values()], [v[2:6] for v in one.values()], atol=0.01)


def test_same_day_trades_are_out_at_the_square_off_and_enter_before_the_cut_off(market):
    c, days = market
    K.run_day(main, c, days[-1])
    ev = [dict(r) for r in c.execute(f"SELECT * FROM {K.EVENTS} WHERE tf = '15m'")]
    assert len(ev) == 1 and ev[0]["symbol"].endswith(" signals") and ev[0]["cells"] == sum(v[0] for t, v in _stats(c).items() if t != "d1")
    a, _ = _frames("15m", n=750, S=5)
    q = BP.Panel(a, "15m", 1000)
    i, j, *_ = K.key_trades(q, BP.signals(q, "afml_cusum", "rev", 2.0), "short", CELLS[("15m", "short")][("afml_cusum", "rev", 2.0)])
    assert len(i) > 50 and max(str(pd.Timestamp(x))[11:16] for x in q.ts[i + 1, j]) < "14:45"
    f, _ = _frames("15m", n=525, S=1)
    p = BP.Panel(f, "15m", 1000)
    fl = {s: K.flat_mask(p, s)[:25, 0] for s in ("short", "long")}
    at = lambda s: str(pd.Timestamp(p.ts[int(np.argmax(fl[s])), 0]))[11:16]  # noqa: E731
    assert at("short") == "14:45" and at("long") == "15:00"            # the bars that contain 14:50 and 15:10


def test_too_few_candles_writes_nothing_and_is_tried_again(market, monkeypatch):
    c, days = market
    monkeypatch.setattr(K, "load", lambda *a: {})
    out = K.run_day(main, c, days[-1])
    assert out["status"] == "incomplete" and all(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0 for t in K.TABLES)
    now = dt.datetime(2026, 12, 23, 15, 40)
    assert K.due(main, now) == "2026-12-23"
    K.HEALTH["tries"] = ["2026-12-23", K.TRIES]
    assert K.due(main, now) is None


def test_runs_only_after_the_close_on_a_trading_day_with_restored_tables(db, monkeypatch):
    monkeypatch.setattr(main, "is_nse_trading_day", lambda d=None: pd.Timestamp(d).dayofweek < 5)
    at = lambda *x: dt.datetime(2026, 12, *x)  # noqa: E731
    assert K.due(main, at(23, 15, 32)) == "2026-12-23"
    assert K.due(main, at(23, 15, 31)) is None and K.due(main, at(26, 16, 0)) is None
    monkeypatch.setattr(main, "_git_tier_hydrated", {K.STATS})
    assert K.due(main, at(23, 15, 40)) is None


def test_totals_come_back_after_a_wipe(market, monkeypatch, tmp_path):
    """No Upstash traffic; the 5-minute git sync keeps the tables and an empty database reads them back before any new pass."""
    c, days = market
    K.run_day(main, c, days[-2])
    saved = {t: {"rows": [dict(r) for r in c.execute(f"SELECT * FROM {t}")]} for t in K.TABLES}
    assert all(saved[t]["rows"] for t in K.TABLES)
    yml = open(".github/workflows/table-git-sync.yml").read()
    for t in K.TABLES:
        assert t in main._GENERIC_MIRROR_GIT_TIER and t not in main._GENERIC_MIRROR_UPSTASH_TABLES and t in yml
        assert main.table_export_endpoint(t)["rows"] == saved[t]["rows"]
    before = _stats(c)
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "wiped.db"))
    main.init_db()
    monkeypatch.setattr(main, "_git_tier_hydrated", set())
    monkeypatch.setattr(main, "_GENERIC_MIRROR_GIT_TIER", K.TABLES)

    class R:
        status_code = 200

        def __init__(self, t):
            self.t = t

        def raise_for_status(self):
            pass

        def json(self):
            return saved[self.t]
    monkeypatch.setattr(main, "_git_table_download", lambda url: R(url.rsplit("/", 1)[1][:-5]))
    assert main.hydrate_git_tier_tables() == 3
    with main.closing(main.get_db()) as c2:
        assert _stats(c2) == before
        assert K.run_day(main, c2, days[-2])["status"] == "already done"
        assert K.run_day(main, c2, days[-1])["status"] == "done" and sum(v[0] for v in _stats(c2).values()) > sum(v[0] for v in before.values())


def test_paper_only(market, monkeypatch):
    c, days = market
    names = [n for n, f in vars(main).items() if inspect.isfunction(f) and ("place" in n or "_real_" in n or "kotak" in n.lower())]

    def boom(*a, **k):
        raise AssertionError("a real-order function was reached")
    for n in names:
        monkeypatch.setattr(main, n, boom)
    before = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("trades", "signal_state", "signal_state_short", "real_trades", "positions")}
    K.run_day(main, c, days[-1])
    assert before == {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before}


def test_every_real_gate_refuses_every_tag(live_cost):
    mine = K.tags(main)
    assert not mine & (set(main._STRATEGY_TAG_TO_REGISTRY_NAME) | set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values()))
    assert main._viability_verdict(next(iter(mine)), check_switch=False) == (False, "unmapped_tag")


def test_report(market):
    c, days = market
    K.run_day(main, c, days[-1])
    r = main.book_paper_report()
    assert r["paper_only"] and r["cells_total"] == 3 and len(r["runs"]) == 2 and r["best"][0]["trades"] and r["signals"]


def test_load_reads_each_source_once_and_leaves_no_big_frame_behind(monkeypatch):
    """Yahoo-shaped downloads (UTC dates, a bar still forming) become naive IST frames up to the day asked for."""
    calls = []

    def bars(start, end, freq):
        d = pd.date_range(start, end, freq=freq, tz="Asia/Kolkata")
        d = d[(d.dayofweek < 5) & (d.hour * 60 + d.minute >= 555) & (d.hour * 60 + d.minute < 930)] if freq != "1D" else d[d.dayofweek < 5]
        return pd.DataFrame({"Date": d.tz_convert("UTC") if freq != "1D" else d.tz_localize(None), "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 5.0})

    def fetch(sym, period, iv):
        calls.append(iv)
        f = {"5m": bars("2026-11-23", "2026-12-23 15:30", "5min"), "1h": bars("2026-07-27 00:15", "2026-12-23 15:30", "60min"),
             "1d": bars("2024-12-23", "2026-12-23", "1D"), "1m": bars("2026-12-22", "2026-12-23 15:30", "1min")}[iv]
        main.data_fetch._DATA_CACHE[(sym, period, iv)] = (0.0, f)
        return f
    monkeypatch.setattr(main, "fetch_ohlc", fetch)
    monkeypatch.setattr(main, "ist_now", lambda: dt.datetime(2026, 12, 23, 15, 40))
    out = K.load(main, "X.NS", {"1m", "5m", "15m", "1h", "4h", "1d"}, "2026-12-23")
    assert sorted(calls) == ["1d", "1h", "1m", "5m"] and not [k for k in main.data_fetch._DATA_CACHE if k[0] == "X.NS"]
    last = {tf: str(f.index[-1])[:16] for tf, f in out.items()}
    assert last == {"1m": "2026-12-23 15:29", "5m": "2026-12-23 15:25", "15m": "2026-12-23 15:15", "1h": "2026-12-22 15:15", "4h": "2026-12-22 12:15",
                    "1d": "2026-12-22 00:00"}
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a: 1 / 0)
    assert K.load(main, "X.NS", {"5m"}, "2026-12-23") == {}
