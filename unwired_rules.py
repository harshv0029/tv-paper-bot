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
  flag / flag_ema breakout   B-617 (Elder): a pole of 4 ATR in 10 bars, then a drift against it for k bars, then a close beyond the
                           drift's highest high (scripts/elder_patterns_research.d_flag); short = the same on reciprocal prices.
                           flag_ema also closes when the close is under a falling 13-bar average
  ema_dip macd            B-740 (Elder): the 13-bar average rises, the bar dips under it, and the MACD histogram rises; closed as soon as
                           the histogram stops rising (the entry signal is gone). Short = reciprocal prices.
  brk20_plain breakout    B-740 control: close beyond the last 20 highs, no rule exit
  dow_swing fail / nonfail1 / nonfail2   B-2122 (Murphy, closes only, swing points = highest / lowest close of n bars each side,
                           known n bars later). Short: fail = a lower high, then a close under the low between the two highs;
                           nonfail1 = a higher high first, then that close; nonfail2 = after nonfail1, wait for a lower high and
                           a close under the new low. Long = the same on the mirrored closes.
  officer_exit short / long   B-2164: trade at the first open after a CEO / MD / CFO / auditor exit (events file of
                           scripts/officer_exits_collect.py); below50=1 only if the close is under its 50-bar mean; long = control
  baseline every_bar       CONTROL, not a strategy: enter whenever flat (vix=20: only while VIX is 20 or more). A long rule is only worth something above this.
  breadth_ma, murphy_brk, volcontrast, failreset   B-2133, B-2126, B-2141, B-2144: see book_ideas_rules.py
Shorts of the two O'Neil rules are the same rule on reciprocal prices, as in the research."""
import numpy as np
import pandas as pd

import book789 as _B
import book_ideas_rules as _I

HOLDS = {"chan_alexander": {"1d": (30,)}, "oneil_abnormal": {"1w": (12, 26), "1d": (20, 60)},
         "oneil_baseonbase": {"1w": (12, 26), "1d": (20, 60)},
         "consol": {"1d": (30,), "4h": (30,), "1h": (30,), "15m": (30,)},
         "dow_swing": {"1w": (12,), "1d": (30,), "4h": (30,), "1h": (40,), "15m": (40,), "5m": (40,), "1m": (60,)},
         "flag": {"1w": (12,), "1d": (30,), "4h": (30,), "1h": (40,), "15m": (40,), "5m": (40,)},
         "ema_dip": {"1d": (30,), "4h": (30,), "1h": (40,), "15m": (40,)}, "brk20_plain": {"1d": (30,), "4h": (30,), "1h": (40,)},
         "flag_ema": {"1w": (12,), "1d": (30,), "4h": (30,), "1h": (40,), "15m": (40,), "5m": (40,)},
         "officer_exit": {"1d": (1, 3, 5, 10, 20)},
         "baseline": {"1w": (12, 26), "1d": (30,)},
         "lunar": {"15m": (25,), "5m": (75,), "1h": (6, 30), "1d": (3, 5)}, **_I.HOLDS}
PARAMS = {"chan_alexander": ("zigzag", [{"x": 0.1}, {"x": 0.2}, {"x": 0.1, "vix": 20}, {"x": 0.2, "vix": 20}]),
          "oneil_abnormal": ("strength", [{"px": 2}, {"px": 3}, {"px": 5}]),
          "oneil_baseonbase": ("breakout", [{}]), "lunar": ("full_new", [{}]),
          "consol": ("tri_desc", [{"ema": 1}, {"ema": 0}]),
          "dow_swing": ("closes", [{"kind": k, "n": n} for k in ("fail", "nonfail1", "nonfail2") for n in (3, 5, 10)]),
          "flag": ("breakout", [{"k": 5}, {"k": 8}]), "flag_ema": ("breakout", [{"k": 5}, {"k": 8}]),
          "ema_dip": ("macd", [{}]), "brk20_plain": ("breakout", [{}]),
          "officer_exit": ("open_after", [{"role": r, "below50": b, "side": d} for r in ("ceo", "md", "cfo", "auditor")
                                          for b in (0, 1) for d in ("short", "long")]),
          "baseline": ("every_bar", [{"side": "long"}, {"side": "short"}, {"side": "long", "vix": 20}]), **_I.PARAMS}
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


def dow_tops(c, n, kind):
    """True at the close that completes a top (the short entry). A swing point at bar k is used from bar k + n on."""
    m = len(c)
    s = pd.Series(c)
    top = (s == s.rolling(2 * n + 1, center=True).max()).to_numpy()
    low = (s == s.rolling(2 * n + 1, center=True).min()).to_numpy()
    out = np.zeros(m, bool)
    highs, lows = [], []  # confirmed swing points: (bar, close)
    used, wait = -1, None  # used = the later high of the last pattern taken; wait = bar of a nonfail1 break
    for t in range(2 * n, m):
        k = t - n
        if top[k]:
            highs.append((k, c[k]))
        if low[k]:
            lows.append((k, c[k]))
        if len(highs) < 2:
            continue
        (k1, h1), (k2, h2) = highs[-2:]
        between = [x for x in lows[-6:] if k1 < x[0] < k2]
        if not between or k2 == used:
            continue
        level = min(x[1] for x in between)
        if c[t] >= level:
            continue
        if kind == "nonfail2":
            if wait is not None and k2 > wait and h2 < h1:  # lower high made after the first break, now a lower low
                out[t], used, wait = True, k2, None
            elif h2 > h1:
                used, wait = k2, t
        elif (h2 < h1) == (kind == "fail") and h2 != h1:
            out[t], used = True, k2
        else:
            used = k2
    return out


def flag(h, lo, c, k, pole_atr=4.0):
    """True where the bar closes out of a bull flag (short: pass 1/low, 1/high, 1/close). ATR = Wilder, as in the research."""
    H, L, C = pd.Series(h), pd.Series(lo), pd.Series(c)
    tr = pd.concat([H - L, (H - C.shift()).abs(), (L - C.shift()).abs()], axis=1).max(axis=1)
    pole = (C.shift(k) - C.shift(k + 10)) >= pole_atr * tr.ewm(alpha=1 / 14, adjust=False).mean()
    return np.asarray(pole & (C.shift(1) <= C.shift(k)) & (C > H.shift(1).rolling(k).max()), bool)


def ema_dip(h, lo, c, short=False):
    """(entry, MACD histogram no longer rising). short: h, lo, c are the real prices; the mirror runs on 1/price."""
    C = pd.Series(1 / c if short else c)
    H, L, R = pd.Series(h), pd.Series(lo), pd.Series(c)
    e = R.ewm(span=13, adjust=False).mean()
    if short:
        ent = (e < e.shift(1)) & (H >= e) & (R < e * 1.015)
    else:
        ent = (e > e.shift(1)) & (L <= e) & (R > e * 0.985)
    m = C.ewm(span=12, adjust=False).mean() - C.ewm(span=26, adjust=False).mean()
    hist = m - m.ewm(span=9, adjust=False).mean()
    up = hist > hist.shift(1)
    return np.asarray(ent & up, bool), np.asarray(~up, bool)


def precompute(df, tf, fam, p, bench=None, vix=None, tri_desc=None, events=None, breadth=None):
    """df: Open/High/Low/Close/Volume, bar times as index. bench / vix: closes aligned to df.index (None = no trades for a
    rule that needs them, never a guess)."""
    h, lo, c, v = (df[x].to_numpy(float) for x in ("High", "Low", "Close", "Volume"))
    n = len(c)
    sig, xl, xs = np.zeros(n, int), np.zeros(n, bool), np.zeros(n, bool)
    if fam == "chan_alexander":
        turn = zigzag(c, p["x"])
        xl, xs, sig = turn == -1, turn == 1, turn.copy()
    elif fam == "oneil_abnormal" and bench is not None:
        b, x = np.asarray(bench, float), p["px"] / 100.0
        pc, pb = np.r_[np.nan, c[:-1]], np.r_[np.nan, b[:-1]]
        with np.errstate(invalid="ignore", divide="ignore"):
            sig = ((c / pc - 1 >= x) & (b / pb - 1 <= -IDX_DOWN)).astype(int) - ((pc / c - 1 >= x) & (pb / b - 1 <= -IDX_DOWN)).astype(int)
    elif fam == "oneil_baseonbase":
        up, dn = base_on_base(h, lo, c, v, CFG[tf]), base_on_base(1 / lo, 1 / h, 1 / c, v, CFG[tf])
        sig = up.astype(int) - dn.astype(int)
    elif fam == "dow_swing":
        sig = dow_tops(1 / c, p["n"], p["kind"]).astype(int) - dow_tops(c, p["n"], p["kind"]).astype(int)
    elif fam == "ema_dip":
        (up, xl), (dn, xs) = ema_dip(h, lo, c), ema_dip(h, lo, c, short=True)
        sig = up.astype(int) - dn.astype(int)
    elif fam == "brk20_plain":
        sig = (c > pd.Series(h).rolling(20).max().shift(1).to_numpy()).astype(int) - (c < pd.Series(lo).rolling(20).min().shift(1).to_numpy())
    elif fam in ("flag", "flag_ema"):
        sig = flag(h, lo, c, p["k"]).astype(int) - flag(1 / lo, 1 / h, 1 / c, p["k"]).astype(int)
        if fam == "flag_ema":
            e, i_e = (pd.Series(x).ewm(span=13, adjust=False).mean().to_numpy() for x in (c, 1 / c))
            xl, xs = (c < e) & (e < np.r_[np.nan, e[:-1]]), (1 / c < i_e) & (i_e < np.r_[np.nan, i_e[:-1]])
    elif fam == "officer_exit":
        opens = pd.DatetimeIndex(df.index) + pd.Timedelta(hours=9, minutes=15)
        for ist, role in events or ():
            i = int(opens.searchsorted(pd.Timestamp(ist), side="right")) - 1  # last bar already open when the news came
            if role == p["role"] and 0 <= i < n and (not p["below50"] or c[i] < pd.Series(c).rolling(50).mean().iloc[i]):
                sig[i] = 1 if p["side"] == "long" else -1
    elif fam == "baseline":
        sig[:] = 1 if p["side"] == "long" else -1
    elif fam == "lunar":
        sig = lunar(df.index)
    elif fam in _I.PARAMS:
        sig = _I.signal(df, tf, fam, p, atr14(h, lo, c), breadth)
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
    if "vix" in p:  # entries only; no VIX value = no entry
        sig[~(np.asarray(np.nan if vix is None else vix, float) >= p["vix"]) | np.zeros(n, bool)] = 0
    eod = np.zeros(n, bool)
    if tf in _B.INTRADAY:
        day = pd.DatetimeIndex(df.index).tz_convert("Asia/Kolkata")
        mins = day.hour * 60 + day.minute
        last = np.r_[day.normalize()[1:] != day.normalize()[:-1], True]
        eod = np.asarray(last | (mins + {"1m": 1, "5m": 5, "15m": 15}[tf] >= 15 * 60 + 15))  # flat by 15:15 IST
    return {"sig": sig, "xl": xl, "xs": xs, "eod": eod, "atr": atr14(h, lo, c)}
