"""B-1910: the per-symbol attribution script runs the grid's own walk and reports PFnet without the top symbols."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def test_attrib_on_synthetic(monkeypatch):
    monkeypatch.setenv("SYNTHETIC", "1")
    import main as m
    import b1910_attrib as A
    J, B = A.J, A.B
    fam, var, pn, pv = next(J.cells())
    tags = {B.tag(fam, var, "long", "4h", pn, pv, 0.5, "trail")}
    assert len(A.wanted_cells("4h", tags)) == 1
    res = A.run(m, "4h", tags, J.synthetic_frames("4h", 2).items(), None)
    r = res["tags"][next(iter(tags))]
    assert r["n"] > 0 and set(r["pfnet_without_top"]) == {"1", "3", "5", "10"}
    assert r["top_symbols"] and r["top_symbols"][0]["symbol"].startswith("SYN")
    assert A._pf([0.1, -0.05]) == 2.0 and A._pf([0.1]) is None


def test_keep_frame_drops_bad_open_high_low():
    import numpy as np
    import pandas as pd
    import book789_main_replay_job as J
    n = J.MIN_BARS + 5
    c = np.full(n, 100.0)
    base = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c})
    assert J.keep_frame(base)
    for col, val in (("Open", 2.0), ("High", 400.0), ("Low", 3.0)):
        bad = base.copy()
        bad.loc[50, col] = val
        assert not J.keep_frame(bad), col
    ok = base.copy()
    ok.loc[50, "High"] = 119.0  # a 19% intrabar spike inside the circuit band stays
    assert J.keep_frame(ok)
