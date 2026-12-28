"""B-791: the trail width is changed for the replay only, and a wider trail holds longer."""
import os
import sys
import types

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import confidence_threshold_sweep as ct  # noqa: E402
import vcp_trail_width_research as v  # noqa: E402


def test_width_is_restored_and_changes_the_exit():
    import main
    n = 400
    close = [100.0] * 300 + [100 + k for k in range(20)] + [119 - 0.5 * k for k in range(80)]
    df = pd.DataFrame({"Date": pd.bdate_range("2024-01-01", periods=n).strftime("%Y-%m-%d"), "Open": close, "High": close,
                       "Low": close, "Close": close, "Volume": 1e5})
    fires = {300}
    m = types.SimpleNamespace(**{k: getattr(main, k) for k in ("NSE_STOCK_PARAM_OVERRIDES", "NSE_STOCK_DEFAULT_PARAMS",
                                                               "_trend_confidence", "_moving_average", "CAPITAL_TRANCHES")})
    m.MINERVINI_ATR_STOP_MULT = 2.0
    m.sig = lambda d: {"entry_price": 100.0, "stop_loss": 90.0, "atr_at_entry": 1.0} if len(d) - 1 in fires else None

    def ex(d, day, stop, atr, best):
        c = d["Close"].iloc[-1]
        best = max(best, c)
        return ("trail_stop_hit" if c <= max(stop, best - m.MINERVINI_ATR_STOP_MULT * atr) else None), best
    m.ex = ex
    spec = ct.STRATEGIES["minervini_vcp_long"]
    spec = type(spec)(spec.key, spec.family, "long", "sig", "ex", "chandelier")
    acc = v.replay(m, {"A.NS": df}, spec)
    held = [ct.metrics_from_sums(acc[k].total)["avg_held_days"] for k in v.MULTS]
    assert held == sorted(held) and held[0] < held[-1]
    assert m.MINERVINI_ATR_STOP_MULT == 2.0
