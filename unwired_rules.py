"""B-2168: entry rules of researched families that had PFnet > 1 but no main.py-calling replay. RESEARCH ONLY: nothing
imports this into the live bot, no scan, no order path. Same interface as book789.precompute (sig / xl / xs / eod / atr per
bar, values at bar t use bars <= t only), so stops and exits are the bot's own main.book789_stop / main.book789_exit_reason.
  chan_alexander zigzag    long when the close is x above its run low, short when x below its run high; the opposite turn
                           closes the trade. vix=20: entries only while India VIX is 20 or more (scripts/chan_research.sig_alexander)
  oneil_abnormal strength  stock up x% or more on a bar where the index is down 0.3% or more (scripts/oneil_ext_research, B-479)
  oneil_baseonbase breakout  second volume breakout 4-16 weeks (20-80 days) after a first one that gained under 25% (B-469)
  lunar full_new           long at the first bar of the full-moon day, short at the new-moon day (scripts/pattern_lab.r_lunar)
  consol tri_desc          flat bottom, falling top, close above the last 20 highs: the bot's own main.tri_desc_signal_on_last_bar
                           decides; ema=1 also closes on a close beyond the 13-bar average. Replayed before on 730 days only
                           (42 to 162 trades at 4h); the store gives more years.
  baseline every_bar       CONTROL, not a strategy: enter whenever flat. A long rule is only worth something above this.
Shorts of the two O'Neil rules are the same rule on reciprocal prices, as in the research."""
import numpy as np
import pandas as pd

import book789 as _B

HOLDS = {"chan_alexander": {"1d": (30,)}, "oneil_abnormal": {"1w": (12, 26), "1d": (20, 60)},
         "oneil_baseonbase": {"1w": (12, 26), "1d": (20, 60)},
         "consol": {"1d": (30,), "4h": (30,), "1h": (30,), "15m": (30,)},
         "baseline": {"1w": (12, 26), "1d": (30,)},
         "lunar": {"15m": (25,), "5m": (75,), "1h": (6, 30), "1d": (3, 5)}}
PARAMS = {"chan_alexander": ("zigzag", [{"x": 0.1}, {"x": 0.2}, {"x": 0.1, "vix": 20}, {"x": 0.2, "vix": 20}]),
          "oneil_abnormal": ("strength", [{"px": 2}, {"px": 3}, {"px": 5}]),
          "oneil_baseonbase": ("breakout", [{}]), "lunar": ("full_new", [{}]),
          "consol": ("tri_desc", [{"ema": 1}, {"ema": 0}]),
          "baseline": ("every_bar", [{"side": "long"}, {"side": "short"}])}
NEEDS_INDEX = ("oneil_abnormal",)
NEEDS_VIX = ("chan_alexander",)
CFG = {"1d": dict(base=40, vol=50, ma=200, bob=(20, 80)), "1w": dict(base=8, vol=10, ma=40, bob=(4, 16))}
VOL_MULT, DEPTH_MAX, BOB_MAX_GAIN, IDX_DOWN = 1.5, 0.35, 0.25, 0.003
SYNODIC, NEW_MOON = 29.530588, pd.Timestamp("2000-01-06")


def cells(tf, families=None):
    for fam, (var, plist) in PARAMS.items():
        if families and fam not in families:
            continue
        for hold in HOLDS[fam].get(tf, ()):
            for p in plist:
                yield fam, var, p, hold


def tag(fam, var, direction, tf, p, hold, k, exit_mode):
    q = {"atr": _B.kf(float(k)), "exit": exit_mode, "hold": hold, **{a: _B.kf(b) for a, b in p.items()}}
    return f"{fam}__{var}_mr__{direction}__{tf}__" + "_".join(f"{a}{q[a]}" for a in sorted(q)) + "__v1"


def atr14(h, lo, c):
    """Simple mean of the true range over 14 bars (= main.oneil_atr14 from bar 14 on)."""
    pc = np.r_[np.nan, c[:-1]]
    tr = np.maximum(h - lo, np.maximum(np.abs(h - pc), np.abs(lo - pc)))
    return pd.Series(tr).rolling(14).mean().to_numpy()


def zigzag(c, x):
    s, state, lo, hi = np.zeros(len(c), int), 0, c[0], c[0]
    for i in range(1, len(c)):
        lo, hi = min(lo, c[i]), max(hi, c[i])
        if state <= 0 and c[i] >= lo * (1 + x):
            state, s[i], hi = 1, 1, c[i]
        elif state >= 0 and c[i] <= hi * (1 - x):
            state, s[i], lo = -1, -1, c[i]
    return s


def base_on_base(h, lo, c, v, cfg):
    r = lambda a, n: pd.Series(a).rolling(n)  # noqa: E731
    top, low = r(h, cfg["base"]).max().shift(1).to_numpy(), r(lo, cfg["base"]).min().shift(1).to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        brk = ((c > top) & (v >= VOL_MULT * r(v, cfg["vol"]).mean().shift(1).to_numpy()) & (c > r(c, cfg["ma"]).mean().to_numpy())
               & ((top - low) / top <= DEPTH_MAX))
    out, where = np.zeros(len(c), bool), np.flatnonzero(brk)
    for t in where:
        prev = where[(where >= t - cfg["bob"][1]) & (where <= t - cfg["bob"][0])]
        if len(prev):
            first = prev[-1]
            out[t] = np.max(c[first:t]) / top[first] - 1 < BOB_MAX_GAIN and c[t] > top[first]
    return out


def lunar(index):
    d = pd.DatetimeIndex(index)
    day = (d.tz_localize(None) if d.tz is not None else d).normalize()
    phase = ((day - NEW_MOON).days.to_numpy() % SYNODIC) / SYNODIC
    prev = np.r_[phase[0], phase[:-1]]
    return ((phase >= 0.5) & (prev < 0.5)).astype(int) - (phase < prev).astype(int)


def precompute(df, tf, fam, p, bench=None, vix=None, tri_desc=None):
    """df: Open/High/Low/Close/Volume, bar times as index. bench / vix: closes aligned to df.index (None = no trades for a
    rule that needs them, never a guess)."""
    h, lo, c, v = (df[x].to_numpy(float) for x in ("High", "Low", "Close", "Volume"))
    n = len(c)
    sig, xl, xs = np.zeros(n, int), np.zeros(n, bool), np.zeros(n, bool)
    if fam == "chan_alexander":
        turn = zigzag(c, p["x"])
        xl, xs, sig = turn == -1, turn == 1, turn.copy()
        if "vix" in p:
            sig[~(np.asarray(np.nan if vix is None else vix, float) >= p["vix"]) | np.zeros(n, bool)] = 0
    elif fam == "oneil_abnormal" and bench is not None:
        b, x = np.asarray(bench, float), p["px"] / 100.0
        pc, pb = np.r_[np.nan, c[:-1]], np.r_[np.nan, b[:-1]]
        with np.errstate(invalid="ignore", divide="ignore"):
            sig = ((c / pc - 1 >= x) & (b / pb - 1 <= -IDX_DOWN)).astype(int) - ((pc / c - 1 >= x) & (pb / b - 1 <= -IDX_DOWN)).astype(int)
    elif fam == "oneil_baseonbase":
        up, dn = base_on_base(h, lo, c, v, CFG[tf]), base_on_base(1 / lo, 1 / h, 1 / c, v, CFG[tf])
        sig = up.astype(int) - dn.astype(int)
    elif fam == "baseline":
        sig[:] = 1 if p["side"] == "long" else -1
    elif fam == "lunar":
        sig = lunar(df.index)
    elif fam == "consol":
        if tri_desc is None:
            raise ValueError("consol tri_desc needs the bot's own detector")
        top, low = pd.Series(h).rolling(20).max().shift(1).to_numpy(), pd.Series(lo).rolling(20).min().shift(1).to_numpy()
        for side, name, cand in ((1, "long", c > top), (-1, "short", c < low)):  # the detector needs this break: only a speed-up
            for i in np.flatnonzero(cand):
                if tri_desc(df.iloc[max(0, i - 399):i + 1], name):
                    sig[i] = side
        if p["ema"]:
            ema, iema = (pd.Series(x).ewm(span=13, adjust=False).mean().to_numpy() for x in (c, 1 / c))
            xl, xs = c < ema, 1 / c < iema
    eod = np.zeros(n, bool)
    if tf in _B.INTRADAY:
        day = pd.DatetimeIndex(df.index).tz_convert("Asia/Kolkata")
        mins = day.hour * 60 + day.minute
        last = np.r_[day.normalize()[1:] != day.normalize()[:-1], True]
        eod = np.asarray(last | (mins + {"1m": 1, "5m": 5, "15m": 15}[tf] >= 15 * 60 + 15))  # flat by 15:15 IST
    return {"sig": sig, "xl": xl, "xs": xs, "eod": eod, "atr": atr14(h, lo, c)}
