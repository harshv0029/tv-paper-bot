"""B-2252: View 7 sold strangles with the 3x adjustment, PAPER ONLY (user 2026-12-29 "Build on paper")."""
import datetime as dt
import json
import math

import pytest

import fno_multileg as fml
import fno_strangle_paper as sp
import main

D = dt.date
W1, W2, MTH = D(2026, 12, 29), D(2027, 1, 5), D(2027, 1, 25)
EXPS = [W1, W2, D(2027, 1, 12), D(2027, 1, 19), MTH, D(2027, 2, 23)]
TS0 = 1_800_000_000.0
TAG = {v["kind"]: v["tag"] for v in sp.variants()}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "s.db"))
    main.init_db()
    pushed = []
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: pushed.append(k))
    monkeypatch.setattr(sp, "UNDERLYINGS", ("NIFTY",))
    rows = [(e, float(k), cp, f"{e:%y%m%d}{k}{cp}", 65) for e in EXPS for k in range(23000, 28050, 50) for cp in ("CE", "PE")]
    st = {"spot": 25400.0, "px": {}, "vol": 65 * 500, "calls": 0, "day": W1, "pushed": pushed}

    def price(tok, e, k, cp):
        if tok in st["px"]:
            return st["px"][tok]
        x = (k - st["spot"]) * (1 if cp == "CE" else -1)
        w = 110.0 * math.sqrt(max((e - st["day"]).days, 1))
        return round(max(-x, 0) + w * 0.4 * math.exp(-abs(x) / w), 2)
    by = {r[3]: r for r in rows}

    def quotes(tokens, seg):
        st["calls"] += 1
        assert len(tokens) == len(set(tokens))
        return {t: {"ltp": price(t, by[t][0], by[t][1], by[t][2]), "last_volume": st["vol"]} for t in tokens}
    monkeypatch.setattr(main, "_fno_kotak_contracts", lambda u: (rows, None))
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {"NIFTY": {"segment": "nse_fo", "rows": rows}})
    monkeypatch.setattr(main, "_fno_kotak_spot", lambda u: (st["spot"], 0.0))
    monkeypatch.setattr(main, "_fno_kotak_quote_rows", quotes)
    return st


def run(st, day, h, m, n=0):
    st["day"] = day
    with main.closing(main.get_db()) as c:
        return sp.tick(main, c, now=dt.datetime.combine(day, dt.time(h, m)), now_ts=TS0 + n, force=True)


def rows(where="1=1"):
    with main.closing(main.get_db()) as c:
        return [dict(r) for r in c.execute(f"SELECT * FROM fno_ml_paper_trades WHERE {where} ORDER BY id")]


def one(kind):
    return rows(f"tag = '{TAG[kind]}'")[0]


def test_four_separate_strategies_and_entry_days():
    assert set(TAG) == {"weekly", "monthly10", "wcall_mput", "weekly_monthly"} and len(set(TAG.values())) == 4
    assert sp.due_expiries(main, "W", EXPS, W1) == (W2, W2)
    assert sp.due_expiries(main, "X", EXPS, W1) == (W2, MTH)          # weekly call, monthly put
    assert sp.due_expiries(main, "W", EXPS, D(2026, 12, 30)) is None  # only on the previous expiry day
    ten = [d for d in (MTH - dt.timedelta(days=i) for i in range(1, 25)) if sp.due_expiries(main, "M", EXPS, d)]
    assert len(ten) == 1 and sp.sessions_between(main, ten[0], MTH) == 10
    assert sp.due_expiries(main, "W", [D(2026, 12, 29), MTH], W1) is None  # an index without weekly options


def test_entry_sells_equal_premiums_once(env):
    assert run(env, W1, 14, 59) == [] and run(env, W1, 15, 13) == []
    acts = run(env, W1, 15, 1)
    assert [a["tag"] for a in acts] == [TAG["weekly"], TAG["wcall_mput"], TAG["weekly_monthly"]]
    for r in rows():
        a, b = json.loads(r["legs"])
        assert a["side"] == b["side"] == -1 and a["strike"] > 25400 > b["strike"]
        assert max(a["entry"], b["entry"]) / min(a["entry"], b["entry"]) < 1.4
        assert abs(a["entry"] / (0.002 * 25400) - 1) < 0.4
        assert r["capital_pts"] == round(sp.CAPITAL_PCT * 25400, 4)
    mix = json.loads(one("wcall_mput")["legs"])
    assert [x["expiry"] for x in mix] == ["05-Jan-2027", "25-Jan-2027"]
    assert run(env, W1, 15, 5, 200) == [] and len(rows()) == 3  # same day: never twice
    assert env["pushed"]                                       # mirrored for the restore


def test_no_sale_of_untraded_strikes(env):
    env["vol"] = 65 * 5
    assert run(env, W1, 15, 1) == [] and rows() == []
    assert main._FNO_ML_STATE[TAG["weekly"]]["last_skip"] == "NIFTY skipped_no_traded_strike"


def _open_weekly(env, ce, pe):
    run(env, W1, 15, 1)
    r = one("weekly")
    legs = json.loads(r["legs"])
    env["px"][legs[0]["token"]], env["px"][legs[1]["token"]] = ce, pe
    return r, legs


def test_three_times_the_other_leg_books_the_cheap_side(env):
    _, legs = _open_weekly(env, 100.0, 34.0)       # 2.9x: nothing, although neither leg moved 3x from its entry
    assert not [a for a in run(env, D(2026, 12, 30), 11, 0, 300) if a["tag"] == TAG["weekly"]]
    env["px"][legs[1]["token"]] = 33.0             # 3.03x
    acts = [a for a in run(env, D(2026, 12, 30), 11, 3, 600) if a["tag"] == TAG["weekly"]]
    assert [a["action"] for a in acts] == ["adjust"]
    r = one("weekly")
    now = json.loads(r["legs"])
    assert now[1]["out"] and now[1]["last"] == 33.0 and len(now) == 3 and "out" not in now[0]
    assert now[2]["option_type"] == "PE" and now[2]["strike"] > now[1]["strike"] and 0.6 < now[2]["entry"] / 100 < 1.6
    # P&L and cost cover all three sold legs; the booked leg's price is frozen
    env["px"][legs[1]["token"]] = 5.0
    run(env, D(2026, 12, 30), 11, 6, 900)
    r = one("weekly")
    now = json.loads(r["legs"])
    assert now[1]["last"] == 33.0
    g, n, _ = fml.net(fml.BY_TAG[r["tag"]], now, r["last_value"])
    assert g == pytest.approx(sum(x["entry"] - x["last"] for x in now), abs=1e-3)
    assert n == pytest.approx(g - 0.008 * sum(x["entry"] for x in now), abs=1e-3)


def test_stop_at_twice_the_premium_collected(env):
    r, legs = _open_weekly(env, 0, 0)
    credit = json.loads(r["entry_meta"])["credit"]
    env["px"][legs[0]["token"]] = legs[0]["entry"] + 2 * credit - 1
    env["px"][legs[1]["token"]] = legs[1]["entry"]
    env["vol"] = 0                                  # no strike to adjust into
    run(env, D(2026, 12, 30), 11, 0, 300)
    assert one("weekly")["status"] == "open"
    env["px"][legs[0]["token"]] += 2
    run(env, D(2026, 12, 30), 11, 3, 600)
    r = one("weekly")
    assert r["status"] == "closed" and r["close_reason"] == "stop_2x_credit" and r["net_pts"] < -2 * credit


def test_missing_quote_never_adjusts_or_stops(env):
    _, legs = _open_weekly(env, 5000.0, 0.0)
    run(env, D(2026, 12, 30), 11, 0, 300)
    r = one("weekly")
    assert r["status"] == "open" and len(json.loads(r["legs"])) == 2


def test_held_overnight_and_closed_on_expiry_day(env):
    run(env, W1, 15, 1)
    nxt = dt.datetime(2026, 12, 30, 10, 0)
    with main.closing(main.get_db()) as c:           # View 7's own same-day rules leave these rows alone
        main._fno_ml_step(c, now=nxt, now_ts=TS0 + 70000, chains={}, pct={})
        main._fno_ml_eod_sweep(c, now=nxt.replace(hour=15, minute=40), now_ts=TS0 + 90000)
    assert {r["status"] for r in rows()} == {"open"}
    run(env, W2, 15, 9, 500000)
    assert one("weekly")["status"] == "open"
    acts = run(env, W2, 15, 10, 500200)
    closed = rows("status = 'closed'")
    assert {r["close_reason"] for r in closed} == {"expiry_day_1510"} and len(closed) == 3  # the mixed one leaves with its weekly leg
    assert [a["action"] for a in acts].count("entry") == 3                                 # and the next week is sold


def test_weekly_and_monthly_together_keep_separate_archive_keys(env, monkeypatch):
    monkeypatch.setattr(sp, "due_expiries", lambda m, c, e, t: (W2, W2) if c == "W" else (MTH, MTH) if c == "M" else None)
    run(env, W1, 15, 1)
    both = rows(f"tag = '{TAG['weekly_monthly']}'")
    assert len(both) == 2 and len({main._fno_ml_key(r) for r in both}) == 2


def test_after_a_missed_expiry_the_row_is_left_out(env):
    run(env, W1, 15, 1)
    run(env, D(2027, 1, 6), 10, 0, 700000)
    assert one("weekly")["close_reason"] == "stale_after_expiry"
    with main.closing(main.get_db()) as c:
        assert main._fno_ml_variants(c)[TAG["weekly"]]["n"] == 0


def test_every_three_minutes_and_never_raises(env, monkeypatch):
    monkeypatch.setattr(sp, "_ST", {"last_ts": 0.0})
    with main.closing(main.get_db()) as c:
        now = dt.datetime(2026, 12, 29, 15, 1)
        sp.tick(main, c, now=now, now_ts=TS0)
        n = env["calls"]
        sp.tick(main, c, now=now, now_ts=TS0 + 100)
        assert 0 < n <= 12 and env["calls"] == n      # one index, all four strategies
        monkeypatch.setattr(main, "_fno_kotak_quote_rows", lambda *a: 1 / 0)
        assert sp.tick(main, c, now=now, now_ts=TS0 + 200) == []
    assert "strangles" in main._FNO_ML_HEALTH["last_error"]
