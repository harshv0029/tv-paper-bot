"""B-2052 Greeks grid (_c5_), B-2053 options-led direction (_c6_), B-2054 hourly tape journal parts. PAPER ONLY."""
import os
import pathlib
import sqlite3
import time

os.environ.setdefault("DISABLE_SCHEDULER", "1")
import main  # noqa: E402


def test_grids_unique_parked_and_registered():
    c5, c6 = main.FNO_MOMO_B2052_GRID, main.FNO_MOMO_B2053_GRID
    assert len(c5) == 32 and len(c6) == 10
    tags = [v["tag"] for v in c5 + c6]
    assert len(set(tags)) == 42
    all_tags = [v["tag"] for v in main.FNO_MOMO_ALL_VARIANTS]
    assert len(all_tags) == len(set(all_tags))
    assert all(main._fno_v6_parked(t) and t in main.FNO_V6_PARKED_TAGS for t in tags)
    import strategy_registry as sr
    names = {s.name for s in sr.REGISTRY}
    assert all(t in names for t in tags)


def test_trail_arms_only_after_one_r():
    v = main.FNO_MOMO_B2052_GRID[0]
    row = {"stop_price": 97.0, "entry_price": 100.0}
    assert main._fno_momo_trail_stop(v, row, 102.9) == 97.0  # not armed: the initial stop rests
    assert main._fno_momo_trail_stop(v, row, 110.0) == round(110 * 0.97, 4)  # armed at +3% (1R)
    assert main._fno_momo_trail_stop(v, {"stop_price": 106.7, "entry_price": 100.0}, 105.0) == 106.7  # never lowers
    plain = {"trail": 0.02}
    assert main._fno_momo_trail_stop(plain, row, 102.0) == round(102 * 0.98, 4)  # earlier variants unchanged


def _leg(k, ot, oi, px=50.0, iv=12.0):
    return {"contract": f"NIFTY {k} {ot} 23-Dec-2026", "strikePrice": k, "optionType": ot, "openInterest": oi,
            "lastPrice": px, "underlyingValue": 25600.0, "expiryDate": "23-Dec-2026", "impliedVolatility": iv}


def test_chain_factors_and_direction_modes(monkeypatch):
    monkeypatch.setattr(main, "_fno_option_metrics", lambda r, now: {"iv_pct": 12.0 if r["optionType"] == "CE" else 13.0})
    rows = [_leg(k, ot, 1000.0) for k in range(25400, 25850, 50) for ot in ("CE", "PE")]
    f = main._fno_chain_factors(rows, 25600, None)
    assert f["pcr_oi"] == 1.0 and f["skew"] == 1.0 and f["oi_ce_atm2"] == 5000.0
    main._FNO_FACTOR_HIST.clear()
    t0 = 1_000_000.0
    base = dict(f, pcr_oi=1.0, skew=1.0, atm_pe_px=60.0, atm_ce_px=50.0)
    cur = dict(f, pcr_oi=1.08, skew=0.3, atm_pe_px=55.0, atm_ce_px=52.0, oi_pe_atm2=5000.0 + 200.0)
    main._FNO_FACTOR_HIST["NIFTY"] = [(t0 - 900 - 30, base), (t0, cur)]
    assert main._fno_optlead_dir("NIFTY", "pcr15", t0)[0] == "CE"
    assert main._fno_optlead_dir("NIFTY", "skew15", t0)[0] == "CE"
    assert main._fno_optlead_dir("NIFTY", "oi15", t0)[0] == "CE"  # put OI added, put premium falling: writers' side
    assert main._fno_optlead_dir("NIFTY", "vote2", t0)[0] == "CE"
    assert main._fno_optlead_dir("NIFTY", "pcr30", t0) == (None, {"why": "warming_up"})
    bear = dict(cur, pcr_oi=0.9, skew=1.8)
    main._FNO_FACTOR_HIST["NIFTY"] = [(t0 - 930, base), (t0, bear)]
    assert main._fno_optlead_dir("NIFTY", "pcr15", t0)[0] == "PE"
    assert main._fno_optlead_dir("NIFTY", "skew15", t0)[0] == "PE"
    main._FNO_FACTOR_HIST.clear()


def test_c5_leg_skip_checks():
    v = main.FNO_MOMO_B2052_GRID[0]  # d20_35, dte1_2, oiany, ivany, momentum, index direction
    r = {"contract": "NIFTY 25600 CE 23-Dec-2026", "numberOfContractsTraded": 5000}
    m = {"delta": 0.30, "iv_pct": 12.0, "days_to_expiry": 1.5, "gamma": 0.002, "chg5_pct": 1.0, "chg15_pct": 2.0,
         "oi_build": "long_buildup", "atm_iv": 12.5}
    skip = lambda **kw: main._fno_c5_leg_skip(v, r, kw.get("ot", "CE"), kw.get("u", "NIFTY"), 50.0, dict(m, **kw.get("m", {})),
                                              kw.get("side", "CE"), {}, time.time(), "")
    assert skip() is None
    assert skip(u="BANKNIFTY") == "skipped_c5_index"
    assert skip(side=None) == "skipped_no_direction"
    assert skip(ot="PE") == "skipped_direction_disagrees"
    assert skip(m={"delta": 0.5}) == "skipped_delta_out_of_band"
    assert skip(m={"days_to_expiry": 0.4}) == "skipped_dte_out_of_band"
    assert skip(m={"gamma": 0.005}) == "skipped_gamma_high"
    assert skip(m={"chg5_pct": -0.1}) == "skipped_momentum_not_rising"
    ob = next(x for x in main.FNO_MOMO_B2052_GRID if "_oibuild_ivleatm" in x["tag"])
    m2 = dict(m, delta=0.30, oi_build="short_covering")
    assert main._fno_c5_leg_skip(ob, r, "CE", "NIFTY", 50.0, m2, "CE", {}, time.time(), "") == "skipped_c5_oi_build"
    m3 = dict(m, oi_build="long_buildup", iv_pct=13.0)
    assert main._fno_c5_leg_skip(ob, r, "CE", "NIFTY", 50.0, m3, "CE", {}, time.time(), "") == "skipped_iv_above_atm"
    lead = main.FNO_MOMO_B2053_GRID[0]  # no momentum need
    m4 = dict(m, delta=0.45, days_to_expiry=5.0, chg5_pct=None, chg15_pct=None)
    assert main._fno_c5_leg_skip(lead, r, "CE", "NIFTY", 50.0, m4, "CE", {}, time.time(), "") is None


def test_tape_export_since_and_factors(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    main._fno_tape_ensure(conn)
    for mi in ("09:15", "09:16", "10:00"):
        conn.execute("INSERT INTO fno_tape (day, minute, payload) VALUES (?,?,?)", ("2026-12-18", mi, "{}"))
    conn.commit()
    out = main._fno_tape_export("2026-12-18", conn=conn, since="09:15")
    assert [t["minute"] for t in out["tape"]] == ["09:16", "10:00"] and out["since"] == "09:15"
    assert main._fno_tape_export("2026-12-18", conn=conn)["minutes"] == 3
    main._FNO_FACTOR_HIST["NIFTY"] = [(1.0, {"pcr_oi": 1.1})]
    p = main._fno_tape_payload({}, {}, chains={"NIFTY": ([], 25600)})
    assert p["factors"] == {"NIFTY": {"pcr_oi": 1.1}}
    main._FNO_FACTOR_HIST.clear()


def test_journal_workflow_hourly_parts():
    s = (pathlib.Path(__file__).resolve().parents[1] / ".github/workflows/fno-tape-journal.yml").read_text()
    assert "45 4-9 * * 1-5" in s and "since=$SINCE" in s and "${DAY}_${FIRST}-${LASTM}.json.gz" in s
