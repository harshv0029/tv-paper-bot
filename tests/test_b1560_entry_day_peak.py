"""B-1560: the ltNe trail counts the entry bar's own high, the ltN trail does not; everything after that is the same."""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import swing_bandcap as bc  # noqa: E402

DF = pd.DataFrame({"Date": ["2026-01-05", "2026-01-06", "2026-01-07"], "Open": [100.0, 104, 107], "High": [110.0, 108, 112],
                   "Low": [99.0, 103, 100], "Close": [105.0, 107, 101]})  # entry at 100 on day 1, stop 90 (R = 10)


def _hits(mode, side="long", df=DF, stop=90.0, ep=100.0):
    bc.reset_trail()
    band = bc.make_band(df, mode)
    return [bc.band_hit(band, df, j, stop, side, ep) for j in (1, 2)]


def test_entry_bar_high_joins_the_peak_only_in_the_new_mode():
    assert _hits("live_lt0d5")[0] is None                                   # peak = entry 100: stop 95
    assert _hits("live_lt0d5e")[0] == (104.0, "trail_stop_hit")             # peak 110: stop 105, the open 104 is under it
    calm = DF.assign(High=[101.0, 108, 112])
    assert _hits("live_lt0d5", df=calm)[1] == (103.0, "trail_stop_hit")     # same from the next bar on (peak 108)
    assert _hits("live_lt0d5e", df=calm)[1] == (103.0, "trail_stop_hit")


def test_short_mirror_and_tags():
    up = pd.DataFrame({"Date": DF["Date"], "Open": [100.0, 96, 93], "High": [101.0, 97, 100], "Low": [90.0, 92, 88], "Close": [95.0, 93, 99]})
    assert _hits("live_lt0d5", "short", up, 110.0)[0] is None
    assert _hits("live_lt0d5e", "short", up, 110.0)[0] == (96.0, "trail_stop_hit")
    assert bc.band_tag("f__v__long__1d__atr2__v1", "live_lt1e") == "f__v__long__1d__atr2_rsbandfloor_trailltp1reod__v1"
    assert not set(bc.EOD_MODES) & set(bc.TRAIL_MODES)
