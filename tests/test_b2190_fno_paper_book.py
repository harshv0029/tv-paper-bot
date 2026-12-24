"""B-2190: the option, spread and index-future rules on the minute tape: entry on a real quote, stop first at the price seen, no rule without a
stop, a finished day is never worked out again."""
import datetime as dt
import gzip
import json
import sys

import pytest

sys.path.insert(0, "scripts")
import fno_paper_book as F  # noqa: E402

DAY, NEXT = dt.date(2026, 12, 23), dt.date(2026, 12, 24)
REAL_DAY = F.Day
COLS = ["contract", "lastPrice", "delta", "underlyingValue"]


def snaps(spot, px, name="NIFTY", exp="29-Dec-2026"):
    """spot(minute), px(minute, strike, cp) -> quote or None; 09:16 to 15:29."""
    out = []
    for m in range(9 * 60 + 16, 15 * 60 + 30):
        rows = [[f"{name} {k} {cp} {exp}", px(m, k, cp), .5 if k == 25000 else .25, spot(m)] for k in range(24500, 25550, 50) for cp in ("CE", "PE")]
        out.append({"cols": COLS, "minute": f"{m // 60:02d}:{m % 60:02d}", "rows": {name: [r for r in rows if r[1]]}})
    return out


def day_of(monkeypatch, spot, px, exp="29-Dec-2026", bars=None):
    d = object.__new__(REAL_DAY)
    d.day, d.next_session, d.lost, d.out, d._c = DAY, NEXT, F.collections.Counter(), [], {}
    d.tape = {"NIFTY": F.Tape(DAY, "NIFTY", snaps(spot, px, exp=exp))}
    rows = bars or [(dt.datetime(2026, 12, 23, 9, 15) + dt.timedelta(minutes=5 * i), *[spot(9 * 60 + 16 + 5 * i)] * 4) for i in range(75)]
    monkeypatch.setattr(F.G, "load", lambda tf, fn: rows)
    monkeypatch.setattr(F.B, "vix_prev", lambda day: (12.0, 0.0))
    monkeypatch.setattr(REAL_DAY, "atr", lambda self, n, tf: [20.0] * len(rows))
    return d


def test_bought_option_uses_the_quote_and_stops_when_the_index_does(monkeypatch):
    spot = lambda m: 25000.0 if m < 600 else 24970.0  # noqa: E731 - falls 30 points at 10:00
    d = day_of(monkeypatch, spot, lambda m, k, cp: 100.0 if m < 600 else 80.0)
    F.single(d, "ivrv_gamma__x", "NIFTY", "5m", (DAY, 1, 5, list(range(5, 71))), 1.0, "close")
    tag, r = d.out[0]
    assert r["s"] == "NIFTY 25000 CE 29-Dec-2026" and r["ep"] == 100.0 and r["st"] == 24980.0 and r["t"] == "09:45-10:00"
    assert r["n"] == pytest.approx((80 - 100 - .005 * 2 * 100) / 100 * 100 - .8)


def test_no_quote_means_no_trade_and_it_is_counted(monkeypatch):
    d = day_of(monkeypatch, lambda m: 25000.0, lambda m, k, cp: 50.0 if k != 25000 or m > 700 else None)
    F.single(d, "ivrv_gamma__x", "NIFTY", "5m", (DAY, 1, 5, list(range(5, 71))), 1.0, "close")
    assert not d.out and d.lost["NIFTY no quote"] == 1


def test_a_strike_that_leaves_the_tape_is_priced_from_its_last_time_value(monkeypatch):
    d = day_of(monkeypatch, lambda m: 25000.0 + (m - 556), lambda m, k, cp: max(25000.0 + (m - 556) - k, 0) + 10 if m < 700 or k != 25000 else None)
    t = d.tape["NIFTY"]
    assert t.price(25000, "call", 699) == 153.0 and t.price(25000, "call", 900) == pytest.approx(10 + 344)


def test_condor_stop_and_half_credit(monkeypatch):
    calm = lambda m, k, cp: 40.0 if k == 25000 else 10.0  # noqa: E731
    d = day_of(monkeypatch, lambda m: 25000.0, lambda m, k, cp: calm(m, k, cp) * (3 if m >= 660 and k == 25000 else 1), exp="24-Dec-2026")
    F.f_expiry_condor(d, "a", "NIFTY", "fly_dte1_none", "5m", "w4_sl1x")
    F.f_expiry_condor(d, "b", "NIFTY", "fly_dte0_none", "5m", "w4_sl1x")       # does not expire today
    F.f_expiry_condor(d, "c", "NIFTY", "fly_dte1_vixge15", "5m", "w4_sl1x")    # VIX 12
    assert [t for t, _r in d.out] == ["a"] and d.out[0][1]["r"] == "stop" and d.out[0][1]["t"].endswith("11:00") and d.out[0][1]["ep"] == 60.0 and d.out[0][1]["st"] == 120.0


def test_view6_premium_stop(monkeypatch):
    d = day_of(monkeypatch, lambda m: 25000.0, lambda m, k, cp: 100.0 if m < 590 else 96.0)
    monkeypatch.setattr(F.Day, "gap", lambda self, n, tf: [(DAY, .8, 5, list(range(5, 71)))])
    F.f_idxgap_v6x(d, "a", "NIFTY", "cont_g0d6_w30_otm0", "5m", "trail3arm1r_hold15")
    assert d.out[0][1]["r"] == "stop" and d.out[0][1]["st"] == 97.0 and d.out[0][1]["t"] == "09:45-09:50"


@pytest.mark.parametrize("tag,ok", [("expiry_condor__fly_dte0_none__short_opt__5m__w4_hold__v1", False), ("expiry_condor__fly_dte0_none__short_opt__5m__w4_tp50__v1", False),
                                    ("expiry_condor__fly_dte0_none__short_opt__5m__w4_tp50_sl1x__v1", True), ("trend_debit__orb_none_w2__long_opt__5m__atr2d5_r2__v1", True)])
def test_a_rule_without_a_stop_is_refused(tag, ok, monkeypatch):
    assert F.has_stop(tag) is ok
    if not ok:
        monkeypatch.setattr(F, "use_store", lambda day: None)
        monkeypatch.setattr(F, "Day", lambda *a: day_of(monkeypatch, lambda m: 25000.0, lambda m, k, cp: 50.0))
        with pytest.raises(ValueError, match="without a stop"):
            F.day_trades(DAY, [tag], "", NEXT)


def test_a_finished_day_is_read_back_not_worked_out_again(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(F, "day_trades", lambda *a: asked.append(1) or ([("t", {"n": 1.0})], {}))
    one = F.one_day(DAY, ["t"], str(tmp_path), NEXT)
    assert F.one_day(DAY, ["t", "u"], str(tmp_path), NEXT) == json.loads(json.dumps(one)) and asked == [1]
    assert json.loads(gzip.open(tmp_path / "fno_paper_2026-12-23.json.gz").read())["day"] == "2026-12-23"


def test_index_exit_and_gap_code_are_the_tests_own():
    assert F.B.under_exit.__module__ == "b2075_iv_families" and F.G.trades_for.__module__ == "b2022_idxgap_options" and F.T.walk.__module__ == "b2101_gtt_options"


def test_sold_option_stop_and_target(monkeypatch):
    """B-2194: a rise is sold as a put; out at the premium stop or when the target share of the credit is earned."""
    d = day_of(monkeypatch, lambda m: 25000.0, lambda m, k, cp: 100.0 if m < 600 else 160.0 if m < 700 else 40.0)
    monkeypatch.setattr(F.Day, "trig", lambda self, n, tf, kind, cut: [(DAY, 1, 5, list(range(5, 71)))])
    monkeypatch.setattr(F.Day, "rv", lambda self, n: {})
    F.f_sold(d, "a", "NIFTY", "orb_none_c1330_otm0", "5m", "sl50_tp50")
    F.f_sold(d, "b", "NIFTY", "orb_none_c1330_otm0", "5m", "sl100_tp50")
    F.f_sold(d, "c", "NIFTY", "orb_none_c1330_otm0_w2", "5m", "sl50_close")    # both legs cost the same: nothing received
    a, b = (r for _t, r in d.out)
    assert a["s"] == "sold NIFTY 25000 PE 29-Dec-2026" and a["st"] == 150.0 and a["r"] == "stop" and a["t"] == "09:45-10:00" and a["n"] < 0
    assert b["r"] == "target" and b["t"] == "09:45-11:40" and b["n"] > 0 and d.lost["NIFTY seller: no usable credit"] == 1


def test_seller_research_tries_the_stop_before_the_target():
    import b2194_sellers as Z
    assert Z.outcome(100, [120, 160], [40, 40], .5, .5) == (0, 40) and Z.outcome(100, [160], [40], .5, .5) == (0, 150) and Z.outcome(100, [110, 110], [95, 90], .5, None) == (1, 90)
    assert Z.legs_of("NIFTY", 25010.0, 1, 2, 4) == [(24900, "put", -1), (24700, "put", 1)] and Z.legs_of("NIFTY", 25010.0, -1, 0, 0) == [(25000, "call", -1)]


def test_seller_twin_mirrors_the_bought_trade_with_its_own_stop(monkeypatch):
    """B-2191: sold when the bought option goes in, bought back when it goes out or at the variant's stop width above the lowest price."""
    ts = lambda h, m: (dt.datetime(2026, 12, 23, h, m) - dt.timedelta(minutes=330) - dt.datetime(1970, 1, 1)).total_seconds()  # noqa: E731
    tape = F.Tape(DAY, "NIFTY", snaps(lambda m: 25000.0, lambda m, k, cp: 50.0 if cp == "CE" else 100.0 if m < 620 else 90.0 if m < 640 else 95.0))
    monkeypatch.setattr(F, "tapes", lambda *a: {"NIFTY": tape})
    row = {"tag": "v", "day": "2026-12-23", "status": "closed", "close_reason": "trailing_sl", "contract": "NIFTY 25000 CE 29-Dec-2026", "opened_ts": ts(10, 0), "close_ts": ts(10, 30)}
    out, lost = F.view6_sold(DAY, "", [row, dict(row, tag="w", close_ts=ts(11, 0)), dict(row, tag="unknown"), dict(row, day="2026-12-22")], {"v": .03, "w": .03})
    (t1, a), (t2, b) = out
    assert (t1, a["s"], a["st"], a["r"], a["t"]) == ("v__sold", "sold NIFTY 25000 PE 29-Dec-2026", 103.0, "bought twin closed", "10:00-10:30") and a["n"] > 0
    assert (t2, b["r"], b["t"]) == ("w__sold", "stop", "10:00-10:40") and sum(lost.values()) == 1
