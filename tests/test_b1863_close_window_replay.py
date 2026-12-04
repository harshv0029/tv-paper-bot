"""B-1863: close-window replay helpers (synthetic bars; the real run is in Actions)."""
import importlib.util
import pathlib

import pandas as pd

spec = importlib.util.spec_from_file_location(
    "b1863", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "b1863_close_window_replay.py")
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


def _day(date, open_, p1510, p1520, p1525):
    ts = pd.date_range(f"{date} 09:15", f"{date} 15:25", freq="5min", tz="Asia/Kolkata")
    px = {t.strftime("%H:%M"): open_ for t in ts}
    px.update({"15:10": p1510, "15:20": p1520, "15:25": p1525})
    return pd.DataFrame({"Date": ts, "Open": [px[t.strftime("%H:%M")] for t in ts]})


def test_direction_and_legs():
    df = pd.concat([_day("2026-11-02", 100, 102, 103, 104), _day("2026-11-03", 100, 98, 97, 99)])
    rows = b.day_moves(df, b.STOCK_LEGS)
    got = {(d, c, l): round(r, 3) for d, c, l, r in rows}
    assert got[("2026-11-02", "long_held", "ext_1510_1525")] == round((104 / 102 - 1) * 100, 3)
    assert got[("2026-11-03", "short_held", "ext_1510_1520")] == round(-(97 / 98 - 1) * 100, 3)  # short gains
    s = b.summarise(rows)
    assert s["ext_1510_1520"]["long_held"]["verdict"] == "move_later"
    assert s["ext_1510_1525"]["short_held"]["verdict"] == "keep"  # 98 -> 99 hurts a short


def test_utc_naive_bars_convert_to_ist():
    df = _day("2026-11-02", 100, 102, 103, 104)
    df["Date"] = df["Date"].dt.tz_convert("UTC").dt.tz_localize(None)
    assert {l for _, _, l, _ in b.day_moves(df, b.STOCK_LEGS)} == {"ext_1510_1520", "ext_1510_1525"}
