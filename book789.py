"""B-1886: strategy families from books 7, 8 and 9 (user 2026-12-07 "read each one and find strategies, even variants,
backtest them, and add the viable ones to View 4"). UNWIRED research ports: main.py re-exports these names
(main.book789_*), and scripts/book789_main_replay_job.py replays them through main on the full NSE universe.

Sources (docs/):
  7. Alpha Masters (Maneet Ahuja):
     am_capitulation  Tepper "fearless first mover": buy the first up bar after a panic flush (drop of m ATR from the
                      N-bar high, close under the 20-bar 2-sd Bollinger band). Short mirror = blow-off top.
     am_distressed    Lasry / Avenue distressed value: a stock that fell dd% under its 252-bar high in the last 60 bars
                      reclaims its 50-bar SMA. Short mirror = a stock that rose 1/(1-dd) over its 252-bar low loses it.
     am_tsmom         Lagrange (Man GLG / AHL) systematic trend following: the sign of the L-bar return flips.
  8. When Genius Failed (Lowenstein, LTCM):
     ltcm_relval      convergence trade: the log ratio stock / NIFTY 50 sits z standard deviations away from its 60-bar
                      mean; bet on convergence back to the mean, ALWAYS with a hard stop (LTCM's lesson).
  9. Advances in Financial Machine Learning (Lopez de Prado):
     afml_cusum       symmetric CUSUM filter events (ch. 2.5.2.1), h x EWM sigma; mom = trade the event side, rev = fade.
     afml_sadf        explosiveness (ch. 17): rolling ADF t-stat of log price crosses up through c; mom = with the
                      window's drift, rev = against it.
     afml_ffd         fixed-width-window fractional differentiation (ch. 5), d; z of the FFD series crosses +-2: revert.
     afml_entropy     Shannon entropy of 2-bar sign words over 30 bars (ch. 18) drops under thr: low-entropy regime;
                      mom = with the 30-bar drift, rev = against it.
     afml_bvc         bulk volume classification order-flow imbalance (ch. 19): sum V(2 Phi(dp/sigma) - 1) / sum V over
                      20 bars crosses thr; mom = with the flow, rev = against it.
Exits (triple-barrier style, ch. 3): stop k x ATR14 always set (no trade without SL), vertical barrier hold bars,
family state exit where the book defines one (revert families: z back through 0; tsmom: sign flips back), optional
profit barrier 2R (exit "tgt2r") or a chandelier trail k x ATR from the best close (exit "trail"). Intraday tfs (5m,
15m) are flat on each day's last bar. Not modelled from the books (need data the bot does not have): merger arbitrage,
activism (13D), distressed debt, short-selling fraud research, risk-parity sizing, meta-labeling ML, LTCM option-vol
selling. Those are parked rows in the backlog, never silently dropped.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

FAMILIES = {  # family -> (variants, param name, param values)
    "afml_cusum": (("mom", "rev"), "h", (2.0, 3.0)),
    "afml_sadf": (("mom", "rev"), "c", (1.0, 2.0)),
    "afml_ffd": (("revert",), "d", (0.3, 0.5)),
    "afml_entropy": (("mom", "rev"), "thr", (1.6, 1.8)),
    "afml_bvc": (("mom", "rev"), "thr", (0.3, 0.5)),
    "am_capitulation": (("fade",), "m", (4.0, 6.0)),
    "am_distressed": (("reclaim",), "dd", (0.4, 0.6)),
    "am_tsmom": (("trend",), "lb", (60, 120)),
    "ltcm_relval": (("converge",), "z", (2.0, 2.5)),
}
ATR_KS = (1.5, 2.5, 4.0)
EXITS = ("fixed", "tgt2r", "trail")
HOLD = {"1d": 20, "4h": 30, "1h": 40, "15m": 40, "5m": 40, "1m": 60}
INTRADAY = ("1m", "5m", "15m")
# B-1905 (user 2026-12-08 "trailing SL or multiple SL points like 0.5R, 1R and more"): extended stop / exit set.
# name -> (target R multiple or None, breakeven-arm R or None, trails?, trail-arm R). Tags spell 1.5 as 1d5.
EXIT_SPEC = {"fixed": (None, None, False, 0.0), "tgt2r": (2.0, None, False, 0.0), "trail": (None, None, True, 0.0),
             "tgt1r": (1.0, None, False, 0.0), "tgt1d5r": (1.5, None, False, 0.0), "tgt3r": (3.0, None, False, 0.0),
             "be05r": (None, 0.5, False, 0.0), "be1r": (None, 1.0, False, 0.0), "trail1r": (None, None, True, 1.0),
             # B-1908 (user 2026-12-08 "Trailing SL like 2% and 5% must be backtested"): a float trails = % of the best close.
             "trail2pct": (None, None, 0.02, 0.0), "trail5pct": (None, None, 0.05, 0.0)}
EXITS_EXT = tuple(EXIT_SPEC)
ATR_KS_EXT = (0.5, 1.0) + ATR_KS
_ERF = np.vectorize(math.erf, otypes=[float])


def kf(x) -> str:
    return str(x).replace(".", "d")


def tag(family: str, variant: str, direction: str, tf: str, pname: str, pval, k: float, exit_mode: str) -> str:
    p = {"atr": kf(k), "exit": exit_mode, "hold": HOLD[tf], pname: kf(pval)}
    return f"{family}__{variant}__{direction}__{tf}__" + "_".join(f"{a}{p[a]}" for a in sorted(p)) + "__v1"


def _atr14(h, lo, c):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - lo, np.maximum(np.abs(h - pc), np.abs(lo - pc)))
    return pd.Series(tr).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().to_numpy()


def _cross_up(x, thr):
    p = np.r_[np.nan, x[:-1]]
    return (x > thr) & (p <= thr)


def _cross_dn(x, thr):
    p = np.r_[np.nan, x[:-1]]
    return (x < thr) & (p >= thr)


def _cusum_events(r, sig, h):
    ev = np.zeros(len(r), dtype=int)
    sp = sn = 0.0
    for i in range(1, len(r)):
        s = sig[i]
        if not np.isfinite(s) or s <= 0 or not np.isfinite(r[i]):
            continue
        sp, sn = max(0.0, sp + r[i]), min(0.0, sn + r[i])
        if sp > h * s:
            ev[i], sp = 1, 0.0
        elif sn < -h * s:
            ev[i], sn = -1, 0.0
    return ev


def _adf_t(y, w=50):
    """Rolling ADF (lag 0, constant) t-stat of b in dy_t = a + b y_{t-1} over w bars, vectorised with rolling sums."""
    s = pd.Series(y)
    x, dy = s.shift(1), s.diff()
    r = lambda v: v.rolling(w, min_periods=w).sum()  # noqa: E731
    sx, sy, sxx, sxy, syy = r(x), r(dy), r(x * x), r(x * dy), r(dy * dy)
    sxx_c = sxx - sx * sx / w
    b = (sxy - sx * sy / w) / sxx_c
    a = (sy - b * sx) / w
    sse = syy - 2 * a * sy - 2 * b * sxy + w * a * a + 2 * a * b * sx + b * b * sxx
    se = np.sqrt((sse / (w - 2)).clip(lower=1e-18) / sxx_c)
    return (b / se).replace([np.inf, -np.inf], np.nan).to_numpy()


def _ffd(y, d, width=50):
    w = [1.0]
    for k in range(1, width):
        w.append(-w[-1] * (d - k + 1) / k)
    w = np.array(w)
    out = np.full(len(y), np.nan)
    if len(y) >= width:
        out[width - 1:] = np.convolve(y, w, mode="valid")
    return out


def _entropy2(c, win=30):
    s = (np.diff(c, prepend=c[0]) > 0).astype(int)
    word = s * 2 + np.r_[0, s[:-1]]  # 2-bar sign word in 0..3
    oh = np.eye(4)[word]
    cnt = pd.DataFrame(oh).rolling(win, min_periods=win).sum().to_numpy()
    p = cnt / win
    with np.errstate(divide="ignore", invalid="ignore"):
        ent = -np.nansum(np.where(p > 0, p * np.log2(p), 0.0), axis=1)
    ent[np.isnan(cnt).any(axis=1)] = np.nan
    return ent


def day_last(index):
    d = pd.Series(pd.DatetimeIndex(index).date, index=range(len(index)))
    return (d != d.shift(-1)).to_numpy()


def precompute(df, interval: str, family: str, variant: str, pval, bench=None):
    """{'sig': +1/-1/0 at the close of bar i, 'atr', 'xl'/'xs' state-exit flags, 'eod'} using only bars <= i."""
    o, h, lo = (df[k].to_numpy(float) for k in ("Open", "High", "Low"))
    c, v = df["Close"].to_numpy(float), df["Volume"].to_numpy(float)
    n = len(c)
    atr = _atr14(h, lo, c)
    sig = np.zeros(n, dtype=int)
    xl = np.zeros(n, dtype=bool)
    xs = np.zeros(n, dtype=bool)
    lc = np.log(c)
    r = np.r_[np.nan, np.diff(lc)]
    flip = -1 if variant == "rev" else 1
    if family == "afml_cusum":
        sd = pd.Series(r).ewm(span=50, min_periods=50).std().shift(1).to_numpy()
        sig = flip * _cusum_events(r, sd, float(pval))
    elif family == "afml_sadf":
        t = _adf_t(lc, 50)
        drift = np.sign(lc - pd.Series(lc).shift(50).to_numpy())
        ev = _cross_up(t, float(pval))
        sig = np.where(ev, flip * drift, 0).astype(int)
    elif family == "afml_ffd":
        x = pd.Series(_ffd(lc, float(pval)))
        z = ((x - x.rolling(100, min_periods=100).mean()) / x.rolling(100, min_periods=100).std()).to_numpy()
        sig = np.where(_cross_dn(z, -2.0), 1, np.where(_cross_up(z, 2.0), -1, 0))
        xl, xs = np.nan_to_num(z, nan=0.0) >= 0, np.nan_to_num(z, nan=0.0) <= 0
    elif family == "afml_entropy":
        ent = _entropy2(c, 30)
        drift = np.sign(lc - pd.Series(lc).shift(30).to_numpy())
        sig = np.where(_cross_dn(ent, float(pval)), flip * drift, 0).astype(int)
    elif family == "afml_bvc":
        dp = pd.Series(c).diff()
        sd = dp.rolling(50, min_periods=50).std().to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            zz = np.nan_to_num(dp.to_numpy() / sd, nan=0.0, posinf=0.0, neginf=0.0)
        signed = v * _ERF(zz / math.sqrt(2.0))  # V * (2 Phi - 1)
        vs = pd.Series(v).rolling(20, min_periods=20).sum().to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            imb = pd.Series(signed).rolling(20, min_periods=20).sum().to_numpy() / vs
        th = float(pval)
        sig = flip * np.where(_cross_up(imb, th), 1, np.where(_cross_dn(imb, -th), -1, 0))
    elif family == "am_capitulation":
        m = float(pval)
        cs = pd.Series(c)
        mid, sd = cs.rolling(20, min_periods=20).mean(), cs.rolling(20, min_periods=20).std()
        hi10, lo10 = cs.rolling(10, min_periods=10).max().shift(1), cs.rolling(10, min_periods=10).min().shift(1)
        pc = cs.shift(1)
        flush = ((hi10 - pc) / pd.Series(atr).shift(1) >= m) & (pc < (mid - 2 * sd).shift(1))
        pop = ((pc - lo10) / pd.Series(atr).shift(1) >= m) & (pc > (mid + 2 * sd).shift(1))
        up, dn = (c > o) & (c > pc.to_numpy()), (c < o) & (c < pc.to_numpy())
        sig = np.where(flush.to_numpy() & up, 1, np.where(pop.to_numpy() & dn, -1, 0))
    elif family == "am_distressed":
        dd = float(pval)
        cs = pd.Series(c)
        hi, low = cs.rolling(252, min_periods=120).max(), cs.rolling(252, min_periods=120).min()
        deep = (cs <= (1 - dd) * hi).astype(float).rolling(60, min_periods=1).max().fillna(0).to_numpy() > 0
        high = (cs >= low / (1 - dd)).astype(float).rolling(60, min_periods=1).max().fillna(0).to_numpy() > 0
        sma = cs.rolling(50, min_periods=50).mean().to_numpy()
        rel = c - sma
        sig = np.where(deep & _cross_up(rel, 0.0), 1, np.where(high & _cross_dn(rel, 0.0), -1, 0))
    elif family == "am_tsmom":
        lb = int(pval)
        mom = np.sign(lc - pd.Series(lc).shift(lb).to_numpy())
        pm = np.r_[np.nan, mom[:-1]]
        sig = np.where((mom == 1) & (pm == -1), 1, np.where((mom == -1) & (pm == 1), -1, 0))
        xl, xs = mom == -1, mom == 1
    elif family == "ltcm_relval":
        if bench is not None:
            b = pd.Series(bench).reindex(df.index).ffill().to_numpy(float)
            with np.errstate(divide="ignore", invalid="ignore"):
                rr = pd.Series(lc - np.log(b))
            z = ((rr - rr.rolling(60, min_periods=60).mean()) / rr.rolling(60, min_periods=60).std()).to_numpy()
            z0 = float(pval)
            sig = np.where(_cross_dn(z, -z0), 1, np.where(_cross_up(z, z0), -1, 0))
            xl, xs = np.nan_to_num(z, nan=0.0) >= 0, np.nan_to_num(z, nan=0.0) <= 0
    else:
        raise ValueError(f"unknown family {family!r}")
    sig = np.nan_to_num(np.asarray(sig, dtype=float), nan=0.0).astype(int)
    sig[~np.isfinite(atr) | (atr <= 0)] = 0
    eod = day_last(df.index) if interval in INTRADAY else np.zeros(n, dtype=bool)
    return {"sig": sig, "atr": atr, "xl": xl, "xs": xs, "eod": eod}


def stop_price(entry: float, atr: float, k: float, direction: str):
    """Initial stop, always set (no trade without SL). None when the inputs cannot give a valid stop."""
    if not (entry > 0 and atr > 0 and k > 0):
        return None
    s = entry - k * atr if direction == "long" else entry + k * atr
    return s if s > 0 else None


def exit_reason(bars, direction: str, entry_i: int, entry_price: float, state: dict, hold: int, pos: int, pre: dict,
                exit_mode: str):
    """Checked on bar pos >= entry_i. state = {'stop', 'risk', 'best', 'k_atr'} (mutated by the trail).
    Order: gap-aware stop -> profit barrier (tgt2r) -> state exit / eod flat -> max hold. Returns (reason, px) or None.
    The trail ratchets only after the bar closes (no look-ahead): it is used from the NEXT bar on."""
    o, h, lo, c = bars["Open"][pos], bars["High"][pos], bars["Low"][pos], bars["Close"][pos]
    stop, lng = state["stop"], direction == "long"
    tm, be, trails, arm = EXIT_SPEC[exit_mode]
    if lng and lo <= stop:
        return ("stop", min(o, stop))
    if not lng and h >= stop:
        return ("stop", max(o, stop))
    if tm is not None:
        tgt = entry_price + tm * state["risk"] if lng else entry_price - tm * state["risk"]
        if lng and h >= tgt:
            return ("target", max(o, tgt))
        if not lng and lo <= tgt:
            return ("target", min(o, tgt))
    if (pre["xl"][pos] if lng else pre["xs"][pos]):
        return ("state", c)
    if pre["eod"][pos]:
        return ("eod", c)
    if pos - entry_i + 1 >= hold:
        return ("time", c)
    if be is not None and ((h - entry_price) if lng else (entry_price - lo)) >= be * state["risk"]:
        state["stop"] = stop = max(stop, entry_price) if lng else min(stop, entry_price)  # from the NEXT bar
    if trails:
        state["best"] = max(state["best"], c) if lng else min(state["best"], c)
        if arm <= 0 or ((state["best"] - entry_price) if lng else (entry_price - state["best"])) >= arm * state["risk"]:
            dist = state["best"] * trails if isinstance(trails, float) else state["k_atr"]
            ns = state["best"] - dist if lng else state["best"] + dist
            state["stop"] = max(stop, ns) if lng else min(stop, ns)
    return None
