"""B-2076..B-2081 paper wiring (user 2026-12-22): Views 7, 8 and 9 IV / VIX cells. Same signals and exits as the research
script, prior-day VIX only, same-day exit, restore after a wipe, and no path to a real order."""
import ast
import datetime as dt
import json
import os
import re
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import b2075_iv_families as R  # noqa: E402
import fno_iv_families as F  # noqa: E402
import fno_iv_paper as ivp  # noqa: E402
import fno_multileg as fml  # noqa: E402
import main  # noqa: E402

DAY = dt.date(2026, 12, 22)  # Tuesday: NIFTY weekly expiry
TS0 = 1_800_000_000.0
CELLS = F.V7_DEBIT + F.V7_CONDOR + F.V8 + F.V9


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "iv.db"))
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: None)
    monkeypatch.setattr(main, "_IDX_IP_FRAME_CACHE", {})
    monkeypatch.setattr(main, "_FNO_IDX_HIST", {})
    monkeypatch.setattr(main, "_FNO_KOTAK_SPOT_CACHE", {})
    monkeypatch.setattr(main, "_FNO_FUT_SKIPS", [])
    monkeypatch.setattr(ivp, "_ST", {"day": None, "done": {}, "why": {}, "rows": {}})
    monkeypatch.setattr(ivp, "_VIX", {"closes": {"2026-12-18": 13.39, "2026-12-21": 13.0}, "retry_at": 0.0})


def at(h, m):
    return dt.datetime(2026, 12, 22, h, m)


def frame(now, extra=(), base=26000.0):
    """5m index frame: a rising previous session (EMA9 stays above EMA21, so no cross), a 25980-26020 opening range, then
    `extra` closes from 09:45."""
    rows = []
    for d in (dt.date(2026, 12, 21), DAY):
        t = dt.datetime.combine(d, dt.time(9, 15))
        px = [base - 2 * (74 - i) for i in range(75)] if d < DAY else [base] * 6 + list(extra)
        for c in px:
            rows.append((t, c, max(c, base + 20) if d == DAY else c + 20, min(c, base - 20) if d == DAY else c - 20, c))
            t += dt.timedelta(minutes=5)
    rows.append((t, 0.0, 0.0, 0.0, 0.0))  # the forming bar: must never be read
    df = pd.DataFrame(rows, columns=["d", "Open", "High", "Low", "Close"]).set_index("d")
    main._IDX_IP_FRAME_CACHE[("^NSEI", "5m")] = (f"{now:%Y-%m-%d}:1", df)
    return df


def live(px, now_ts=TS0):
    main._FNO_IDX_HIST["NIFTY"] = [(now_ts, px)]


def chain(shift=0.0, exp="22-Dec-2026", spot=26050.0, scale=1.0):
    rows = []
    for k in range(25500, 26650, 50):
        for ot in ("CE", "PE"):
            d = (k - spot) / 50.0 * (1 if ot == "CE" else -1)
            px = 120.0 - 22 * d + shift * (1 if d < 1 else 0.5) if d < 5 else 40.0 / (d - 3)
            rows.append({"contract": f"NIFTY {exp} {k} {ot}", "strikePrice": float(k), "optionType": ot, "lastPrice": px * scale,
                         "expiryDate": exp})
    return {"NIFTY": (rows, 26050.0)}


# ---------------------------------------------------------------- selection and parity with the research
def test_cells_are_the_selected_research_rows():
    rows = {r["tag"]: r for r in json.load(open(R.OUT))["rows"]}
    assert len(F.V7_DEBIT) == 6 and len(F.V7_CONDOR) == 4 and len(F.V8) == 4 and len(F.V9) == 2
    for v in CELLS:
        r = rows[v["tag"]]
        assert r["n"] >= 30 and r["pfnet"] > 1 and r["pfnet_oos"] > 1 and r["view"] == v["view"] and r["tf"] == v["tf"]
        assert r["gate"] == v["gate"] and r["exit"] == v["ex"]
        if "k" in v:
            assert r["trigger"] == v["trig"] and r["stop"] == f"atr{R.kt(v['k'])}"

    def best(fam, key, ok=lambda r: True):
        out = {}
        for r in rows.values():
            if r["family"] == fam and r["n"] >= 30 and r["pfnet"] > 1 and (r["pfnet_oos"] or 0) > 1 and ok(r):
                out.setdefault(key(r), []).append(r)
        top = [max(g, key=lambda r: r["ret_per_day_pct"]) for g in out.values()]
        return [r["tag"] for r in sorted(top, key=lambda r: -r["ret_per_day_pct"])]
    assert best("debit", lambda r: (r["trigger"], r["tf"], re.search(r"_w(\d)__", r["tag"])[1]))[:6] == [v["tag"] for v in F.V7_DEBIT]
    assert best("condor", lambda r: (r["struct"], r["dte"], r["tf"]))[:4] == [v["tag"] for v in F.V7_CONDOR]
    assert best("fut_vixdiv", lambda r: (r["trigger"], r["tf"]), lambda r: r["gate"] == "vixdiv")[:4] == [v["tag"] for v in F.V8]
    assert best("fut_hedge_iv", lambda r: (r["trigger"], r["tf"]),
                lambda r: r["gate"] == "vixdiv" and "collar" not in r["hedge"])[:2] == [v["tag"] for v in F.V9]


@pytest.mark.parametrize("tf", ["5m", "15m", "1h"])
def test_signals_and_index_exits_equal_the_research(tf):
    rows = R.G.load(tf, "_NSEI")
    rows = rows[-1500:]
    ref, atr, days, n = R.triggers(rows, tf, dt.time(14, 45)), R.G.atr14(rows), R.by_day(rows), 0
    for trig in ("orb", "ema"):
        want = {d: (side, e, path) for d, side, e, path in ref[trig]}
        for d, idx in list(days.items())[2:]:
            got = F.day_signal(rows[:idx[-1] + 1], tf, trig)
            if d not in want:
                assert got is None, (d, trig)
                continue
            side, e, path = want[d]
            assert got == (side, e), (d, trig)
            assert abs(F.atr14(rows, e) - atr[e]) < 1e-9
            for k, ex in ((2.5, "r2"), (1.5, "atrtrail"), (4.0, "be0d5"), (1.5, "r3"), (2.5, "r1d5"), (1.0, "close")):
                px, xi = R.under_exit(rows, e, path, side, k * atr[e], ex)
                hit = F.index_exit(rows[:path[-1] + 1], rows[e][0], side, k, ex)
                if hit is None:  # nothing fired: the research closes on the last bar
                    assert xi == path[-1] and px == rows[xi][4]
                else:
                    assert hit[1] == pytest.approx(px)
                    if xi > e + 1:
                        assert F.index_exit(rows[:xi], rows[e][0], side, k, ex) is None  # not one bar earlier
                n += 1
    assert n > 50


def test_1h_bars_from_15m_and_only_when_complete():
    t = at(9, 15)
    r15 = [(t + dt.timedelta(minutes=15 * i), 1.0 + i, 5.0 + i, 0.5 - i, 2.0 + i) for i in range(6)]
    assert F.to_1h(r15) == [(t, 1.0, 8.0, -2.5, 5.0)]  # 10:15 hour has only two of its four bars
    assert len(F.to_1h(r15 + [(at(10, 45), 1, 1, 1, 1), (at(11, 0), 1, 1, 1, 9.0)])) == 2


# ---------------------------------------------------------------- gate: prior-day VIX, never today's
def test_vix_gate_rules():
    assert F.gate_skip("none", 1, None) is None
    assert F.gate_skip("vixlt15", 1, None) == F.gate_skip("vixdiv", 1, (14.0, None)) == "skipped_vix_missing"
    assert F.gate_skip("vixlt15", 1, (14.9, None)) is None and F.gate_skip("vixlt15", 1, (15.0, 0.1)) == "skipped_vix_not_below_15"
    assert F.gate_skip("vixdiv", 1, (14, -0.01)) is None and F.gate_skip("vixdiv", -1, (14, 0.01)) is None
    assert F.gate_skip("vixdiv", 1, (14, 0.01)) == F.gate_skip("vixdiv", -1, (14, -0.01)) == "skipped_vix_not_diverging"


def test_vix_prev_uses_prior_days_only_saves_once_and_restores_after_a_wipe(monkeypatch, tmp_path):
    store, sets = {}, []
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "x")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "x")
    monkeypatch.setattr(main, "_upstash_get", store.get)
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: (sets.append(k), store.__setitem__(k, v)))
    ivp._VIX["closes"] = {"2026-12-21": 13.0}
    snap = {"index_pct": {"INDIAVIX": 10.0}, "index_detail": {"INDIAVIX": {"last": 14.3}}}
    now = dt.datetime(2026, 12, 23, 10, 0)
    conn = main.get_db()
    assert ivp.vix_prev(main, conn, {}, dt.datetime(2026, 12, 22, 10, 0)) == (13.0, None)
    assert ivp.vix_prev(main, conn, {}, now) is None  # yesterday's close unknown: fail closed
    assert ivp.vix_prev(main, conn, snap, now.replace(hour=9, minute=16)) is None  # the quote may still be yesterday's
    conn.execute("INSERT INTO fno_ml_viability (slots, saved_at) VALUES ('[]', 1)")  # an open write must not block the save
    lvl, chg = ivp.vix_prev(main, conn, snap, now)
    assert lvl == 13.0 and chg == 0.0  # 14.3 is today's value: only the implied previous close is used
    ivp.vix_prev(main, conn, dict(snap, index_pct={"INDIAVIX": -50.0}), now)
    conn.close()
    assert sets == [ivp.VIX_KEY] and ivp._VIX["closes"]["2026-12-22"] == 13.0  # one write a day, never revised
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "wiped.db"))
    main.init_db()
    ivp._VIX["closes"] = None
    with main.closing(main.get_db()) as c:
        assert ivp.vix_closes(main, c)["2026-12-22"] == 13.0
        assert json.loads(c.execute("SELECT payload FROM fno_vix_closes").fetchone()[0])["2026-12-22"] == 13.0


# ---------------------------------------------------------------- View 7
def ml_rows(c, status="open"):
    return [dict(r) for r in c.execute("SELECT * FROM fno_ml_paper_trades WHERE status = ? ORDER BY id", (status,))]


def test_debit_spread_enters_on_the_break_and_exits_on_the_index_target(monkeypatch):
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    now = at(9, 53)
    frame(now, [26050.0])
    live(26052.0)
    with main.closing(main.get_db()) as c:
        ivp.view7_enter(main, c, {}, now, TS0)
        rows = {r["tag"]: r for r in ml_rows(c)}
        assert set(rows) == {v["tag"] for v in F.V7_DEBIT if v["trig"] == "orb" and v["tf"] == "5m"}
        r = rows[F.V7_DEBIT[0]["tag"]]
        assert [(lg["strike"], lg["option_type"], lg["side"]) for lg in json.loads(r["legs"])] == [
            (26050.0, "CE", 1), (26150.0, "CE", -1)]
        ivp.view7_enter(main, c, {}, now, TS0 + 30)
        ivp._ST.update(day=None)  # a restart forgets the memory, the table still blocks a second entry
        ivp.view7_enter(main, c, {}, now, TS0 + 60)
        assert len(ml_rows(c)) == 2
        assert main._fno_ml_step(c, now=now, now_ts=TS0 + 90, chains=chain(), pct={}) == []
        risk = json.loads(r["entry_meta"])["risk"]
        live(26050.0 + 2 * risk, TS0 + 120)
        main._fno_ml_step(c, now=now, now_ts=TS0 + 120, chains=chain(20), pct={})
        done = {x["tag"]: x["close_reason"] for x in ml_rows(c, "closed")}
        assert done == {F.V7_DEBIT[0]["tag"]: "index_target"}  # the atr-trail twin stays open
        live(25900.0, TS0 + 150)
        main._fno_ml_step(c, now=now, now_ts=TS0 + 150, chains=chain(-20), pct={})
        assert ml_rows(c) == [] and ml_rows(c, "closed")[1]["close_reason"] == "index_stop"


def test_same_day_flat_at_1510_even_without_bars(monkeypatch):
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    frame(at(9, 53), [26050.0])
    live(26052.0)
    with main.closing(main.get_db()) as c:
        ivp.view7_enter(main, c, {}, at(9, 53), TS0)
        c.execute("UPDATE fno_ml_paper_trades SET last_ts = ?", (TS0 + 19000,))
        main._IDX_IP_FRAME_CACHE.clear()
        main._fno_ml_step(c, now=at(15, 10), now_ts=TS0 + 19020, chains=chain(), pct={})
        assert ml_rows(c) == [] and {r["close_reason"] for r in ml_rows(c, "closed")} == {"eod_1510"}


@pytest.mark.parametrize("closes, why", [({}, "skipped_vix_missing"), ({"2026-12-18": 15.5, "2026-12-21": 15.2},
                                                                        "skipped_vix_not_below_15")])
def test_vix_missing_or_high_never_enters_the_gated_cell_and_is_logged(monkeypatch, closes, why):
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    ivp._VIX["closes"] = closes
    live(26052.0)
    gated = F.V7_DEBIT[2]
    with main.closing(main.get_db()) as c:
        for now in (at(9, 53), at(10, 5)):  # the second pass is past FRESH_MIN: a retried reason is now final
            frame(now, [26050.0])
            ivp.view7_enter(main, c, {}, now, TS0)
        assert [r["tag"] for r in ml_rows(c)] == [F.V7_DEBIT[0]["tag"]]  # the ungated cell entered
    assert main._FNO_ML_STATE[gated["tag"]]["last_skip"] == f"NIFTY {why}"
    assert ivp._ST["done"][(gated["tag"], "NIFTY")] == why


def test_stale_signal_and_yesterdays_frame_never_enter(monkeypatch):
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain())
    live(26052.0)
    with main.closing(main.get_db()) as c:
        frame(at(10, 30), [26050.0] * 8)
        ivp.view7_enter(main, c, {}, at(10, 30), TS0)
        assert ivp._ST["done"][(F.V7_DEBIT[0]["tag"], "NIFTY")] == "skipped_signal_stale"
        main._IDX_IP_FRAME_CACHE[("^NSEI", "5m")] = ("2026-12-21:1", frame(at(10, 30), [26050.0]))
        assert ivp.bars(main, "NIFTY", "5m", at(10, 30)) == []
        assert ml_rows(c) == []


def test_condor_legs_days_and_exits(monkeypatch):
    c05, fly, c1, c1d1 = F.V7_CONDOR
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain(scale=0.5))
    live(26050.0)
    with main.closing(main.get_db()) as c:
        ivp.view7_enter(main, c, {}, at(10, 14), TS0)
        assert ml_rows(c) == []
        ivp.view7_enter(main, c, {}, at(10, 15), TS0)
        got = {r["tag"]: r for r in ml_rows(c)}
        assert c05["tag"] in got and fly["tag"] in got and c1d1["tag"] not in got
        assert ivp._ST["done"][(c1d1["tag"], "NIFTY")] == "skipped_not_dte1"
        legs = [(lg["strike"], lg["option_type"], lg["side"]) for lg in json.loads(got[c05["tag"]]["legs"])]
        assert legs == [(26200.0, "CE", -1), (25900.0, "PE", -1), (26400.0, "CE", 1), (25700.0, "PE", 1)]
        r = got[c05["tag"]]
        assert r["entry_value"] < 0 and r["capital_pts"] == pytest.approx(200 + r["entry_value"])
        assert got[fly["tag"]]["stop_value"] is None and r["stop_value"] == pytest.approx(2 * r["entry_value"])
    v, m0 = fml.BY_TAG[c05["tag"]], -50.0
    assert fml.exit_reason(v, m0, -25.0, 0, TS0, TS0 + 3600, 11 * 60 + 15) == "profit_50pct_credit"
    assert fml.exit_reason(v, m0, -25.0, 0, TS0, TS0 + 3000, 11 * 60 + 5) is None  # only on an hourly close, as tested
    assert fml.exit_reason(v, m0, -100.0, 0, TS0, TS0 + 60, 11 * 60 + 5) == "loss_1x_credit"
    h = fml.BY_TAG[fly["tag"]]
    assert fml.exit_reason(h, m0, -149.0, 0, TS0, TS0 + 60, 11 * 60 + 15) is None
    assert fml.exit_reason(h, m0, -10.0, 0, TS0, TS0 + 60, 15 * 60 + 10) == "eod_1510"
    monkeypatch.setattr(main, "_fno_ml_chains", lambda ts: chain(exp="23-Dec-2026", scale=0.5))
    ivp._ST["day"] = None
    with main.closing(main.get_db()) as c:
        c.execute("DELETE FROM fno_ml_paper_trades")
        ivp.view7_enter(main, c, {}, at(10, 16), TS0)
        assert {r["tag"] for r in ml_rows(c)} == {c1d1["tag"]}


# ---------------------------------------------------------------- Views 8 and 9
FEED = {("nse_fo", "F1"): {"kind": "future", "underlying": "NIFTY", "expiry": "2026-12-29", "lot_size": 65,
                           "kotak_trading_symbol": "NIFTY26DECFUT"}}
FEED.update({("nse_fo", f"P{k}"): {"kind": "option", "underlying": "NIFTY", "right": "put", "strike": float(k), "lot_size": 65,
                                   "expiry": "2026-12-29", "kotak_trading_symbol": f"NIFTY26DEC{k}PE"} for k in range(25500, 26100, 50)})
FEED[("nse_fo", "M1")] = dict(FEED[("nse_fo", "P25800")], expiry="2027-01-26", kotak_trading_symbol="monthly")


def fut_setup(monkeypatch, px):
    import kotak_fo_candle_feed as kfc
    monkeypatch.setattr(kfc, "get_cached_fo_universe", lambda: dict(FEED))
    monkeypatch.setattr(main, "_fno_fut_price", lambda tok, now_ts, fresh_s=600: px.get(str(tok), 30.0 if str(tok)[0] == "P" else None))
    monkeypatch.setattr(F, "V9", (dict(F.V9[1], tf="5m"),))  # same cell on the 5m frame of this fixture


def test_index_future_and_25_delta_hedge_open_and_close_same_day(monkeypatch):
    px = {"F1": 26080.0}
    fut_setup(monkeypatch, px)
    now = at(9, 53)
    frame(now, [26050.0])
    live(26052.0)
    with main.closing(main.get_db()) as c:
        assert main._fno_fut_step(c, now=now, now_ts=TS0, snap={})["opened"] == 2  # VIX fell the day before: long is allowed
        rows = {r["view"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
        assert rows[8]["src_engine"] == ivp.ENGINE and rows[8]["direction"] == "long" and rows[8]["fut_entry"] == 26080.0
        assert rows[8]["opt_token"] is None and rows[9]["opt_right"] == "put" and 25500 < rows[9]["opt_strike"] < 26050
        out = main._fno_fut_step(c, now=now, now_ts=TS0 + 60, snap={})
        assert out["opened"] == 0 and out["closed"] == 0  # not closed as a stock row whose source is gone
        px["F1"] = 25700.0
        live(25700.0, TS0 + 90)
        assert main._fno_fut_step(c, now=now, now_ts=TS0 + 90, snap={})["closed"] == 2
        rows = {r["view"]: dict(r) for r in c.execute("SELECT * FROM fno_fut_paper_trades")}
        assert rows[8]["close_reason"] == rows[9]["close_reason"] == "index_stop" and rows[8]["net_inr"] < 0
    assert [v["trades"] for v in main.fno_fut_paper(view=8)["variants"]].count(1) == 1


def test_index_future_flat_at_1510_and_never_overnight(monkeypatch):
    fut_setup(monkeypatch, {"F1": 26080.0})
    frame(at(9, 53), [26050.0])
    live(26052.0)
    with main.closing(main.get_db()) as c:
        main._fno_fut_step(c, now=at(9, 53), now_ts=TS0, snap={})
        r = c.execute("SELECT * FROM fno_fut_paper_trades").fetchone()
        assert ivp.view8_exit(main, r, at(9, 58), TS0 + 30) is None
        assert ivp.view8_exit(main, r, at(15, 10), TS0 + 30) == "eod_1510"
        assert ivp.view8_exit(main, r, dt.datetime(2026, 12, 23, 9, 20), TS0 + 30) == "stale_prev_day_close"


def test_vixdiv_blocks_and_no_hedge_strike_is_logged(monkeypatch):
    fut_setup(monkeypatch, {"F1": 26080.0})
    live(26052.0)
    monkeypatch.setattr(ivp, "hedge_leg", lambda *a: None)
    with main.closing(main.get_db()) as c:
        for now in (at(9, 53), at(10, 5)):
            frame(now, [26050.0])
            main._fno_fut_step(c, now=now, now_ts=TS0, snap={})
        assert [r[0] for r in c.execute("SELECT view FROM fno_fut_paper_trades")] == [8]
        assert [s["reason"] for s in main._FNO_FUT_SKIPS] == ["skipped_no_25delta_strike"]
        ivp._ST["day"], ivp._VIX["closes"] = None, {"2026-12-18": 13.0, "2026-12-21": 13.4}
        c.execute("DELETE FROM fno_fut_paper_trades")
        frame(at(9, 53), [26050.0])
        main._fno_fut_step(c, now=at(9, 53), now_ts=TS0, snap={})
        assert c.execute("SELECT COUNT(*) FROM fno_fut_paper_trades").fetchone()[0] == 0
    assert {s["reason"] for s in main._FNO_FUT_SKIPS[1:]} == {"skipped_vix_not_diverging"}


# ---------------------------------------------------------------- paper only
def test_no_real_order_path_from_views_7_8_9():
    src = open(os.path.join(ROOT, "main.py")).read()
    lines = src.splitlines()
    fns = {n.name: "\n".join(lines[n.lineno - 1:n.end_lineno]) for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)}
    block = "\n".join(s for n, s in fns.items() if n.startswith(("_fno_ml_", "_fno_fut_")))
    block += "".join(open(os.path.join(ROOT, f)).read() for f in ("fno_iv_paper.py", "fno_iv_families.py", "fno_multileg.py",
                                                                  "fno_futhedge.py", "fno_strangle_paper.py", "fno_ratio_paper.py",
                                                                  "fno_optsale_paper.py", "fno_stkstrangle_paper.py", "fno_book_paper.py"))
    bad = r"_real_entry|_real_exit|_real_close|_real_open|place_\w*order|modify_order|cancel_order|kotak_real|_log_real|_close_real|" \
          r"real_fo_positions|real_positions|is_real_"
    one = "real = m._fno_v6_real_entry(conn, tag, variant, cand, why, now=now)"   # B-2317: View 6's holiday put, behind _fno_v6_parked
    assert block.count(one) == 1
    assert re.findall(bad, block.replace(one, "")) == []
    # no other function that reads these tables can send an order either
    readers = {n for n, s in fns.items() if re.search(r"fno_ml_paper_trades|fno_fut_paper_trades|_FNO_ML_TABLE|_FNO_FUT_TABLE", s)}
    order = re.compile(r"place_\w*order|kotak_real_\w*orders\.|_place_real|_close_real|_v6_real_e")
    assert readers and [n for n in readers - {"init_db"} if order.search(fns[n])] == []  # init_db only creates tables


def test_registry_rolls_and_tables():
    import strategy_registry as sr
    reg = {}
    for d in sr.REGISTRY:
        reg.setdefault(d.name, []).append(d)
    rolls = json.load(open(os.path.join(ROOT, "docs", "view7_rolls.json")))["rolls"]
    for v in CELLS:
        assert len(reg[v["tag"]]) == 1 and reg[v["tag"]][0].entry_fn is None and "PAPER ONLY" in reg[v["tag"]][0].notes
        assert v["view"] != 7 or v["tag"] in rolls
    assert {"fno_ml_paper_trades", "fno_fut_paper_trades"} <= set(main._GENERIC_MIRROR_TABLES)  # restore after a wipe


def test_bars_come_from_the_idx_ip_engines_real_frame_shape(monkeypatch):
    t = pd.date_range("2026-12-22 03:45", periods=9, freq="15min", tz="UTC")  # 09:15 .. 11:15 IST
    raw = pd.DataFrame({"Date": t, "Open": 1.0, "High": 3.0, "Low": 0.5, "Close": range(9), "Volume": 0})
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a: raw.copy())
    main._IDX_IP_FRAME_CACHE[("^BSESN", "15m")] = ("2026-12-22:44", main._idx_ip_frame("^BSESN", "15m"))
    b = ivp.bars(main, "SENSEX", "15m", at(11, 20))
    assert [r[0] for r in b] == [at(9, 15) + dt.timedelta(minutes=15 * i) for i in range(8)]  # the forming bar is dropped
    assert [(r[0], r[4]) for r in ivp.bars(main, "SENSEX", "1h", at(11, 20))] == [(at(9, 15), 3.0), (at(10, 15), 7.0)]
