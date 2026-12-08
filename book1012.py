"""B-1893: strategy families from books 10, 11 and 12 (user 2026-12-07 "Read book 10,11,12 too": same brief as B-1886,
find strategies incl. variants, backtest, add the viable ones to View 4). UNWIRED research ports: main.py re-exports
book1012_precompute, and scripts/book1012_main_replay_job.py replays them through main on the full NSE universe with
the SAME grid, stop, exits and tag grammar as book789 (ATR k 1.5/2.5/4.0 x fixed/tgt2r/trail, both directions).

Sources (docs/). None of these books gives a numeric bar rule: every family is our OHLCV stand-in for a behaviour the
book describes, and is registered pass or fail.
  10. Dark Pools (Scott Patterson):
     dp_flash_fade     flash-crash / spike bar: range reaches k x ATR beyond the prior close on >= 3x volume (ch 20-21).
                       rev = fade the spike when the bar already recovered half; mom = follow when it closed at the
                       extreme.
     dp_absorb         hidden-liquidity absorption: volume >= m x 20-bar mean on a range <= 0.5 ATR (iceberg / dark
                       print stand-in). brk = trade a close beyond that bar within 5 bars; rev = fade the move into it.
     dp_sweep_reclaim  stop-run / layering (ch 15, 22): swp = the n-bar low (high) is swept and the bar closes back
                       inside: trade back into the range; ign = a momentum-ignition bar (>= 2.5 ATR, >= 3x vol) that broke
                       the n-bar range is followed by a close back inside: fade it.
     dp_session_shift  "morning momentum, afternoon cashing in gains" (ch 3): day move from the open >= x% at 11:15 IST;
                       mom = follow at 11:15, rev = fade at 13:30 if price is still beyond the session VWAP. Intraday
                       only (1d/4h produce no signals).
     dp_index_lead     Tradebot watching S&P futures (ch 15): NIFTY moves >= z x its 20-bar sigma while a correlated
                       stock (60-bar corr >= 0.5) moved <= 0.25 x beta of it: trade the catch-up.
  11. Fooling Some of the People All of the Time (David Einhorn, Bookey summary):
     ein_hype_break    shorting hype that does not fall at once (ch 1, 4): within the last 60 bars the close was >= e
                       above its 200-bar SMA (abs) or the stock/NIFTY ratio was >= e above its own 200-bar SMA (rs);
                       short the first 20-bar breakdown, cover on a close above the 50-bar SMA. Long mirror = a stock
                       that sat e/(1+e) under it breaks its 20-bar high (weak support in the book, tested anyway).
  12. Algorithmic Trading (Ernest Chan). Byte-identical to the Chan book researched in Oct 2026 (37 chan_* families
      registered); only the gaps:
     chan2_vr_regime   variance ratio VR(10) over 250 bars picks the model (ch 2, 6): VR < thr -> z20 mean reversion
                       (entry |z| > 1.5, exit z through 0); VR > 1/thr -> follow a flip of the 20-bar return sign.
     chan2_hedge_spread_bb  rolling OLS hedge ratio of log stock on log NIFTY over L (Ex 3.1/3.2); Bollinger on the
                       residual spread, entry |z| > 1, exit z through 0 (stock leg only).
     chan2_roundlevel_break a fresh close through a round-number level (step = m x 5% of the price's power of ten,
                       ch 7 stop-hunt breakout); exit on a close back across a level.
     chan2_signed_volume_flow order-flow proxy (ch 7): signed volume over n bars / volume over n bars crosses +-0.3;
                       tick = sign of the close change, clv = close location in the bar range; exit when it crosses 0.
     chan2_event_gap_drift  earnings-drift proxy (ch 7): the day's first bar gaps > 1 sigma of the last 60 gaps on
                       >= k x the median of the last 20 first-bar volumes: go with the gap (intraday flat at day end).
Parked (need data the bot does not have; backlog rows): dark-pool prints, L2 / queue / order types, spoofing
detection, maker-taker, short-report catalysts, forensic accounting, earnings dates, index reconstitution, news
sentiment, India VIX, futures term structure, the NIFTY realised-vol gate on existing tags (a gate, not a family).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from book789 import ATR_KS, ATR_KS_EXT, EXIT_SPEC, EXITS, EXITS_EXT, HOLD, INTRADAY, _atr14, _cross_dn, _cross_up, day_last, exit_reason, stop_price, tag

FAMILIES = {  # family -> (variants, param name, param values)
    "dp_flash_fade": (("rev", "mom"), "k", (2.0, 3.0)),
    "dp_absorb": (("brk", "rev"), "m", (2.5, 4.0)),
    "dp_sweep_reclaim": (("swp", "ign"), "n", (10, 20)),
    "dp_session_shift": (("mom", "rev"), "x", (0.75, 1.25)),
    "dp_index_lead": (("lag",), "z", (1.0, 1.5)),
    "ein_hype_break": (("abs", "rs"), "e", (0.4, 0.6)),
    "chan2_vr_regime": (("vr",), "thr", (0.8, 0.9)),
    "chan2_hedge_spread_bb": (("ols",), "L", (20, 60)),
    "chan2_roundlevel_break": (("brk",), "m", (1, 2)),
    "chan2_signed_volume_flow": (("tick", "clv"), "n", (6, 12)),
    "chan2_event_gap_drift": (("gap",), "k", (3, 5)),
}
BENCH_FAMILIES = ("dp_index_lead", "ein_hype_break", "chan2_hedge_spread_bb")
__all__ = ["FAMILIES", "BENCH_FAMILIES", "ATR_KS", "EXITS", "HOLD", "INTRADAY", "tag", "precompute", "stop_price",
           "exit_reason"]


def _ist_minutes(index):
    idx = pd.DatetimeIndex(index)
    if idx.tz is not None:
        idx = idx.tz_convert("Asia/Kolkata")
    return np.asarray(idx.hour * 60 + idx.minute)


def _first_bar(index, interval):
    if interval not in INTRADAY and interval not in ("1h", "4h"):
        return np.ones(len(index), dtype=bool)
    d = pd.Series(pd.DatetimeIndex(index).date)
    return (d != d.shift(1)).to_numpy()


def _bench(bench, index):
    return pd.Series(bench).reindex(index).ffill().to_numpy(float)


def precompute(df, interval: str, family: str, variant: str, pval, bench=None):
    """{'sig': +1/-1/0 at the close of bar i, 'atr', 'xl'/'xs' state-exit flags, 'eod'} using only bars <= i."""
    o, h, lo = (df[k].to_numpy(float) for k in ("Open", "High", "Low"))
    c, v = df["Close"].to_numpy(float), df["Volume"].to_numpy(float)
    n = len(c)
    atr = _atr14(h, lo, c)
    patr = np.r_[np.nan, atr[:-1]]
    pc = np.r_[np.nan, c[:-1]]
    cs, vs = pd.Series(c), pd.Series(v)
    vavg = vs.rolling(20, min_periods=20).mean().shift(1).to_numpy()
    rng = h - lo
    with np.errstate(divide="ignore", invalid="ignore"):
        loc = np.where(rng > 0, (c - lo) / rng, 0.5)  # close location 0 = low, 1 = high
    sig = np.zeros(n, dtype=int)
    xl = np.zeros(n, dtype=bool)
    xs = np.zeros(n, dtype=bool)
    p = float(pval)
    with np.errstate(divide="ignore", invalid="ignore"):
        if family == "dp_flash_fade":
            vol_ok = v >= 3 * vavg
            dn = vol_ok & (lo <= pc - p * patr)
            up = vol_ok & (h >= pc + p * patr)
            if variant == "rev":
                sig = np.where(dn & (loc >= 0.5), 1, np.where(up & (loc <= 0.5), -1, 0))
            else:
                sig = np.where(up & (loc >= 0.75), 1, np.where(dn & (loc <= 0.25), -1, 0))
        elif family == "dp_absorb":
            ab = (v >= p * vavg) & (rng <= 0.5 * atr)
            if variant == "brk":
                ahi = pd.Series(np.where(ab, h, np.nan)).ffill(limit=5).shift(1).to_numpy()
                alo = pd.Series(np.where(ab, lo, np.nan)).ffill(limit=5).shift(1).to_numpy()
                sig = np.where(_cross_up(c - ahi, 0.0), 1, np.where(_cross_dn(c - alo, 0.0), -1, 0))
            else:
                into = np.sign(c - cs.shift(5).to_numpy())
                sig = np.where(ab, -into, 0)
        elif family == "dp_sweep_reclaim":
            k = int(p)
            plo = pd.Series(lo).rolling(k, min_periods=k).min().shift(1).to_numpy()
            phi = pd.Series(h).rolling(k, min_periods=k).max().shift(1).to_numpy()
            if variant == "swp":
                sig = np.where((lo < plo) & (c > plo), 1, np.where((h > phi) & (c < phi), -1, 0))
            else:
                big = (rng >= 2.5 * atr) & (v >= 3 * vavg)
                bup = np.r_[False, (big & (c > phi))[:-1]]
                bdn = np.r_[False, (big & (c < plo))[:-1]]
                pphi, pplo = np.r_[np.nan, phi[:-1]], np.r_[np.nan, plo[:-1]]
                sig = np.where(bup & (c < pphi), -1, np.where(bdn & (c > pplo), 1, 0))
        elif family == "dp_session_shift":
            if interval in INTRADAY or interval == "1h":
                mins = _ist_minutes(df.index)
                day = pd.Series(pd.DatetimeIndex(df.index).date)
                dopen = pd.Series(o).groupby(day.values).transform("first").to_numpy()
                tp = (h + lo + c) / 3
                vwap = (pd.Series(tp * v).groupby(day.values).cumsum() / vs.groupby(day.values).cumsum()).to_numpy()
                mv = c / dopen - 1
                at = mins >= (11 * 60 + 15) if variant == "mom" else mins >= (13 * 60 + 30)
                first_at = at & ~np.r_[False, at[:-1]] | (at & _first_bar(df.index, interval))
                big = np.abs(mv) >= p / 100
                if variant == "mom":
                    sig = np.where(first_at & big, np.sign(mv), 0)
                else:
                    beyond = np.sign(c - vwap) == np.sign(mv)
                    sig = np.where(first_at & big & beyond, -np.sign(mv), 0)
        elif family == "dp_index_lead":
            if bench is not None:
                b = _bench(bench, df.index)
                rb = pd.Series(np.log(b)).diff()
                rs = pd.Series(np.log(c)).diff()
                sdb = rb.rolling(20, min_periods=20).std().shift(1)
                corr = rs.rolling(60, min_periods=60).corr(rb).shift(1)
                beta = (rs.rolling(60, min_periods=60).cov(rb) / rb.rolling(60, min_periods=60).var()).shift(1)
                lag = (rs * np.sign(rb)) <= 0.25 * beta * rb.abs()
                ev = (rb.abs() >= p * sdb) & (corr >= 0.5) & (beta > 0) & lag
                sig = np.where(ev.to_numpy(), np.sign(rb.to_numpy()), 0)
        elif family == "ein_hype_break":
            if variant == "abs" or bench is not None:
                x = cs if variant == "abs" else pd.Series(c / _bench(bench, df.index))
                sma200 = x.rolling(200, min_periods=200).mean()
                ext = x / sma200 - 1
                hot = (ext >= p).astype(float).rolling(60, min_periods=1).max().fillna(0).to_numpy() > 0
                cold = (ext <= -p / (1 + p)).astype(float).rolling(60, min_periods=1).max().fillna(0).to_numpy() > 0
                lo20 = cs.rolling(20, min_periods=20).min().shift(1).to_numpy()
                hi20 = cs.rolling(20, min_periods=20).max().shift(1).to_numpy()
                sig = np.where(hot & _cross_dn(c - lo20, 0.0), -1, np.where(cold & _cross_up(c - hi20, 0.0), 1, 0))
                sma50 = cs.rolling(50, min_periods=50).mean().to_numpy()
                xs, xl = np.nan_to_num(c - sma50) > 0, np.nan_to_num(c - sma50) < 0
        elif family == "chan2_vr_regime":
            lc = pd.Series(np.log(c))
            r1, r10 = lc.diff(), lc.diff(10)
            vr = (r10.rolling(250, min_periods=250).var() / (10 * r1.rolling(250, min_periods=250).var())).to_numpy()
            z = ((cs - cs.rolling(20, min_periods=20).mean()) / cs.rolling(20, min_periods=20).std()).to_numpy()
            mom = np.sign(lc.diff(20).to_numpy())
            pm = np.r_[np.nan, mom[:-1]]
            mr, tr = vr < p, vr > 1 / p
            sig = np.where(mr & _cross_dn(z, -1.5), 1, np.where(mr & _cross_up(z, 1.5), -1, 0))
            sig = np.where(tr & (mom == 1) & (pm == -1), 1, np.where(tr & (mom == -1) & (pm == 1), -1, sig))
            zz = np.nan_to_num(z)
            xl = np.where(tr, mom == -1, zz >= 0)
            xs = np.where(tr, mom == 1, zz <= 0)
        elif family == "chan2_hedge_spread_bb":
            if bench is not None:
                L = int(p)
                ls, lb = pd.Series(np.log(c)), pd.Series(np.log(_bench(bench, df.index)))
                beta = ls.rolling(L, min_periods=L).cov(lb) / lb.rolling(L, min_periods=L).var()
                spr = ls - beta * lb
                z = ((spr - spr.rolling(L, min_periods=L).mean()) / spr.rolling(L, min_periods=L).std()).to_numpy()
                sig = np.where(_cross_dn(z, -1.0), 1, np.where(_cross_up(z, 1.0), -1, 0))
                xl, xs = np.nan_to_num(z) >= 0, np.nan_to_num(z) <= 0
        elif family == "chan2_roundlevel_break":
            step = p * 0.05 * np.power(10.0, np.floor(np.log10(np.where(pc > 0, pc, np.nan))))
            lv, plv = np.floor(c / step), np.floor(pc / step)
            sig = np.where(lv > plv, 1, np.where(lv < plv, -1, 0))
            xl, xs = lv < plv, lv > plv
        elif family == "chan2_signed_volume_flow":
            k = int(p)
            sv = np.sign(c - pc) * v if variant == "tick" else (2 * loc - 1) * v
            flow = (pd.Series(sv).rolling(k, min_periods=k).sum() / vs.rolling(k, min_periods=k).sum()).to_numpy()
            sig = np.where(_cross_up(flow, 0.3), 1, np.where(_cross_dn(flow, -0.3), -1, 0))
            xl, xs = np.nan_to_num(flow) < 0, np.nan_to_num(flow) > 0
        elif family == "chan2_event_gap_drift":
            fb = _first_bar(df.index, interval)
            dl = day_last(df.index) if interval in INTRADAY or interval in ("1h", "4h") else np.ones(n, dtype=bool)
            prev_close = pd.Series(np.where(dl, c, np.nan)).ffill().shift(1).to_numpy()
            gap = np.where(fb, o / prev_close - 1, np.nan)
            g = pd.Series(gap[fb])
            gsd = g.rolling(60, min_periods=30).std().shift(1).to_numpy()
            fv = pd.Series(v[fb]).rolling(20, min_periods=10).median().shift(1).to_numpy()
            ok = (np.abs(g.to_numpy()) > gsd) & (v[fb] >= p * fv)
            s = np.zeros(n)
            s[np.flatnonzero(fb)] = np.where(ok, np.sign(g.to_numpy()), 0)
            sig = s
        else:
            raise ValueError(f"unknown family {family!r}")
    sig = np.nan_to_num(np.asarray(sig, dtype=float), nan=0.0).astype(int)
    sig[~np.isfinite(atr) | (atr <= 0)] = 0
    eod = day_last(df.index) if interval in INTRADAY else np.zeros(n, dtype=bool)
    return {"sig": sig, "atr": atr, "xl": np.asarray(xl, bool), "xs": np.asarray(xs, bool), "eod": eod}
