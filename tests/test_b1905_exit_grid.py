"""B-1905: extended stop / exit grid for the books 7-12 replays (R targets, breakeven at 0.5R / 1R, trail armed at 1R)
and the 1m job (Yahoo 4 x 7-day windows)."""
import importlib.util
import pathlib

import numpy as np

import book1012
import book789

R = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("b789job_x", R / "scripts" / "book789_main_replay_job.py")
JOB = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(JOB)


def _bars(rows):
    a = np.array(rows, float)
    return {"Open": a[:, 0], "High": a[:, 1], "Low": a[:, 2], "Close": a[:, 3]}


def _pre(n):
    z = np.zeros(n, bool)
    return {"xl": z, "xs": z, "eod": z}


def _run(rows, mode, ep=100.0, stop=98.0, k_atr=2.0, d="long"):
    bars, st = _bars(rows), {"stop": stop, "risk": abs(ep - stop), "best": ep, "k_atr": k_atr}
    for j in range(len(rows)):
        r = book789.exit_reason(bars, d, 0, ep, st, 99, j, _pre(len(rows)), mode)
        if r:
            return j, r, st
    return None, None, st


def test_spec_and_reexport():
    assert set(book789.EXITS) <= set(book789.EXITS_EXT) and book1012.EXIT_SPEC is book789.EXIT_SPEC
    assert book789.ATR_KS_EXT[:2] == (0.5, 1.0) and "1m" in book789.INTRADAY and "1m" in book789.HOLD


def test_r_targets():
    rows = [[100, 101.1, 99.5, 101], [101, 102.1, 100.5, 102], [102, 106.5, 101.5, 106]]
    assert _run(rows, "tgt1r")[1] == ("target", 102.0) and _run(rows, "tgt1r")[0] == 1
    assert _run(rows, "tgt1d5r")[1] == ("target", 103.0)
    assert _run(rows, "tgt2r")[1] == ("target", 104.0)
    assert _run(rows, "tgt3r")[1] == ("target", 106.0)
    assert _run(rows, "fixed")[1] is None


def test_breakeven_moves_stop_from_next_bar():
    rows = [[100, 101.2, 99.0, 100.5], [100.5, 100.8, 99.8, 100.2]]  # +0.6R high on bar 0, back below entry on bar 1
    j, r, _ = _run(rows, "be05r")
    assert j == 1 and r == ("stop", 100.0)
    assert _run(rows, "be1r")[1] is None  # 1R never reached: stop stays at 98
    assert _run(rows, "fixed")[1] is None


def test_trail_armed_only_after_1r():
    rows = [[100, 101, 99.5, 101], [101, 101, 98.9, 99.5]]  # best close +0.5R: plain trail stop -> 99, armed trail not
    assert _run(rows, "trail")[1] == ("stop", 99.0)
    assert _run(rows, "trail1r")[1] is None
    rows2 = [[100, 103, 99.5, 102.5], [102.5, 102.6, 100.4, 101]]  # best close +1.25R: armed, stop -> 100.5
    assert _run(rows2, "trail1r")[1] == ("stop", 100.5)


def test_short_breakeven_and_target():
    rows = [[100, 100.5, 98.9, 99.5], [99.5, 100.3, 99.2, 100]]
    assert _run(rows, "be05r", stop=102.0, d="short")[1] == ("stop", 100.0)
    assert _run([[100, 100.2, 97.9, 98]], "tgt1r", stop=102.0, d="short")[1] == ("target", 98.0)


def test_job_grid_and_parse():
    assert JOB.parse_job("1m_s2of6") == ("1m", 2, 6) and JOB.parse_job("1h_x_s1of4") == ("1h", 1, 4)
    full = len(book789.ATR_KS_EXT) * len(book789.EXITS_EXT)
    assert len(JOB.grid("1m")) == full and len(JOB.grid("1h")) == 9 and len(JOB.grid("1h_x")) == full - 9
    assert not set(JOB.grid("4h_x")) & set(JOB.grid("4h"))


def test_registry_pattern_takes_new_files():
    import strategy_registry_book789 as r
    for f in ("book789_main_replay_1m_s0of6.json", "book1012_main_replay_1h_x_s3of4.json", "book789_main_replay_1d.json"):
        assert r._PAT.search(f)


def test_b1908_percent_trails():
    rows = [[100, 111, 99.5, 110], [110, 110, 107.7, 108], [108, 108, 104.4, 105]]
    # best close 110: 2% trail -> 107.8 (hit on bar 2); 5% trail -> 104.5 (hit on bar 3); k_atr ignored
    assert _run(rows, "trail2pct", k_atr=50.0)[1] == ("stop", 107.8)
    j, r, _ = _run(rows, "trail5pct", k_atr=50.0)
    assert j == 2 and r[0] == "stop" and abs(r[1] - 104.5) < 1e-9
    short = [[100, 100.5, 90, 90], [90, 91.9, 89, 91]]  # short: best 90 -> 2% trail 91.8
    assert _run(short, "trail2pct", stop=102.0, d="short")[1] == ("stop", 91.8)
    assert {"trail2pct", "trail5pct"} <= set(book789.EXITS_EXT)
