"""B-1899 replay: synthetic leg through the real close-trail; arm delay and mirrored paper exits behave."""
import datetime as dt
import gzip
import importlib.util
import json
import pathlib

R = pathlib.Path(__file__).resolve().parents[1]
_s = importlib.util.spec_from_file_location("rp", R / "scripts" / "b1899_v6_replay.py")
rp = importlib.util.module_from_spec(_s)
_s.loader.exec_module(rp)
T0 = dt.datetime(2026, 12, 7, 10, 0, tzinfo=rp.IST).timestamp()


def _candles(tmp_path, closes):
    rows = [{"instrument_token": "T1", "underlying": "NIFTY", "right": "CE", "strike": 25850, "expiry": "08-Dec-2026",
             "bucket_start_ts": T0 + 300 * i, "open": c, "high": c + 0.2, "low": c - 0.2, "close": c}
            for i, c in enumerate(closes)]
    p = tmp_path / "2026-12-07.json.gz"
    with gzip.open(p, "wt") as f:
        json.dump({"rows": rows}, f)
    return rp.load_candles([str(p)])


def _trade(reason="trailing_sl"):
    return {"contract": "NIFTY 25850 CE 08-Dec-2026", "opened_ts": T0 + 10, "entry_price": 100.0, "tag": "x",
            "net_pct": -3.0, "close_reason": reason, "close_ts": T0 + 100, "close_price": 98.0}


def test_close_trail_exit_and_token_match(tmp_path):
    c = _candles(tmp_path, [100, 104, 106, 99, 98])
    t = _trade()
    assert rp._token(c, t) == "T1"
    px, why = rp.sim_b1897(c, t, {"trail": 0.05}, "T1", 120)
    assert why == "close_trail" and px == 99


def test_mirrored_paper_hold_exit(tmp_path):
    c = _candles(tmp_path, [100, 101, 102])
    px, why = rp.sim_b1897(c, _trade("time_exit_15min"), {"trail": 0.05}, "T1", 120)
    assert why == "paper_exit" and px == 98.0


def test_stats():
    s = rp.stats([2.0, -1.0, 1.0])
    assert s["pfnet"] == 3.0 and s["n"] == 3


def test_export_call_put_match_paper_ce_pe(tmp_path):
    """The candle export says call / put, the paper legs CE / PE: without the mapping no leg finds its candles."""
    p = tmp_path / "2026-12-07.json.gz"
    with gzip.open(p, "wt") as f:
        json.dump({"rows": [{"instrument_token": "C1", "underlying": "NIFTY", "right": "call", "strike": 25850, "expiry": "2026-12-08",
                             "bucket_start_ts": T0, "open": 1, "high": 1, "low": 1, "close": 1}]}, f)
    assert rp._token(rp.load_candles([str(p)]), _trade()) == "C1"
