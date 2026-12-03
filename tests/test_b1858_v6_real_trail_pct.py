"""B-1858 (user 2026-12-03 "It should follow real money ticker"): the real View 6 SL trails the variant's % below the
REAL contract's own peak (Kotak fill / Kotak ticks), not a fixed rupee distance off the pre-trade estimate."""
import main


def _variant(atr=False):
    for v in main.FNO_MOMO_VARIANTS:
        if abs(main._fno_momo_trail(v) - 0.05) < 1e-9 and bool(v.get("atr_stop_k")) == atr:
            return v
    return None


def _row(v, entry, trail_dist):
    return {"entry_price": entry, "strategy_tag": main.FNO_V6_REAL_TAG_PREFIX + v["tag"], "trail_dist": trail_dist}


def test_sensex_83100pe_replay_trails_pct_of_real_peak():
    v = _variant()
    assert v is not None
    r = _row(v, 155.15, round(154.55 * 0.05, 4))  # Kotak fill 155.15; old fixed distance 7.73 off the estimate
    t = main._fo_option_desired_trigger(r, 160.15, 0.0)
    assert t == round(160.15 * 0.95, 4) == 152.1425  # 152.2 low no longer hits it (old rule: 152.42)
    assert t < 152.2 < 160.15 - 7.7275


def test_kotak_fill_floors_the_peak_and_never_lowers():
    v = _variant()
    r = _row(v, 155.15, 7.7275)
    assert main._fo_option_desired_trigger(r, 154.55, 0.0) == round(155.15 * 0.95, 4)
    assert main._fo_option_desired_trigger(r, 160.0, 999.0) == 999.0


def test_unknown_tag_keeps_fixed_fallback():
    r = {"entry_price": 100.0, "strategy_tag": main.FNO_V6_REAL_TAG_PREFIX + "no_such_tag", "trail_dist": 5.0}
    assert main._fo_option_desired_trigger(r, 110.0, 0.0) == 105.0


def test_atr_stop_variant_holds_initial_stop_until_break_even():
    v = next((x for x in main.FNO_MOMO_VARIANTS if x.get("atr_stop_k")), None)
    if v is None:
        return
    fr = main._fno_momo_trail(v)
    r = _row(v, 100.0, 4.0)
    assert main._fo_option_desired_trigger(r, 101.0, 0.0) == 97.0  # trail below entry: initial stop
    hi = 100.0 / (1 - fr) + 1
    assert main._fo_option_desired_trigger(r, hi, 0.0) == round(hi * (1 - fr), 4)
