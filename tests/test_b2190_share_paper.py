"""B-2190: the daily / weekly share rules above 1.00 trade on PAPER only, each with a stop from entry; the nightly file is checked, survives a
restart with its prices, and nothing here can reach a real order."""
import ast
import gzip
import inspect
import io
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import main
import share_paper as P
import strategy_registry as sr

sys.path.insert(0, "scripts")
import share_paper_book as B  # noqa: E402

REAL_SYNC = main.sync_generic_tables_external
IST = timezone(timedelta(hours=5, minutes=30))
DAY, NEXT = "2026-12-22", "2026-12-23"
FILE = [{"day": DAY, "tags": 2, "goes_in": ["A.NS", "B.NS"], "splits": {"A.NS": [["2026-12-10", 2.0]]}, "failed": {}},
        {"tag": "x__a__long__1d__atr2__v1", "old": [2, 1, 5.0, 1.0], "t": [{"s": "A.NS", "e": "2026-12-08", "ep": 50.0, "d": 1, "st": 45.0, "x": "2026-12-15", "g": 10.0, "r": "target"},
                                                                         {"s": "B.NS", "e": NEXT, "ep": 9.0, "d": 1, "st": 8.0, "new": 1}]},
        {"tag": "x__a__short__1d__atr2__v1", "t": [{"s": "B.NS", "e": "2026-12-21", "ep": 100.0, "d": -1, "st": 110.0, "g": 2.0}]}, {"end": 2}]


class Resp:
    def __init__(self, lines, status=200):
        self.status_code, self.raw = status, io.BytesIO(gzip.compress("".join(json.dumps(x) + "\n" for x in lines).encode()))

    def raise_for_status(self):
        assert self.status_code == 200

    def close(self):
        pass


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "s.db"))
    main.init_db()
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(main, "_SWING_LIVE_PX", {"A.NS": 101.0, "Z.NS": 5.0})
    monkeypatch.setattr(P, "SUMMARY", str(tmp_path / "sum.jsonl"))
    monkeypatch.setattr(P, "_ST", dict(P._ST, day=None, want=None, error="not read yet", retry_at=0.0, head={}, with_prices=False))
    box = SimpleNamespace(files={DAY: FILE}, asked=[])

    def get(url, **k):
        day = re.search(r"share_paper_(.+?)\.json", url)[1]
        box.asked.append(day)
        return Resp(box.files[day]) if day in box.files else Resp([], 404)
    monkeypatch.setattr(main, "requests", SimpleNamespace(get=get))
    with main.closing(main.get_db()) as c:
        box.db = c
        yield box


def at(h, m, day=23):
    return datetime(2026, 12, day, h, m, tzinfo=IST)


def test_every_wired_rule_has_a_stop():
    """User 2026-12-23: "SL is must have". By name (no rule tested without one), and at run time: a trade without a stop stops its group."""
    assert not [t for t in P.VARIANTS if "atrnone" in t or "avg1" in t]
    own_stop = r"^(morning_star_bos__|gap_and_go__swing|idea4_no_target$|order_block_delta__retest|volume_profile_poc__bounce|minervini_vcp__|gap_and_go__exitstruct|volume_profile_poc__exitstruct|order_block_delta__exitstruct)"  # 8% / base low / swing low
    import fno_paper_book as F
    day = set(json.load(open(P.TAGS_FILE))["adapters"]["index_fno"])
    assert not [t for t in P.VARIANTS if t not in day and not re.search(r"(_|__)(atr|pct)\d", t) and not re.match(own_stop + "|^spread__", t)]
    assert day and not [t for t in day if not F.has_stop(t)]
    f = SimpleNamespace(sym="A.NS", tf="1d", n=3, first=1, o=np.ones(4), c=np.ones(4), df=pd.DataFrame(index=pd.bdate_range("2026-12-18", periods=4)))
    ctx = B.Ctx.__new__(B.Ctx)
    ctx.trades = B.collections.defaultdict(list)
    for bad in (None, float("nan")):
        with pytest.raises(ValueError, match="without a stop"):
            B.Ctx.rec(ctx, "x__a__long__1d__atr2__v1", f, 2, 2, 0.0, "time", bad)
    B.Ctx.rec(ctx, "x__a__long__1d__atr2__v1", f, 2, 2, 0.01, "time", 0.9)
    assert ctx.trades["x__a__long__1d__atr2__v1"][0] == {"s": "A.NS", "sd": "2026-12-21", "e": "2026-12-22", "ep": 1.0, "d": 1, "st": 0.9, "x": "2026-12-22", "g": 1.0, "r": "time"}


def test_rules_are_registered_above_one_and_have_a_harness(monkeypatch):
    monkeypatch.setattr(sr, "PRODUCT_COST_PCT", {"equity_intraday": 0.10, "equity_swing": 0.35})  # conftest empties it
    reg = {q.name: q for q in sr.REGISTRY}
    book = json.load(open(P.TAGS_FILE))["adapters"]
    assert len(P.VARIANTS) == len(set(P.VARIANTS)) > 4000 and set(book) <= set(B.ADAPTERS)
    assert not [t for t in P.VARIANTS if t not in reg or not (sr.effective_pfnet(reg[t]) or 0) > 1]
    assert not set(P.VARIANTS) & set(main._STRATEGY_TAG_TO_REGISTRY_NAME.values())  # those run in their own engine


def test_no_way_to_a_real_order():
    import fno_paper_book
    for mod in (P, B, fno_paper_book):
        names = {n.attr for n in ast.walk(ast.parse(inspect.getsource(mod))) if isinstance(n, ast.Attribute)}
        assert not [n for n in names if "place" in n and n != "replace" or "kotak" in n.lower() or n.startswith("_maybe")]
    assert main._viability_verdict(P.VARIANTS[0], check_switch=False)[0] is False


def test_file_is_read_and_judged_at_the_bots_own_price(env):
    env.db.execute(f"INSERT INTO {P.TABLE} (day, symbol, px, ts) VALUES ('2026-12-08','A.NS',110.0,1)")  # before the 2-for-1 split: 55 today
    env.db.commit()
    P.step(main, at(9, 1), 1000.0)
    s = main._shp.status()
    assert s["ok"] and s["file_day"] == DAY and s["open"] == 1 and s["trades_at_own_price"] == 1
    a, b = (json.loads(x) for x in open(P.SUMMARY))
    assert a[:2] == ["x__a__long__1d__atr2__v1", 3] and b[5:7] == [1, 2.0]
    assert a[4] == pytest.approx(1.0 + 0.8) and a[3] == 5.0        # out at 55 = the price paid: only the 0.8% cost is lost
    page = main.share_paper_page().body.decode()
    assert "x__a__long__1d__atr2__v1" in page and "Problem" not in page and "Paper only" in page
    assert "x__a__short" not in main.share_paper_page(q="long").body.decode()


@pytest.mark.parametrize("files,why", [({}, "no file for"), ({DAY: FILE[:-1]}, "cut off"), ({DAY: FILE[:2] + FILE[3:]}, "cut off"),
                                       ({DAY: [dict(FILE[0], day="2026-12-21")] + FILE[1:]}, "file says 2026-12-21")])
def test_missing_old_or_cut_off_file_is_an_error(env, files, why):
    env.files = files
    P.step(main, at(9, 1), 1000.0)
    assert why in main.scheduler_status()["share_paper"]["error"] and not P.status()["ok"] and "Problem" in main.share_paper_page().body.decode()
    env.files = {DAY: FILE}
    P.step(main, at(9, 2), 1060.0)
    assert len(env.asked) == 1          # asked again only after ten minutes
    P.step(main, at(9, 20), 2000.0)
    assert P.status()["ok"]


def test_a_group_that_failed_in_the_night_is_named(env):
    env.files = {DAY: [dict(FILE[0], failed={"chan": "ValueError"})] + FILE[1:]}
    P.step(main, at(9, 1), 1000.0)
    assert not P.status()["ok"] and "chan" in P.status()["error"]


def test_quiet_at_the_open_then_one_price_per_stock(env):
    P.step(main, at(9, 1), 1000.0)
    P.step(main, at(9, 15), 1840.0)
    q = lambda: [tuple(r) for r in env.db.execute(f"SELECT day, symbol, px FROM {P.TABLE}")]  # noqa: E731
    assert not q()
    P.step(main, at(9, 17), 1960.0)
    main._SWING_LIVE_PX.update({"A.NS": 150.0, "B.NS": 9.5})
    P.step(main, at(9, 18), 2020.0)
    P.step(main, at(11, 0), 9000.0)
    assert q() == [(NEXT, "A.NS", 101.0), (NEXT, "B.NS", 9.5)] and P.status()["prices"] == 2


def test_day_wanted_over_a_weekend_and_in_the_evening():
    assert P.want_day(main, at(8, 0)) == DAY and P.want_day(main, at(23, 30)) == NEXT and P.want_day(main, at(12, 0, 27)) == "2026-12-24"


def test_prices_survive_a_wipe(env, monkeypatch, tmp_path):
    assert P.TABLE in main._GENERIC_MIRROR_UPSTASH_TABLES
    store = {}
    for k, v in {"UPSTASH_REDIS_REST_URL": "http://fake", "UPSTASH_REDIS_REST_TOKEN": "t", "_upstash_get": store.get, "_upstash_set": store.__setitem__,
                 "sync_generic_tables_external": REAL_SYNC, "_generic_mirror_hydrated": {P.TABLE}, "_generic_mirror_last_hash": {}, "_git_tier_hydrated": set()}.items():
        monkeypatch.setattr(main, k, v)
    env.db.execute(f"INSERT INTO {P.TABLE} (day, symbol, px, ts) VALUES (?,?,?,1)", (NEXT, "A.NS", 101.0))
    env.db.commit()
    REAL_SYNC(only=(P.TABLE,))
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "new.db"))
    main.init_db()
    main._generic_mirror_hydrated.clear()
    P.step(main, at(9, 20), 5000.0)
    assert not P.restored(main) and P.status()["prices"] == 0     # no new price before the old ones are back
    main.hydrate_generic_tables_from_external(only=(P.TABLE,))
    with main.closing(main.get_db()) as c:
        assert [tuple(r) for r in c.execute(f"SELECT day, symbol, px FROM {P.TABLE}")] == [(NEXT, "A.NS", 101.0)]


def _walk(n=400, seed=1):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.02, n)))
    o = c * (1 + rng.normal(0, .004, n))
    d = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.008, "Low": np.minimum(o, c) * .992, "Close": c, "Volume": rng.integers(1e5, 3e6, n).astype(float)},
                     index=pd.bdate_range(end=DAY, periods=n))
    return d


def test_oneil_walk_equals_its_replay():
    import oneil_replay as R
    seen = 0
    for seed in range(8):
        f = B.Frame("A.NS", _walk(seed=seed), "2020-01-01", "1d")
        ctx = SimpleNamespace(m=main)
        rs = pd.Series(95.0, f.df.index)
        for tag in ("oneil_newhigh__first__long__1d__atr2_h20_rsnone_srcmain__v1", "oneil_newhigh__first__long__1d__h20_pct8_rsnone_srcmain_tgt20__v1",
                    "oneil_newhigh__first__short__1d__atr2_h20_rsnone_srcmain__v1", "oneil_newhigh__first__long__1d__atr3_h40_rsnone_srcmain_trl1__v1"):
            sp = R.parse_tag(tag.replace("_srcmain", ""))
            want = R.replay_symbol(f.df, rs, sp, 0.0, use_main=True)
            got = list(B._oneil_walk(ctx, R, sp, f, B._oneil_signal(ctx, R, sp, f, rs, {}), main.oneil_atr14(f.h, f.l, f.c), R.CFG["1d"]))
            want = [w for w in want if w["entry_bar"] <= f.n]
            assert [(w["entry_bar"], w["held"], round(w["gross"], 9), w["reason"]) for w in want] == [(e, x - e + 1, round(g, 9), why) for e, x, g, why, _s in got]
            seen += len(got)
    assert seen > 10


def test_stop_first_and_gaps_at_the_open():
    d = pd.DataFrame({"Open": [100, 100, 100, 80.], "High": [101, 101, 130, 81], "Low": [99, 99, 89, 79], "Close": [100, 100, 120, 80], "Volume": 1.0}, index=pd.bdate_range(end=DAY, periods=4))
    f = B.Frame("A.NS", d, "2020-01-01", "1d")
    out = []
    ctx = SimpleNamespace(rec=lambda *a: out.append(a))
    dist, atr = np.full(len(f.c), .1), np.full(len(f.c), 10.0)
    both = np.r_[False, True, np.zeros(len(f.c) - 2, bool)]      # in at 100 on the third day: low 89 and high 130 on the same candle
    B._path(ctx, f, "t", both, dist, atr, 1, 5, tgt=2)
    gap = np.r_[True, np.zeros(len(f.c) - 1, bool)]
    B._path(ctx, f, "t", gap, np.full(len(f.c), .15), atr, 1, 5)
    assert out[0][2:6] == (2, 2, pytest.approx(-.1), "stop") and out[1][2:6] == (1, 3, pytest.approx(-.2), "stop")


def test_same_candles_same_file():
    ctx = SimpleNamespace(day=pd.Timestamp(DAY), start="2026-06-01", splits={}, live=["A.NS"], cost=.008, next_session=lambda: pd.Timestamp(NEXT))
    tr = {"t1": [{"s": "A.NS", "e": "2026-07-01", "x": "2026-07-05", "g": 3.0}, {"s": "A.NS", "e": NEXT, "new": 1}, {"s": "A.NS", "e": "2026-12-01", "x": "2026-12-02", "g": 1.0}]}
    head, lines = B.rows_of(ctx, tr, ["t1", "t0"])
    assert B.rows_of(ctx, {"t1": tr["t1"][::-1]}, ["t0", "t1"]) == (head, lines)
    assert head["goes_in"] == ["A.NS"] and head["tags"] == 2 and lines[1]["old"] == [1, 1, 2.2, 0.0] and len(lines[1]["t"]) == 2 and lines[0]["t"] == []


# ---- 4h / 1h / 15m / 5m rules
def fast_ctx(monkeypatch, start="2026-07-01", n=6, tf="1h"):
    import book789_main_replay_job as J
    fr = J.synthetic_frames("5m" if tf == "5m" else "1h", n)
    last = min(d.index[-1] for d in fr.values()).normalize()
    fr = {s: d[d.index < last + pd.Timedelta(days=1)] for s, d in fr.items()}
    c = B.Ctx(main, f"{last:%Y-%m-%d}", start, dict(fr), None, None, list(fr))
    c._fast["5m" if tf == "5m" else "1h"] = {**fr, "^NSEI": next(iter(fr.values()))}
    c.seen, c.splits = set(), {}
    return c, fr


def test_fast_candles_trade_as_in_the_harness(monkeypatch):
    import book789
    import book789_main_replay_job as J
    c, fr = fast_ctx(monkeypatch, n=8)
    tags = {book789.tag("afml_cusum", "mom", d, "1h", "h", 2.0, k, ex) for d in ("long", "short") for k in (1.5, 4.0) for ex in ("tgt2r", "trail")}
    B.ADAPTERS["books_7_12"](c, tags)
    assert set(c.trades) == tags
    t = min(tags)
    k, ex, _h = B._book_params(t)
    side, done = (-1 if "__short__" in t else 1), 0
    for s, f in c.frames("1h", None, 160).items():
        pre = main.book789_precompute(f.real, "1h", "afml_cusum", "mom", 2.0)
        pre = {**pre, "sig": np.where(np.arange(f.n) >= f.first, pre["sig"], 0)}
        want = [(e, x, round(g * 100, 3)) for e, x, g, why in J.walk(main, {q: f.real[q].to_numpy(float) for q in B.COLS[:4]}, pre, k, side, book789.HOLD["1h"], ex) if x < f.n - 2]
        got = [r for r in c.trades[t] if r["s"] == s]
        stamp = lambda i: pd.Timestamp(f.real.index[i])  # noqa: E731
        for (e, x, g), r in zip(want, got):
            assert r["e"] == f"{stamp(e):%Y-%m-%d}" + ("" if (stamp(e).hour, stamp(e).minute) == (9, 15) else f" {stamp(e):%H:%M}")
            assert (r["x"], r["g"]) == (f"{stamp(x):%Y-%m-%d %H:%M}", g) and r["st"] > 0
            done += 1
    assert done > 20


def test_every_candle_of_a_day_is_asked_on_its_own():
    calls = []
    m = SimpleNamespace(entry=lambda df: calls.append(df["Date"].iloc[-1]) or len(calls))
    g = B.Gate(m, ("entry",), "2026-12-22")
    for t in ("2026-12-21 15:15", "2026-12-22 09:15", "2026-12-22 10:15", "2026-12-22 10:15"):
        g.entry(pd.DataFrame({"Date": [t]}))
    assert calls == ["2026-12-22 09:15", "2026-12-22 10:15"]


def test_missing_hour_candles_fail_by_name_and_daily_rules_go_on(monkeypatch):
    c, _ = fast_ctx(monkeypatch)
    c._fast.clear()
    old = pd.DataFrame({"sym": ["SYN0.NS"], "ts": [pd.Timestamp("2026-07-02 09:15", tz="Asia/Kolkata")], "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0})
    monkeypatch.setattr("market_history.load", lambda *a: old)
    with pytest.raises(ValueError, match="only 0 of 6 stocks have 1h candles"):
        c.fast("4h")


def test_candle_cuts_of_the_two_4h_kinds(monkeypatch):
    c, _ = fast_ctx(monkeypatch)
    assert {(t.hour, t.minute) for t in c.fast("4h")["SYN0.NS"].index} == set(B.FAST["4h"])
    assert {(t.hour, t.minute) for t in c.fast("4h4")["SYN0.NS"].index} == set(B.FAST["4h4"])
    f = c.frames("4h4", None, 160)["SYN0.NS"]
    assert f.df.index[f.n].normalize() > f.df.index[f.n - 1].normalize() and f.df.index.is_monotonic_increasing


def test_kalman_noise_setting_is_read_from_the_tag(monkeypatch):
    import chan_kalman_main_replay_job as K
    asked = []
    monkeypatch.setattr(main, "chan_kalman_band_v1_precompute", lambda df, tf, z, ve: asked.append((tf, z, ve)) or {"sig": np.zeros(len(df), int), "atr": np.ones(len(df))})
    c, _ = fast_ctx(monkeypatch, n=1)
    for ve in (1e-3, 1e-4):
        t = K.make_tag("band_srcmain", "long", "1h", 2.5, ve, 2.0)
        B.ADAPTERS["kalman_v1"](c, {t})
        assert asked[-1] == ("1h", 2.0, pytest.approx(ve))


def test_triangle_slope_equals_polyfit():
    import elder_patterns_research as E
    df = _walk(400, 3)
    x = np.arange(20.0)
    old = lambda s: s.rolling(20).apply(lambda y: np.polyfit(x, y, 1)[0] * 20 / y.mean(), raw=True)  # noqa: E731
    sh, sl = old(df["High"]), old(df["Low"])
    want = (sl.abs() < 0.02) & (sh < -0.02) & (df["Close"] > df["High"].shift(1).rolling(20).max())
    assert (E.d_triangle(df, "desc")[0].to_numpy() == want.to_numpy()).all()


def test_a_tag_without_a_candle_size_does_not_stop_the_night_run():
    """B-2327: idea4_no_target has no "__"; the run of 31-Dec-2026 stopped on it before the first rule."""
    tags = [t for v in json.load(open(B.TAGS_FILE))["adapters"].values() for t in v]
    assert "idea4_no_target" in tags
    assert set(B.fast_sizes(tags)) == {p[3] for p in (t.split("__") for t in tags) if len(p) > 3 and p[3] in B.FAST} != set()
    assert B.fast_sizes(["idea4_no_target"]) == []
