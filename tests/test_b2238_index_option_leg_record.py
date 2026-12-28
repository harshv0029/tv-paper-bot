"""B-2238: an index paper trade also records the option it stands for (entry, exit, cost); a missing price is said, never made up."""
import datetime as dt
import json
import shutil
import sqlite3
import subprocess

import pytest

import main
from tests.test_b2043_index_engine import CELL, DAY, REAL_SYNC, SHORT, _db, _engine, _ohlc

T = "index_intraday_paper_trades"


def _chain(under, ce, pe):
    def leg(ot, strike, px, n):
        return {"contract": f"{under} {strike} {ot} 22-Dec-2026", "optionType": ot, "strikePrice": strike, "lastPrice": px,
                "numberOfContractsTraded": n, "expiryDate": "22-Dec-2026"}
    return [leg("CE", 26000, ce, 900), leg("CE", 26050, ce / 2, 400), leg("PE", 26000, pe, 800), leg("PE", 25950, pe / 2, 300)]


def _quotes(monkeypatch, ts, rows=None, under="NIFTY"):
    monkeypatch.setattr(main, "_FNO_ATMC_CACHE", {"ts": ts, "chains": {under: (rows, 26000)} if rows else {}})
    monkeypatch.setattr(main, "_FNO_WINGS", {})


def _trade(tmp_path, monkeypatch, cell, at_entry, at_exit, exit_day=DAY):
    df = _ohlc(seed=3)
    _engine(tmp_path, monkeypatch, cell, df, {str(df.index[20])})
    monkeypatch.setattr(main, "fetch_ohlc", lambda *a, **k: pytest.fail("no new fetch is allowed"))
    at_entry(1000.0)
    main._idx_ip_step(main.get_db(), now=DAY.replace(hour=11, minute=2), now_ts=1000.0)
    at_exit(9000.0)
    main._idx_ip_step(main.get_db(), now=exit_day.replace(hour=15, minute=21), now_ts=9000.0)
    r = dict(main.get_db().execute(f"SELECT * FROM {T} ORDER BY id").fetchone())
    assert r["status"] == "closed"
    return r


@pytest.mark.parametrize("cell,under,want,entry,exit_", [(CELL, "NIFTY", "NIFTY 26000 CE 22-Dec-2026", 100, 130),
                                                         (SHORT, "SENSEX", "SENSEX 26000 PE 22-Dec-2026", 80, 60)])
def test_the_most_traded_leg_of_the_right_side_is_recorded(tmp_path, monkeypatch, cell, under, want, entry, exit_):
    r = _trade(tmp_path, monkeypatch, cell, lambda t: _quotes(monkeypatch, t, _chain(under, 100, 80), under),
               lambda t: _quotes(monkeypatch, t, _chain(under, 130, 60), under))
    assert (r["opt_contract"], r["opt_entry_px"], r["opt_exit_px"], r["opt_status"]) == (want, entry, exit_, "priced")
    assert r["opt_cost_pct"] == main.ROUND_TRIP_COST_PCT
    assert r["opt_net_pct"] == pytest.approx((exit_ / entry - 1) * 100 - 0.8)
    s = main.index_intraday_paper()
    assert s["option_summary"]["priced"] == 1 and s["option_summary"]["avg_net_pct"] == pytest.approx(r["opt_net_pct"], abs=1e-3)
    assert s["summary"]["closed"] == 1 and s["summary"]["sum_net_pct"] == pytest.approx(r["net_pct"], abs=1e-3)  # index part unchanged


def _none(monkeypatch):
    return lambda t: _quotes(monkeypatch, t)


@pytest.mark.parametrize("stale", [False, True])
def test_no_entry_price_is_said(tmp_path, monkeypatch, stale):
    at = (lambda t: _quotes(monkeypatch, t - main.FNO_ATMC_CHAIN_MAX_AGE_S - 1, _chain("NIFTY", 100, 80))) if stale else _none(monkeypatch)
    r = _trade(tmp_path, monkeypatch, CELL, at, lambda t: _quotes(monkeypatch, t, _chain("NIFTY", 130, 60)))
    assert r["opt_status"] == "entry_price_missing"
    assert [r[c] for c in ("opt_contract", "opt_entry_px", "opt_exit_px", "opt_cost_pct", "opt_net_pct")] == [None] * 5


@pytest.mark.parametrize("next_day", [False, True])
def test_no_exit_price_is_said(tmp_path, monkeypatch, next_day):
    good = lambda t: _quotes(monkeypatch, t, _chain("NIFTY", 130, 60))  # noqa: E731
    r = _trade(tmp_path, monkeypatch, CELL, good, good if next_day else _none(monkeypatch), DAY + dt.timedelta(days=int(next_day)))
    assert (r["opt_status"], r["opt_entry_px"], r["opt_exit_px"], r["opt_net_pct"]) == ("exit_price_missing", 130, None, None)
    o = main.index_intraday_paper()["option_summary"]
    assert (o["priced"], o["exit_price_missing"], o["win_pct"]) == (0, 1, None)


def test_a_broken_quote_never_stops_the_paper_trade(tmp_path, monkeypatch):
    bad = lambda t: monkeypatch.setattr(main, "_FNO_ATMC_CACHE", {"ts": t, "chains": {"NIFTY": ([{"optionType": "CE", "contract": "x", "lastPrice": 5}, 7], 1)}})  # noqa: E731
    assert _trade(tmp_path, monkeypatch, CELL, bad, bad)["opt_status"] == "entry_price_missing"


def _old_row(c, tag, status="closed"):
    c.execute(f"INSERT INTO {T} (tag, sym, symbol, direction, tf, status, sig_bar_ts, opened_ts, entry_px, last_px, exit_px, net_pct, "
              "state_json) VALUES (?, 'nifty', '^NSEI', 'long', '5m', ?, '2026-12-28 10:00:00', 1, 100, 101, 101, 0.2, ?)",
              (tag, status, json.dumps({"e": 100.0, "stop": 90.0})))
    c.commit()


def test_an_old_database_gets_the_columns_and_old_rows_are_labelled(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as c:
        c.execute(f"CREATE TABLE {T} (id INTEGER PRIMARY KEY AUTOINCREMENT, tag TEXT NOT NULL, family TEXT, variant TEXT, sym TEXT, symbol TEXT "
                  "NOT NULL, direction TEXT NOT NULL, tf TEXT NOT NULL, category TEXT, atr_k REAL, exit_mode TEXT, pooled_pfnet REAL, status "
                  "TEXT NOT NULL DEFAULT 'open', sig_bar_ts TEXT NOT NULL, entry_bar_ts TEXT, opened_ts REAL NOT NULL, entry_px REAL NOT NULL, "
                  "stop_px REAL, state_json TEXT, last_bar_ts TEXT, last_px REAL, close_ts REAL, exit_bar_ts TEXT, exit_px REAL, close_reason "
                  "TEXT, net_pct REAL)")
        _old_row(c, "a")
    c.close()
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    main.init_db()  # a second start changes nothing
    c = main.get_db()
    _old_row(c, "b", "open")
    row = c.execute(f"SELECT * FROM {T} WHERE tag = 'b'").fetchone()
    _quotes(monkeypatch, 5.0, _chain("NIFTY", 100, 80))
    monkeypatch.setattr(main, "_idx_ip_real_close", lambda *a: None)
    main._idx_ip_close_row(c, dict(CELL, tag="b"), row, json.loads(row["state_json"]), 101.0, "stop", "x", 5.0)
    d = main.index_intraday_paper()
    assert [r["opt_status"] for r in d["closed"]] == ["not_recorded"] * 2 and d["option_summary"]["not_recorded"] == 2
    assert c.execute(f"SELECT COUNT(*) FROM {T} WHERE opt_status IS NOT NULL OR opt_net_pct IS NOT NULL").fetchone()[0] == 0


def test_the_record_survives_a_wiped_disk(monkeypatch):
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "x")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(main, "_generic_mirror_hydrated", {T})
    monkeypatch.setattr(main, "_generic_mirror_last_hash", {})
    c = _db(monkeypatch)
    _old_row(c, "a")
    c.execute(f"UPDATE {T} SET opt_contract = 'K', opt_entry_px = 10, opt_exit_px = 12, opt_cost_pct = 0.8, opt_net_pct = 19.2, opt_status = 'priced'")
    c.commit()
    archive = [dict(r) for r in c.execute(f"SELECT * FROM {T}")]
    REAL_SYNC(only=(T,))
    _db(monkeypatch).close()
    main._generic_mirror_hydrated.clear()
    main.hydrate_generic_tables_from_external(only=(T,))
    want = ("K", 10, 12, 0.8, 19.2, "priced")
    q = f"SELECT opt_contract, opt_entry_px, opt_exit_px, opt_cost_pct, opt_net_pct, opt_status FROM {T}"
    assert [tuple(r) for r in main.get_db().execute(q)] == [want]
    c = _db(monkeypatch)  # the second way back: the copy on git
    assert main._paper_archive_merge(c, T, archive) == 1 and [tuple(r) for r in c.execute(q)] == [want]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_page_shows_a_dash_and_never_zero_for_a_missing_price(tmp_path):
    h = open("static/trade-view6.html").read()
    js = h[h.index("// B-2096"):h.index("// B-2176: Nifty commentary (display only")]
    base = {"sym": "nifty", "direction": "long", "tf": "5m", "entry_bar_ts": "2026-12-28 10:00:00", "entry_px": 100, "exit_px": 101, "net_pct": 0.2,
            "status": "closed", "close_reason": "stop"}
    rows = [dict(base, tag="p", opt_contract="NIFTY C", opt_entry_px=10, opt_exit_px=12, opt_net_pct=19.2, opt_status="priced"),
            dict(base, tag="o", opt_contract=None, opt_entry_px=None, opt_exit_px=None, opt_net_pct=None, opt_status="not_recorded"),
            dict(base, tag="x", opt_contract="NIFTY C", opt_entry_px=10, opt_exit_px=None, opt_net_pct=None, opt_status="exit_price_missing")]
    d = {"open": [], "closed": rows, "summary": {"closed": 3, "win_pct": 0, "sum_net_pct": -1},
         "option_summary": {"priced": 1, "win_pct": 100.0, "avg_net_pct": 19.2}}
    lib = [ln for ln in h.splitlines() if ln.strip().startswith(("const num =", "const f2 =", "const pct ="))]
    src = "\n".join(["const el = {}; const document = {getElementById: i => el[i] = el[i] || {open: true, addEventListener(){}}};",
                     "const setInterval = (f) => f(); const esc = s => String(s ?? '');", *lib,
                     f"const fetch = () => Promise.resolve({{ok: true, json: () => ({json.dumps(d)})}});", js,
                     "setTimeout(() => console.log(JSON.stringify([el.ixhead.textContent, el.ixrows.innerHTML])), 20);"])
    f = tmp_path / "p.js"
    f.write_text(src)
    head, body = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert "option: 1 priced, 100% won, average 19.2%" in head
    priced, old, noexit = body.split("</tr>")[:3]
    assert "+19.20%" in priced and "not recorded (older trade)" in old and old.count("<td class=\"num\">–</td>") == 3
    assert "no price" in noexit and noexit.endswith("<td class=\"num\">–</td>")
    assert all(r.count("<td") == 14 for r in (priced, old, noexit))
