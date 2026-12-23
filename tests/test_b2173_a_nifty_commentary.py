"""B-2176: View 6's three Nifty commentary blocks. Official NSE prices for 21/22-Dec-2026; display only."""
import datetime as dt
import json
import pathlib
import re
import time

import pytest

import main
import nifty_commentary as nc

ROOT = pathlib.Path(main.__file__).resolve().parent
D21 = {"day": "2026-12-21", "o": 25730.15, "h": 25761.15, "l": 25532.85, "c": 25562.55, "pc": 25728.55, "vix": 13.62, "vix_pct": 1.7}
D22 = {"day": "2026-12-22", "o": 25570.90, "h": 25609.55, "l": 25247.85, "c": 25465.20, "pc": 25562.55, "vix": 13.38,
       "vix_pct": -1.8, "exp": "2026-12-29", "adv": 18, "dec": 32,
       "oi": {"25500": [90000, 60000], "25700": [120000, 20000], "25300": [20000, 99000]}, "doi": {"25700": [5000, 0], "25300": [0, -900]},
       "atm": {"k": 25450, "ce": {"px": 160, "vwap": 180, "iv": 12.1, "delta": .52, "gamma": .0008, "theta": -11},
               "pe": {"px": 150, "vwap": 140, "iv": 13.9, "delta": -.48, "gamma": .0008, "theta": -10}},
       "fut": {"last": 25500, "vwap": 25450, "oi": 10, "oi_chg": 2000}}


def _hist():
    return [r for r in main._nc_shipped_hist() if r[0] <= "2026-12-22"]


def test_levels_match_the_official_prices():
    p = nc.projection(D22)
    assert (round(p["p"], 1), round(p["r1"], 1), round(p["s1"], 1)) == (25440.9, 25633.9, 25272.2)
    assert abs(p["lo"] - 25250) < 2 and abs(p["hi"] - 25680) < 2
    assert (p["up"], p["dn"]) == (25633.88, 25247.85)  # the outer edge of pivot level and day range on each side
    assert nc.outcome(nc.projection(D21), D22) == {"zone": "below", "inside_range": False}


def test_next_day_lines_all_end_with_a_reason_and_stay_short():
    for d in (dict(D22, hist=_hist()), {"day": "2026-12-22", "c": 25465.2}, {k: v for k, v in D22.items() if k != "atm"},
              dict(D22, exp="2026-12-23"), dict(D22, vix=None), dict(D22, oi={}, fut=None)):
        ls = nc.next_lines(d, "2026-12-23")
        assert 1 <= len(ls) <= nc.MAX_LINES
        assert all(", due to " in x for x in ls[:-1]) and ls[-1].startswith("Not available: ")
        assert "FII and DII positions" in ls[-1]  # none given: always named, never guessed
        assert all(x.endswith(".") and not re.search(r"\bnan\b|None|CVD", x) for x in ls)
    txt = " ".join(nc.next_lines(dict(D22, hist=_hist()), "2026-12-23"))
    for want in ("25,251 to 25,680", "25,272, then 25,248", "25,610, then 25,634", "Above 25,634", "below 25,248", "sideways",
                 "pivot 25,441", "put/call ratio of 0.78", "Call buyers are trapped", "29-Dec 25,450 call", "delta 0.52 / -0.48"):
        assert want in txt, want
    assert "It is expiry day" in " ".join(nc.next_lines(dict(D22, exp="2026-12-23"), "2026-12-23"))


def test_missing_inputs_are_named_not_invented():
    ls = nc.session_lines({"day": "2026-12-22", "c": 25465.2})
    assert len(ls) == 2 and ls[1] == ("Not available: day high and low, India VIX, Nifty 50 rising and falling stocks, option open "
                                      "interest, future against its average price, price traps and stall levels.")
    b = nc.blocks(None, None, "2026-12-23")
    assert [x["lines"][0][:13] for x in b] == ["Not available"] * 3


def _payload(minute_i, spot, exp="29-Dec-2026", ce=100.0, pe=100.0, vol=1000, oi=5000, fut=True):
    m = [12.5, 0.5, 0.0008, -10.0, 12.0, 6.0]
    rows = [[f"NIFTY {k} {ot} {exp}", px, 1.0, vol, oi + (50 if ot == "CE" else -20) * minute_i, 0, 0, spot] + m
            for k in (25400, 25450, 25500) for ot, px in (("CE", ce), ("PE", pe))]
    return {"cols": list(main.FNO_TAPE_COLS) + list(main.FNO_TAPE_GREEK_COLS), "rows": {"NIFTY": rows}, "src": {"NIFTY": "atm_chain"},
            "atm": {"NIFTY": 25450.0}, "index_pct": {"NIFTY": -0.4}, "vix": {"last": 13.38, "pct": -1.8},
            **({"fut": {"NIFTY": [spot + 30, vol * 10, 200000 + minute_i]}} if fut else {})}


def test_tape_average_price_uses_only_volume_with_a_known_price():
    a = nc.TapeAcc("2026-12-22")
    a.add("09:15", _payload(0, 25500, ce=100, vol=1000))
    a.add("09:16", _payload(1, 25400, ce=200, vol=1100))
    a.add("09:17", _payload(2, 25600, ce=110, vol=1400))
    a.add("09:17", _payload(9, 1, ce=1, vol=9999))  # the same minute again is ignored
    o = a.options("2026-12-22", True)
    assert o["atm"]["ce"]["vwap"] == round((100 * 200 + 300 * 110) / 400, 2) and o["atm"]["ce"]["px"] == 110
    assert (a.hi, a.lo, a.spot) == (25600, 25400, 25600)
    assert o["exp"] == "2026-12-29" and o["doi"]["25450"] == [100, -40]
    assert a.future()["oi_chg"] == 2 and a.options("2026-12-29", True) == {}  # an expiry that ends today is dead for the next day


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "n.db"))
    main.init_db()
    main._NC_FLOWS.update(by_day={}, at=0.0, try_ts=0.0, thread=None, error=None)
    for k in ("acc", "acc_prev", "acc_bg", "slot"):
        main._NC.pop(k, None)
    main._NC.update(out=None, out_ts=0.0, saved=None, retry_ts=0.0, tries=0, error=None)
    monkeypatch.setattr(main, "_FNO_INDEX_PCT_CACHE", {"ts": 0.0, "data": None})
    monkeypatch.setattr(main, "_FNO_INDEX_DETAIL_CACHE", {"data": {}})
    monkeypatch.setattr(main, "_FNO_KOTAK_SPOT_CACHE", {})
    monkeypatch.setattr(main, "_FNO_BY_INDEX_CACHE", {"ts": 0.0, "data": None})
    monkeypatch.setattr(main, "_FNO_KOTAK_CONTRACTS", {})
    clock = {"now": dt.datetime(2026, 12, 23, 8, 0)}
    monkeypatch.setattr(main, "ist_now", lambda: clock["now"])
    c = main.get_db()
    main._fno_tape_ensure(c)

    def no_net(*a, **k):
        raise AssertionError("network call")
    monkeypatch.setattr(main.requests, "get", no_net)
    monkeypatch.setattr(main.requests, "post", no_net)
    monkeypatch.setattr(main, "_upstash_get", no_net)
    monkeypatch.setattr(main, "fetch_ohlc", no_net)
    yield c, clock
    c.close()


def _tape(c, day, minutes, **k):
    for i, m in enumerate(minutes):
        c.execute("INSERT INTO fno_tape (day, minute, payload) VALUES (?,?,?)", (day, m, json.dumps(_payload(i, 25500 - i, vol=1000 + i, **k))))
    c.commit()


def test_after_a_night_restart_the_shipped_prices_still_give_all_three_blocks(env):
    d = main.nifty_commentary_endpoint()
    assert d["error"] is None and (d["session"], d["next_day"]) == ("2026-12-22", "2026-12-23")
    y, t, n = d["blocks"]
    assert (y["title"], t["title"], n["title"]) == ("Yesterday (21-Dec)", "Today (22-Dec)", "Next day (23-Dec)")
    assert t["state"] == "final" and "25,465.20" in t["lines"][0] and "25,562.55" in y["lines"][0]
    assert "25,251 to 25,680" in n["lines"][0] and "20-day middle value" in " ".join(n["lines"])
    assert any("Against the plan for this day" in x for x in t["lines"])


def test_live_block_says_so_far_and_skips_the_holiday(env, monkeypatch):
    c, clock = env
    monkeypatch.setattr(main, "nse_holiday", lambda d: str(d)[:10] == "2026-12-25")
    clock["now"] = dt.datetime(2026, 12, 24, 11, 0)
    _tape(c, "2026-12-24", ["09:15", "09:16", "10:59"])
    d = main.nifty_commentary_endpoint()
    y, t, n = d["blocks"]
    assert d["next_day"] == "2026-12-28" and t["state"] == "so far, 10:59 IST" and t["lines"][0].startswith("Nifty is at")
    assert y["state"] == "not available"  # 23-Dec: no digest, no shipped row -> said, not guessed
    assert all(len(b["lines"]) <= 9 for b in d["blocks"])


def test_after_close_save_survives_a_restart_and_needs_no_new_table(env, monkeypatch):
    c, clock = env
    clock["now"] = dt.datetime(2026, 12, 23, 15, 46)
    ts = (clock["now"] - dt.timedelta(minutes=330) - dt.datetime(1970, 1, 1)).total_seconds()
    monkeypatch.setattr(main.time, "time", lambda: ts)
    _tape(c, "2026-12-23", ["09:15", "09:16", "15:30"])

    def nse():
        main._FNO_INDEX_PCT_CACHE.update(ts=ts, data={"NIFTY": 0.5})
        main._FNO_INDEX_DETAIL_CACHE["data"] = {"NIFTY": {"last": 25600.0, "open": 25480.0, "high": 25650.0, "low": 25450.0}}
    monkeypatch.setattr(main, "_fno_index_day_changes", nse)
    assert main._nifty_commentary_maybe_save() is True and main._nifty_commentary_maybe_save() is False
    rows = c.execute("SELECT tag, day, entered, candidate FROM fno_momo_scan_log").fetchall()
    assert len(rows) == 1 and rows[0]["tag"] == main._NC_TAG and len(rows[0]["candidate"]) < 4000
    d = json.loads(rows[0]["candidate"])
    assert d["final"] and (d["h"], d["l"], d["c"], d["pc"]) == (25650.0, 25450.0, 25600.0, 25465.2)
    assert d["proj"] == nc.projection(d) and d["exp"] == "2026-12-29"
    # restart at night: the tape, the caches and the running totals are gone; only the git-tier row is back
    c.execute("DELETE FROM fno_tape")
    c.commit()
    main._FNO_INDEX_PCT_CACHE.update(ts=0.0, data=None)
    for k in ("acc", "acc_prev", "acc_bg"):
        main._NC.pop(k, None)
    clock["now"] = dt.datetime(2026, 12, 24, 1, 0)
    out = main.nifty_commentary_endpoint()
    assert out["blocks"][1]["state"] == "final" and "25,600.00" in out["blocks"][1]["lines"][0]
    assert "25,450" in " ".join(out["blocks"][2]["lines"]) and out["blocks"][0]["title"] == "Yesterday (22-Dec)"
    assert "fno_momo_scan_log" in main._GENERIC_MIRROR_GIT_TIER  # git tier: no Upstash traffic


def test_expiry_day_uses_the_next_expiry_never_the_dead_one(env, monkeypatch):
    c, clock = env
    clock["now"] = dt.datetime(2026, 12, 29, 13, 5)
    _tape(c, "2026-12-29", ["09:15", "13:04"])
    main._FNO_KOTAK_CONTRACTS["NIFTY"] = {"day": "x", "segment": "nse_fo", "rows": [
        (dt.date(2026, 12, 29), 25450.0, "CE", "1", 65), (dt.date(2027, 1, 5), 25450.0, "CE", "2", 65)]}
    asked = []

    def chain(u, exp):
        asked.append(exp)
        return [{"strikePrice": 25450, "optionType": ot, "expiryDate": exp, "lastPrice": 200.0, "openInterest": 777, "underlyingValue": 25500,
                 "contract": f"NIFTY 25450 {ot} {exp}", "pChange": 1} for ot in ("CE", "PE")]
    monkeypatch.setattr(main, "_fno_chain_fetch", chain)
    assert main._nifty_commentary_maybe_save() is True
    d = json.loads(c.execute("SELECT candidate FROM fno_momo_scan_log").fetchone()[0])
    assert asked == ["05-Jan-2027"] and d["exp"] == "2027-01-05" and d["oi"] == {"25450": [777, 777]} and not d["final"]
    txt = " ".join(main.nifty_commentary_endpoint()["blocks"][2]["lines"])
    assert "05-Jan 25,450 call" in txt and "open interest change" in txt  # no earlier copy of that expiry: said so
    assert asked == ["05-Jan-2027"]  # the page load asked for nothing


def test_future_rides_on_the_chain_batch_and_can_never_break_it(monkeypatch):
    import kotak_fo_candle_feed as kfc
    calls = []
    monkeypatch.setattr(main, "_FNO_FUT_TOKEN", {})
    monkeypatch.setattr(main, "_FNO_FUT_QUOTE", {})
    monkeypatch.setattr(kfc, "get_cached_fo_universe", lambda: {("nse_fo", "F1"): {"kind": "future", "underlying": "NIFTY"}})

    def quotes(toks, seg):
        calls.append(list(toks))
        if "F1" in toks and bad[0]:
            raise RuntimeError("Invalid neosymbol values")
        return {t: {"ltp": 25500, "last_volume": 10, "open_int": 99} for t in toks}
    monkeypatch.setattr(main, "_fno_kotak_quote_rows", quotes)
    bad = [False]
    assert set(main._fno_quotes_with_future("NIFTY", ["a", "b"], "nse_fo")) == {"a", "b"}
    assert calls == [["a", "b", "F1"]] and main._FNO_FUT_QUOTE["NIFTY"]["row"] == [25500, 10, 99]
    bad[0] = True
    assert set(main._fno_quotes_with_future("NIFTY", ["a", "b"], "nse_fo")) == {"a", "b"}
    calls.clear()
    main._fno_quotes_with_future("NIFTY", ["a", "b"], "nse_fo")
    main._fno_quotes_with_future("BANKNIFTY", ["a", "b"], "nse_fo")
    assert calls == [["a", "b"], ["a", "b"]]  # dropped for the day; other indices never carry it


def test_no_trade_effect_and_no_other_reader():
    imp = [p.name for p in ROOT.glob("*.py") if p.name != "nifty_commentary.py"
           and re.search(r"^\s*(import|from)\s+nifty_commentary", p.read_text(encoding="utf-8"), re.M)]
    assert imp == ["main.py"]
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    users = {re.findall(r"^(?:async )?def (\w+)\(", src[:m.start()], re.M)[-1] for m in re.finditer(r"_nc_\w+\(|_NC\b|_FNO_FUT_QUOTE", src)}
    # besides its own functions: the tape writer, the quote batch, and the def that happens to sit above each constant
    assert {u for u in users if not u.startswith(("_nc_", "_nifty_commentary", "nifty_commentary"))} == {
        "_fno_quotes_with_future", "_fno_tape_payload", "_fno_detail_with_kotak_breadth", "india_vix_history"}
    own = (ROOT / "nifty_commentary.py").read_text(encoding="utf-8")
    assert re.findall(r"^(?:import|from) (\w+)", own, re.M) == ["datetime", "statistics"]


# ---- price traps and stall levels. All prices below are made up, on a scale (average true range) of 300 points.
SCALE = 300.0


def _path(*pts, start=555):
    """Minute prices along straight lines between (minutes after 09:15, price) points."""
    out = []
    for (a, p), (b, q) in zip(pts, pts[1:]):
        out += [(start + m, p + (q - p) * (m - a) / (b - a)) for m in range(a, b)]
    return out + [(start + pts[-1][0], float(pts[-1][1]))]


def _hist300():
    return [[f"2026-11-{i:02d}", 25150.0, 24850.0, 25000.0, 13.0] for i in range(1, 21)]


def test_day_scale_is_the_average_true_range():
    assert nc.day_scale(_hist300()) == SCALE and nc.day_scale(_hist300()[:5]) is None


def test_buyers_trapped_at_the_high_inside_one_bar():
    s = _path((0, 25000), (32, 25100), (40, 24980), (120, 24990))
    t = nc.price_action(s, SCALE)["traps"]
    assert set(t) == {"up"} and t["up"]["at"] == 25100 and t["up"]["pts"] == 120 and t["up"]["same_bar"] is True
    who, _, why = nc.price_trap({"traps": t})
    assert who == "Buyers above 25,080 are likely trapped" and "at least 120 points from the high of 25,100 inside the same 15 minutes" in why
    slow = _path((0, 25000), (20, 25100), (55, 24980), (120, 24990))
    assert nc.price_action(slow, SCALE)["traps"]["up"]["same_bar"] is False


def test_sellers_trapped_at_the_low_and_both_on_one_day():
    t = nc.price_action(_path((0, 25000), (60, 24880), (90, 25010), (150, 25000)), SCALE)["traps"]
    assert set(t) == {"dn"} and t["dn"]["at"] == 24880 and t["dn"]["pts"] == 130 and t["dn"]["edge"] == 24900
    both = nc.price_action(_path((0, 25000), (20, 25100), (50, 24850), (90, 24980), (200, 24975)), SCALE)["traps"]
    assert set(both) == {"up", "dn"}
    line = nc.price_trap({"traps": both})[0]
    assert line == "Buyers above 25,080 and sellers below 24,870 are both likely trapped"


def test_no_trap_on_a_trend_day_a_small_push_or_after_recovery():
    for s in (_path((0, 25000), (370, 25400)), _path((0, 25000), (370, 24600)),
              _path((0, 25000), (5, 25020), (40, 24850), (300, 24700)),  # opened and slid: nobody was lured past the open
              _path((0, 25000), (30, 25100), (60, 24980), (200, 25095))):  # came back to the high: nobody is stuck
        assert nc.price_action(s, SCALE)["traps"] == {}
    # the same small push counts when it went above yesterday's high
    s = _path((0, 25000), (5, 25020), (40, 24850), (300, 24700))
    assert set(nc.price_action(s, SCALE, prev_h=25010, prev_l=24000)["traps"]) == {"up"}


def test_the_official_high_is_used_only_when_the_samples_saw_that_move():
    s = _path((0, 25000), (30, 25100), (45, 24980), (120, 24990))
    assert nc.price_action(s, SCALE, h=25112, l=24975)["traps"]["up"]["at"] == 25112
    assert nc.price_action(s, SCALE, h=25300, l=24975)["traps"]["up"]["at"] == 25100


def test_two_turns_make_a_level_one_does_not():
    two = _path((0, 25000), (30, 25100), (60, 25020), (90, 25108), (120, 25010), (150, 25060))
    st = nc.price_action(two, SCALE)["stall"]
    assert st["r"] == [25104.0, 2] and st["s"] == [25015.0, 2]
    one = _path((0, 25000), (30, 25100), (60, 25020), (90, 25160), (120, 25010), (150, 25040))
    assert "r" not in nc.price_action(one, SCALE)["stall"]
    broken = _path((0, 25000), (30, 25100), (60, 25020), (90, 25108), (120, 25040), (150, 25300))
    assert "r" not in nc.price_action(broken, SCALE)["stall"]  # price is above it now: no longer resistance


def test_holes_in_the_tape_mean_not_available():
    s = _path((0, 25000), (30, 25100), (45, 24980), (120, 24990))
    assert nc.price_action([x for x in s if not 600 <= x[0] < 615], SCALE) == {}
    assert nc.price_action(s[10:], SCALE) == {} and nc.price_action(s[:30], SCALE) == {} and nc.price_action(s, None) == {}
    ls = nc.next_lines(dict(D22, hist=_hist()), "2026-12-23")
    assert "price traps and stall levels" in ls[-1]


def _made_up(**k):
    return dict(D22, hist=_hist(), traps={"up": {"at": 25609.55, "pts": 120, "same_bar": True, "time": "09:20", "edge": 25590}},
                stall={"r": [25520.0, 2], "s": [25330.0, 3]}, **k)


def test_one_set_of_triggers_from_the_stall_levels_and_it_is_scored():
    d = _made_up()
    p = nc.projection(d)
    assert (p["up"], p["up_to"], p["up_by"]) == (25520.0, 25609.55, "stall")
    assert (p["dn"], p["dn_to"], p["dn_by"]) == (25330.0, 25247.85, "stall")
    ls = nc.next_lines(d, "2026-12-23")
    txt = " ".join(ls)
    assert len(ls) == nc.MAX_LINES and all(", due to " in x for x in ls[:-1])
    assert "A 15-minute close above 25,520 targets 25,610" in txt and "A 15-minute close below 25,330 targets" in txt
    assert "between the two wait" in txt and "buyers take control" not in txt
    assert "Buyers above 25,590 are likely trapped" in txt and "Call buyers are trapped" not in txt  # one trapped line, the stronger
    assert nc.outcome(p, dict(D22, c=25525.0))["zone"] == "above"
    half = nc.projection(dict(_made_up(), stall={"r": [25520.0, 2]}))
    assert (half["up_by"], half["dn_by"], half["dn"]) == ("stall", "range", 25247.85)
    assert nc.projection(dict(_made_up(), stall={"r": [25400.0, 2]}))["up_by"] == "range"  # under the close: not a resistance


def test_line_cap_drops_the_least_useful_never_the_new_ones():
    ls = nc.session_lines(_made_up(), nc.projection(D21))
    txt = " ".join(ls)
    assert len(ls) == nc.MAX_LINES
    assert "Buyers above 25,590 are likely trapped, after a fall" in txt and "Rises stalled twice near 25,520, and falls stalled three times near 25,330" in txt
    assert "Against the plan" in txt and ls[0].startswith("Nifty closed at")


def test_the_page_reads_traps_from_the_tape_and_the_save_keeps_them(env, monkeypatch):
    c, clock = env
    clock["now"] = dt.datetime(2026, 12, 23, 12, 0)
    mm = main._fno_tape_minutes("x")
    path = dict(_path((0, 25500), (31, 25640), (43, 25480), (90, 25560), (120, 25470), (160, 25500)))
    for i, m in enumerate(mm[:161]):
        c.execute("INSERT INTO fno_tape (day, minute, payload) VALUES ('2026-12-23',?,?)", (m, json.dumps(_payload(i, path[555 + i], vol=1000 + i))))
    c.commit()
    d = main.nifty_commentary_endpoint()
    assert d["error"] is None
    assert "are likely trapped" in " ".join(d["blocks"][1]["lines"]) and "are likely trapped" in " ".join(d["blocks"][2]["lines"])
    assert main._nifty_commentary_maybe_save() is True
    g = json.loads(c.execute("SELECT candidate FROM fno_momo_scan_log").fetchone()[0])
    assert set(g["traps"]) == {"up"} and g["proj"]["up_by"] in ("stall", "range") and "series" not in g


# ---- the numbers table
ROWS = {k.rstrip("*") for _, k, _ in nc.TABLE}


def _cells(d, key):
    return next((r["c"] for r in d["table"]["rows"] if r["k"] == key), None)


def test_table_has_four_columns_groups_in_order_and_dates():
    t = nc.table([("2026-12-21", {}, False), ("2026-12-22", {}, False), ("2026-12-23", {}, True)])
    assert [c["h"] for c in t["cols"]] == ["Previous market day", "Today", "Next day"] and t["cols"][2]["d"] == "23-Dec-2026"
    assert list(dict.fromkeys(r["g"] for r in t["rows"])) == ["Price", "Levels", "Future", "Calls", "Puts", "Participants"]
    assert all([c["t"] for c in r["c"]] == ["Not available", "Not available", "\u2013"] for r in t["rows"])  # every source missing
    assert not any(k.endswith("*") for k in (r["k"] for r in t["rows"])) and "video_r1" not in {r["k"] for r in t["rows"]}


def test_real_21_and_22_december_with_heard_values_only_in_the_gaps(env):
    d = main.nifty_commentary_endpoint()
    assert d["error"] is None
    assert [c["t"] for c in _cells(d, "close")] == ["25,562.55", "25,465.20", "\u2013"]
    assert _cells(d, "high")[1] == {"t": "25,609.55", "s": "own"}  # heard 25,610 too: our value wins
    assert _cells(d, "fut_doi")[0] == {"t": "+115,570", "s": "own"} and _cells(d, "fut_close")[0]["t"] == "25,597.40"
    assert "25,600 CE: +11,524,370" in _cells(d, "call_add")[0]["t"] and _cells(d, "put_wall")[0]["t"] == "25,500 PE: 10,128,950"
    assert _cells(d, "fut_cvd")[0] == {"t": "-167,000", "s": "heard"}
    assert _cells(d, "r1")[2] == {"t": "25,633.88", "s": "own"} and _cells(d, "video_r1")[2] == {"t": "25,565", "s": "heard"}
    assert _cells(d, "range")[2]["t"] == "25,251 - 25,680"
    for r in d["table"]["rows"]:  # no observed number is ever carried into the next day
        assert r["g"] in ("Levels",) or r["k"].endswith("_trig") or r["c"][2]["t"] == "\u2013", r


def test_heard_values_never_leak_to_other_dates(env):
    heard = main._nc_json("nifty_heard.json")
    assert set(heard) == {"2026-12-21", "2026-12-22", "2026-12-23"}
    assert set().union(*heard.values()) <= ROWS  # every key has its row
    c, clock = env
    for now in (dt.datetime(2026, 12, 24, 12, 0), dt.datetime(2026, 12, 29, 9, 0), dt.datetime(2027, 1, 5, 12, 0)):
        clock["now"] = now
        main._NC.update(out=None)
        d = main.nifty_commentary_endpoint()
        for r in d["table"]["rows"]:
            for col, x in zip(d["table"]["cols"], r["c"]):
                day = dt.datetime.strptime(col["d"], "%d-%b-%Y").date().isoformat()
                assert x["s"] != "heard" or heard[day][r["k"]] == x["t"]
        if now.year == 2027:
            assert not any(x["s"] == "heard" for r in d["table"]["rows"] for x in r["c"])
    t = nc.table([("2026-12-20", {}, False), ("2026-12-21", {}, False), ("2026-12-22", {}, True)], heard)
    assert all(r["c"][2]["s"] == "none" for r in t["rows"])  # 22-Dec as the NEXT day shows none of the numbers heard about it


def _flow(day, net=-1000):
    row = {"date": day}
    for i, w in enumerate(("fii", "dii", "pro", "client")):
        row.update({f"{w}_fut_idx_long": 100 * (i + 1), f"{w}_fut_idx_short": 100 * (i + 1) - net, f"{w}_fut_idx_net": net,
                    f"{w}_opt_idx_call_net": 50 + i, f"{w}_opt_idx_put_net": None})
    return row


def test_a_full_day_fills_today_and_rolls_into_previous_after_a_restart(env, monkeypatch):
    c, clock = env
    main._FNO_KOTAK_CONTRACTS["NIFTY"] = {"day": "x", "segment": "nse_fo", "rows": [(dt.date(2026, 12, 29), 25450.0, "CE", "1", 65)]}
    clock["now"] = dt.datetime(2026, 12, 23, 15, 46)
    ts = (clock["now"] - dt.timedelta(minutes=330) - dt.datetime(1970, 1, 1)).total_seconds()
    monkeypatch.setattr(main.time, "time", lambda: ts)
    monkeypatch.setattr(main, "_fno_index_day_changes", lambda: None)
    for i, m in enumerate(main._fno_tape_minutes("x")):
        up = i < 200
        c.execute("INSERT INTO fno_tape (day, minute, payload) VALUES ('2026-12-23',?,?)", (m, json.dumps(_payload(
            i, 25500 + (i if up else 400 - i), ce=100 + (i if up else 400 - i), pe=300 - i / 2, vol=1000 + 10 * i))))
    c.commit()
    d = main.nifty_commentary_endpoint()
    assert d["error"] is None and _cells(d, "call_px")[1]["s"] == "own" and "25,450 CE" in _cells(d, "call_px")[1]["t"]
    assert _cells(d, "call_cvd")[1]["t"].startswith("25,450 CE: +") and "PE: -243,750" in _cells(d, "put_cvd")[1]["t"]  # 375 x 10 x 65, all falling
    assert _cells(d, "fut_vwap")[1]["s"] == "own" and "CE" in _cells(d, "call_trig")[2]["t"]
    assert main._nifty_commentary_maybe_save() is True
    assert len(c.execute("SELECT candidate FROM fno_momo_scan_log").fetchone()[0]) < 6000
    # the evening file arrives after the save, from the background loader
    main._NC_FLOWS["by_day"] = {"2026-12-23": _flow("2026-12-23"), "2026-12-22": _flow("2026-12-22", -400)}
    assert main._nc_flows_attach() == 1 and main._nc_flows_attach() == 0
    today = {r["k"]: r["c"][1]["t"] for r in d["table"]["rows"] if r["g"] in ("Future", "Calls", "Puts")}
    c.execute("DELETE FROM fno_tape")
    c.commit()
    main._NC_FLOWS["by_day"] = {}
    main._FNO_KOTAK_CONTRACTS.clear()
    for k in ("acc", "acc_prev", "acc_bg"):
        main._NC.pop(k, None)
    main._NC.update(out=None)
    clock["now"] = dt.datetime(2026, 12, 24, 9, 30)
    c.execute("INSERT INTO fno_tape (day, minute, payload) VALUES ('2026-12-24','09:15',?)", (json.dumps(_payload(0, 25600)),))
    c.commit()
    d = main.nifty_commentary_endpoint()
    assert d["table"]["cols"][0]["d"] == "23-Dec-2026"
    prev = {r["k"]: r["c"][0]["t"] for r in d["table"]["rows"] if r["g"] in ("Future", "Calls", "Puts")}
    same = [k for k in today if not k.endswith("_trig") and "vwap" not in k]
    assert {k: prev[k] for k in same} == {k: today[k] for k in same}
    assert _cells(d, "fii_fut")[0]["t"] == "-1,000" and _cells(d, "fii_fut_chg")[0]["t"] == "longs +0, shorts +600"
    assert _cells(d, "fii_put")[0]["t"] == "Not available"  # published as null: said, not guessed


def test_new_open_interest_is_against_the_last_close_when_known(env):
    c, clock = env
    old = {"day": "2026-12-23", "final": True, "c": 25500.0, "exp": "2026-12-29", "lot": 65, "oi": {"25450": [4000, 6000]}, "fut": {"oi": 190000}}
    c.execute("INSERT INTO fno_momo_scan_log (tag, day, ts, entered, candidate, checked) VALUES (?, '2026-12-23', 1, 0, ?, '[]')", (main._NC_TAG, json.dumps(old)))
    clock["now"] = dt.datetime(2026, 12, 24, 11, 0)
    _tape(c, "2026-12-24", ["09:15", "10:59"])
    d = main._nc_digest(c, dt.date(2026, 12, 24), main._nc_digests(c))
    assert d["doi"]["25450"] == [5050 - 4000, 4980 - 6000] and d["fut"]["oi_chg"] == 200001 - 190000 and d["lot"] == 65


def test_cvd_estimate_only_from_volume_that_can_carry_it():
    def acc(vols, every=1):
        a = nc.TapeAcc("2026-12-23")
        for i, m in enumerate(main._fno_tape_minutes("x")[:120]):
            p = _payload(i, 25500 + i, ce=100 + i, vol=vols(i))
            if i % every:
                p["rows"]["NIFTY"] = [r for r in p["rows"]["NIFTY"] if "25400" in r[0]]
            a.add(m, p)
        return a.options("2026-12-23", True)
    assert acc(lambda i: 1000 + 10 * i)["cvd"]["25450"][0] == 1190
    assert acc(lambda i: 1000 + 10 * (i % 7))["cvd"]["25450"][0] is None  # cumulative volume runs backwards
    assert acc(lambda i: 1000 + 10 * i, every=2)["cvd"]["25450"][0] is None  # seen in half the minutes only


def test_participant_loader_keeps_the_last_good_copy_and_never_runs_on_a_page_load(env):
    class R:
        def __init__(self, p):
            self.p = p

        def raise_for_status(self):
            pass

        def json(self):
            return self.p
    asked = []
    assert main._nc_flows_load(lambda u, timeout: asked.append((u, timeout)) or R({**_flow("2026-12-22"), "history": [_flow("2026-12-21")]})) == 2
    assert asked[0][0].endswith("/releases/download/market-data-v1/fii_dii_flows.json") and asked[0][1] <= 15

    def down(u, timeout):
        raise OSError("down")
    assert main._nc_flows_load(down) == 0 and len(main._NC_FLOWS["by_day"]) == 2
    d = main.nifty_commentary_endpoint()  # the fixture fails on any network call
    assert _cells(d, "fii_fut")[1] == {"t": "-1,000", "s": "own"}
    assert "Foreign funds (FII) lean negative, due to a net -1,000" in " ".join(d["blocks"][2]["lines"])


def test_page_markup_for_the_table():
    html = (ROOT / "static" / "trade-view6.html").read_text(encoding="utf-8")
    assert html.index('id="ncblocks"') < html.index('id="nctable"') < html.index('id="pvar"')
    wrap = html[html.index('id="ncwrap"'):html.index('id="nctable"')]
    assert "overflow:auto" in wrap and "max-height" in wrap  # scrolls inside its own box on a phone
    phone = html[html.index("@media (max-width:640px)"):html.index("</style>")]
    assert "table-layout:fixed" in phone and "position:sticky" in phone  # values stay visible beside the name
    assert "heard, not checked" in html and "innerHTML" not in html[html.index("function drawTable"):html.index('fetch("/nifty-commentary")')]


def test_page_block_and_speed(env):
    c, clock = env
    html = (ROOT / "static" / "trade-view6.html").read_text(encoding="utf-8")
    assert html.index('id="ncblocks"') < html.index('id="pvar"') and '"/nifty-commentary"' in html
    clock["now"] = dt.datetime(2026, 12, 23, 15, 35)
    p = _payload(1, 25500)
    p["rows"].update({u: p["rows"]["NIFTY"] * 7 for u in ("NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY")})
    raw = json.dumps(p)
    c.executemany("INSERT INTO fno_tape (day, minute, payload) VALUES ('2026-12-23',?,?)", [(m, raw) for m in main._fno_tape_minutes("x")])
    c.commit()
    t = time.perf_counter()
    main.nifty_commentary_endpoint()
    first = time.perf_counter() - t
    main._NC["out_ts"] = 0
    t = time.perf_counter()
    main.nifty_commentary_endpoint()
    print("first", round(first, 2), "s; next", round(time.perf_counter() - t, 3), "s")
    assert first < 5
