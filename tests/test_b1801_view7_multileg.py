"""B-1801 (user 2026-12-01 "Start creating view 7 for multi leg option trading paper only"): View 7 multi-leg PAPER
engine - structures, net P&L after 0.8% on every leg, exits, View 6 hook, mirror + restore, endpoints, no real path."""
import datetime as dt
import inspect
import json
import os
import tempfile
from contextlib import closing

import pytest

import fno_multileg as fml
import main

REAL_SYNC = main.sync_generic_tables_external
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
T = dt.datetime(2026, 12, 2, 11, 0, tzinfo=IST)       # Wednesday, NSE trading day
T0 = 1_800_000_000.0
DSP = next(v for v in fml.VARIANTS if v["structure"] == "dspread" and v["k"] == 2 and v["exit"] == "trail2_hold15")
STRAD = next(v for v in fml.VARIANTS if v["structure"] == "lstrad" and v["exit"] == "trail5_hold30")
IFLY = next(v for v in fml.VARIANTS if v["structure"] == "ifly" and v["filter"] == "all")


def _rows(shift=0.0, exp="02-Dec-2026"):
    out = []
    for i, k in enumerate(range(24800, 25250, 50)):
        for ot in ("CE", "PE"):
            d = (k - 25000) / 50.0
            px = max(5.0, 100.0 - 20 * d if ot == "CE" else 100.0 + 20 * d) + shift
            out.append({"contract": f"NIFTY {exp} {k} {ot}", "strikePrice": float(k), "optionType": ot,
                        "lastPrice": px, "expiryDate": exp})
    return out


def _chains(shift=0.0, exp="02-Dec-2026"):
    return {"NIFTY": (_rows(shift, exp), 25000.0)}


@pytest.fixture(autouse=True)
def db(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    monkeypatch.setattr(main, "sync_generic_tables_external", lambda **k: None)
    monkeypatch.setattr(main, "_fno_lot_size_cached", lambda u, *a, **k: 75)
    main._FNO_ML_PREM_HIST.clear()
    monkeypatch.setattr(fml, "MAX_COST_SHARE", 1.0)   # B-1840 cost gate off: these fixtures test structure/exits
    yield


def test_grid_tags_parents_rolls_and_registry():
    assert len(fml.VARIANTS) == 87  # +15 book cells (B-2360), +12 book cells (B-2352), +1 stock strangle (B-2259), +10 IV cells (B-2078 / B-2079), +4 sold strangles (B-2252), +3 ratio spreads (B-2257), +3 option sales (B-2258)
    tags = [v["tag"] for v in fml.VARIANTS if not v.get("iv")]
    assert len(tags) == 75 and len(set(tags)) == 75  # B-2360: +15  # B-2352: +12  # B-2259: +1  # B-2258: +3  # B-2257: +3  # B-2252: +4  # B-1926: +8  # B-1891: +8  # B-1866: +6
    assert all(t.startswith("fno_multileg__") and t.endswith("__v1") and t.count("__") == 5 for t in tags)
    v6 = {v["tag"] for v in main.FNO_MOMO_VARIANTS}
    assert all(v["parent"] in v6 for v in fml.VARIANTS if v["structure"] == "dspread")
    rolls = json.load(open("docs/view7_rolls.json"))["rolls"]
    assert sorted(rolls.values()) == list(range(1, 88)) and set(rolls) == {v["tag"] for v in fml.VARIANTS}
    assert main._fno_ml_name(tags[0]) == f"{rolls[tags[0]]}_MULTI_{tags[0]}"
    import strategy_registry as sr
    reg = {d.name: d for d in sr.REGISTRY}
    assert all(reg[t].categories == (sr.TradeCategory.OPTIONS_MULTI,) for t in tags)


def test_debit_spread_sells_further_otm_and_skips_outside_window():
    rows = _rows()
    ce = next(r for r in rows if r["strikePrice"] == 25000 and r["optionType"] == "CE")
    legs, _ = fml.build(DSP, rows, 25000.0, cand_row=ce)
    assert [(lg["strike"], lg["option_type"], lg["side"]) for lg in legs] == [(25000, "CE", 1), (25100, "CE", -1)]
    pe = next(r for r in rows if r["strikePrice"] == 25000 and r["optionType"] == "PE")
    legs, _ = fml.build(DSP, rows, 25000.0, cand_row=pe)
    assert [(lg["strike"], lg["side"]) for lg in legs] == [(25000, 1), (24900, -1)]
    edge = next(r for r in rows if r["strikePrice"] == 25150 and r["optionType"] == "CE")
    assert fml.build(DSP, rows, 25000.0, cand_row=edge) == (None, "far_leg_outside_window")


def test_iron_fly_credit_capital_and_cost():
    legs, _ = fml.build(IFLY, _rows(), 25000.0)
    assert sorted((lg["strike"], lg["option_type"], lg["side"]) for lg in legs) == [
        (24850, "PE", 1), (25000, "CE", -1), (25000, "PE", -1), (25150, "CE", 1)]
    m0 = fml.mark(legs, "entry")   # sold 100 + 100, bought 40 + 40 -> credit 120
    assert m0 == -120.0
    assert fml.capital_pts(IFLY, legs) == 150 - 120          # wing 150 - credit 120
    g, n, pct = fml.net(IFLY, legs, -84.0)                     # cost to close fell to 84
    assert g == 36.0 and n == round(36.0 - 280 * 0.008, 4) and pct == round(n / 30 * 100, 4)


def test_exit_rules():
    assert fml.exit_reason(DSP, 40, 39.0, 40, T0, T0 + 60, 660) == "trailing_sl"        # 40 x 0.98 = 39.2
    assert fml.exit_reason(DSP, 40, 39.5, 40, T0, T0 + 60, 660) is None
    assert fml.exit_reason(DSP, 40, 41, 41, T0, T0 + 15 * 60, 660) == "max_hold"
    tgt = next(v for v in fml.VARIANTS if v["exit"] == "tgt12_hold30")
    assert fml.exit_reason(tgt, 100, 112.0, 112, T0, T0 + 60, 660) == "target"
    assert fml.exit_reason(IFLY, -120, -84, 0, T0, T0 + 60, 660) == "profit_30pct_credit"
    assert fml.exit_reason(IFLY, -120, -240, 0, T0, T0 + 60, 660) == "loss_1x_credit"
    assert fml.exit_reason(IFLY, -120, -110, 0, T0, T0 + 60, 15 * 60 + 10) == "eod_1510"


def test_view6_entry_opens_its_spreads_and_trail_closes_them():
    parent = DSP["parent"]
    cand = {"contract": "NIFTY 02-Dec-2026 25000 CE", "underlying": "NIFTY", "lastPrice": 100.0,
            "row": next(r for r in _rows() if r["strikePrice"] == 25000 and r["optionType"] == "CE")}
    with closing(main.get_db()) as c:
        acts = main._fno_ml_on_v6_entry(c, parent, cand, now=T, now_ts=T0, chains=_chains())
        kids = [v["tag"] for v in fml.VARIANTS if v.get("parent") == parent]
        assert {a["tag"] for a in acts} == set(kids) and len(kids) == 2       # dspread2 + dspread4
        assert main._fno_ml_on_v6_entry(c, parent, cand, now=T, now_ts=T0, chains=_chains()) == []  # already open
        ch = _chains()
        for r in ch["NIFTY"][0]:
            if r["strikePrice"] == 25000 and r["optionType"] == "CE":
                r["lastPrice"] = 90.0                       # bought leg falls 10, sold leg flat: 40 -> 30 net
        out = main._fno_ml_step(c, now=T.replace(minute=1), now_ts=T0 + 60, chains=ch)
        r = c.execute("SELECT status, close_reason, net_pct FROM fno_ml_paper_trades WHERE tag = ?",
                      (DSP["tag"],)).fetchone()
    assert any(a["action"] == "exit" for a in out)
    assert r[0] == "closed" and r[1] == "trailing_sl" and r[2] < 0


def test_straddle_enters_on_15min_premium_breakout():
    with closing(main.get_db()) as c:
        for i in range(0, 12):                     # 11 min of flat premium history, no entry
            main._fno_ml_step(c, now=T.replace(minute=i), now_ts=T0 + i * 60, chains=_chains())
        assert main._fno_ml_open_row(c, STRAD["tag"]) is None
        main._fno_ml_step(c, now=T.replace(minute=12), now_ts=T0 + 720, chains=_chains(shift=5.0))
        row = main._fno_ml_open_row(c, STRAD["tag"])
    assert row is not None and json.loads(row["legs"])[0]["side"] == 1 and row["entry_value"] == 210.0


def test_iron_fly_needs_quiet_index_and_window():
    with closing(main.get_db()) as c:
        for i in range(0, 12):
            main._fno_ml_step(c, now=T.replace(minute=i), now_ts=T0 + i * 60, chains=_chains(shift=3.0 - i * 0.1),
                              pct={"NIFTY": 0.9})
        assert main._fno_ml_open_row(c, IFLY["tag"]) is None                  # index moving 0.9%
        main._fno_ml_step(c, now=T.replace(minute=12), now_ts=T0 + 720, chains=_chains(), pct={"NIFTY": 0.2})
        assert main._fno_ml_open_row(c, IFLY["tag"]) is not None
        exp = next(v for v in fml.VARIANTS if v["structure"] == "ifly" and v["filter"] == "expday")
        assert main._fno_ml_open_row(c, exp["tag"]) is not None               # 02-Dec is this chain's expiry


def test_eod_sweep_closes_stale_and_1510():
    with closing(main.get_db()) as c:
        legs, _ = fml.build(STRAD, _rows(), 25000.0)
        main._fno_ml_open(c, STRAD, "NIFTY", legs, "t", T0, "2026-12-01", {})
        out = main._fno_ml_eod_sweep(c, now=T, now_ts=T0)
        assert [a["reason"] for a in out] == ["stale_prev_day_close"]


def test_mirrored_and_restored_after_wipe(monkeypatch):
    for t in ("fno_ml_paper_trades", "fno_ml_viability"):
        assert t in main._GENERIC_MIRROR_TABLES and t in main._GENERIC_MIRROR_UPSTASH_TABLES
    assert main._GENERIC_MIRROR_MERGE_LOG_TABLES["fno_ml_paper_trades"] == ("tag", "opened_ts", "underlying")
    store = {}
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_URL", "http://fake")
    monkeypatch.setattr(main, "UPSTASH_REDIS_REST_TOKEN", "t")
    monkeypatch.setattr(main, "_upstash_get", lambda k: store.get(k))
    monkeypatch.setattr(main, "_upstash_set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(main, "sync_generic_tables_external", REAL_SYNC)
    main._generic_mirror_hydrated.clear()
    main._generic_mirror_last_hash.clear()
    with closing(main.get_db()) as c:
        legs, _ = fml.build(STRAD, _rows(), 25000.0)
        main._fno_ml_open(c, STRAD, "NIFTY", legs, "t", T0, "2026-12-02", {})
        c.commit()
    main._generic_mirror_hydrated.add("fno_ml_paper_trades")
    REAL_SYNC(only=("fno_ml_paper_trades",))
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setattr(main, "DB_PATH", path)
    main.init_db()
    main._generic_mirror_hydrated.clear()
    main.hydrate_generic_tables_from_external(only=("fno_ml_paper_trades",))
    with closing(main.get_db()) as c:
        r = c.execute("SELECT tag, status FROM fno_ml_paper_trades").fetchone()
    assert r is not None and tuple(r) == (STRAD["tag"], "open")


def test_endpoints_and_viability_definition():
    with closing(main.get_db()) as c:
        legs, _ = fml.build(STRAD, _rows(), 25000.0)
        main._fno_ml_open(c, STRAD, "NIFTY", legs, "t", T0, "2026-12-02", {})
        row = main._fno_ml_open_row(c, STRAD["tag"])
        main._fno_ml_close(c, row, STRAD, legs, 230.0, "target", T0 + 60)
        c.execute("INSERT INTO fno_ml_viability (slots, saved_at, saved_by) VALUES (?, ?, 'view7')",
                  (json.dumps([{"name": "A", "enabled": True, "pf_min": 1.2, "min_trades": 1}]), T0))
        c.commit()
    p = main.fno_ml_paper()
    v = p["variants"][STRAD["tag"]]
    assert p["mode"] == "paper" and v["n"] == 1 and v["name"].endswith("_MULTI_" + STRAD["tag"])
    assert v["min_capital_inr"] == 200.0 * 75 and v["net_pnl_inr"] == round((30.0 - 200 * 0.008) * 75, 2)
    assert p["trades"][0]["legs"][0]["contract"].startswith("NIFTY")
    assert p["trades"][0]["capital_inr"] == 200.0 * 75  # B-1874: positions table Capital required
    g = main.fno_ml_viability_get()
    assert g["variants"][STRAD["tag"]]["fails"] == {"A": ["pfnet"]} and g["slots_from_view"] == 7  # one winner, no loser: PFnet not known yet
    assert "definition only" in g["mode"]
    assert main.fno_ml_paper_export()["count"] == 1


def test_wired_and_paper_only():
    assert "_fno_ml_on_v6_entry(conn, tag, cand" in inspect.getsource(main._fno_momo_step)
    hook = inspect.getsource(main._fno_momo_tick_hook)
    assert "_fno_ml_tick(conn, snap=snap)" in hook and "_fno_ml_tick(conn, due=False)" in hook
    src = inspect.getsource(fml) + "".join(inspect.getsource(f) for f in (
        main._fno_ml_step, main._fno_ml_on_v6_entry, main._fno_ml_open, main._fno_ml_close, main._fno_ml_eod_sweep))
    for bad in ("place_real", "kotak", "_real_fo_buy", "real_fo_positions"):
        assert bad not in src.lower()
    assert open("static/trade-view7.html").read().count("/fno-ml-paper") >= 1


def test_view7_html_single_style_block_b1804():
    """B-1804: a stray </style> leaked CSS as visible text on /trade-view7."""
    import pathlib, re
    html = pathlib.Path(__file__).resolve().parent.parent.joinpath("static/trade-view7.html").read_text()
    assert html.count("<style>") == html.count("</style>") == 1
    body = html.split("</style>", 1)[1]
    assert not re.search(r"^\s*[.\w#-]+\{[^}]*:[^}]*\}", body.split("<script", 1)[0], re.M)
