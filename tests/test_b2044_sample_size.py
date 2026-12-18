"""B-2044: more sample for MCX / index PFnet and hold time (full daily history, our own recorded intraday bars,
Brent as a pool-only crude proxy, report-only shrunk PFnet and 'no losses' label)."""
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import mcx_category_sweep as m  # noqa: E402
import collect_proxy_candles as cp  # noqa: E402


def test_daily_reads_full_history_intraday_keeps_caps():
    assert m.TFS["1d"] == ("1d", "max")
    assert m.TFS["5m"][1] == "60d" and m.TFS["1h"][1] == "730d"


def test_shrunk_pfnet_pulls_small_samples_toward_one():
    small = m.shrunk_pfnet(5.0, 0.0, 5)  # 5 trades, no losses: finite, above 1, far below the 999 marker
    assert small is not None and 1.0 < small < 5
    big = m.shrunk_pfnet(300.0, 200.0, 500)  # big sample barely moves from its raw 1.5
    assert abs(big - 1.5) < 0.05
    assert m.shrunk_pfnet(0.0, 0.0, 0) is None


def test_pool_labels_no_losses_and_adds_shrunk():
    cells = {"a": {"pooled_key": "k", "sum_win": 3.0, "sum_loss": 0.0, "n": 3, "sym": "gc", "family": "f", "tf": "1d",
                   "dir": "long", "category": "swing"},
             "b": {"pooled_key": "k", "sum_win": 1.0, "sum_loss": 0.0, "n": 1, "sym": "bz", "family": "f", "tf": "1d",
                   "dir": "long", "category": "swing"}}
    g = m.pool(cells)["k"]
    assert g["no_losses"] is True and g["pfnet"] is None and g["n"] == 4 and "bz" in g["syms"]
    assert g["pfnet_shrunk"] is not None and g["pfnet_shrunk"] > 1.0


def test_brent_is_pool_only_never_wired():
    import gen_mcx_intraday_cells as gen
    assert m.POOL_ONLY_SYMS == {"bz": "BZ=F"} and "bz" not in m.SYMS and "bz" not in gen._SYMS


def test_recorder_roundtrip_and_merge(tmp_path):
    idx = pd.date_range("2026-12-17 04:00", periods=4, freq="5min", tz="UTC")
    y = pd.DataFrame({"Open": [1, 2, 3, 4.0], "High": [1, 2, 3, 4.0], "Low": [1, 2, 3, 4.0], "Close": [1, 2, 3, 4.0],
                      "Volume": [1, 1, 1, 1]}, index=idx)
    p = m.recorded_path("GC=F", "5m", str(tmp_path))
    assert p.endswith(os.path.join("5m", "GC_F.csv.gz"))
    assert cp.merge_write(p, cp.to_rows(y.iloc[:3])) == 3
    assert cp.merge_write(p, cp.to_rows(y.iloc[1:])) == 4  # overlap de-duplicated
    rec = m.load_recorded("GC=F", "5m", str(tmp_path))
    assert len(rec) == 4 and str(rec.index.tz) == "UTC"
    live = y.iloc[2:].copy()
    live["Close"] = [30.0, 40.0]
    out = m.merge_recorded(live, rec)
    assert len(out) == 4 and list(out["Close"]) == [1.0, 2.0, 30.0, 40.0]  # Yahoo wins on overlap, sorted
    assert m.load_recorded("NONE", "5m", str(tmp_path)).empty


def test_index_profile_clears_pool_only():
    import index_category_sweep as ix
    saved = {a: getattr(m, a) for a in ("SYMS", "DROPPED_SYMS", "POOL_ONLY_SYMS", "SESSION_OPEN_MIN", "SESSION_END_MIN",
                                         "INTRADAY_FLAT_MIN", "ENTRY_CUTOFF_MIN", "INTRADAY_TFS", "SAME_DAY_ALL",
                                         "UNIVERSE", "RUN_REF", "intraday_bounds")}
    try:
        ix.apply_index_profile()
        assert m.POOL_ONLY_SYMS == {}
    finally:
        for a, v in saved.items():
            setattr(m, a, v)
