"""B-1896 A2: book789 / book1012 signals for many stocks at once (rows = bars, columns = stocks), so one pass over the bot's
list costs one matrix computation per signal key instead of one pandas run per stock. The rules are book789.precompute and
book1012.precompute, moved from arrays to matrices; tests/test_b1896_a2_book_paper.py asserts equality stock by stock.
Each column is right-aligned: its last bar sits in the last row, NaN above its first bar. Families that need day groups run the
original function per stock (they fire once a day). Pure calculation: no fetch, no database, no order."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

import book789
import book1012

COLS = ("Open", "High", "Low", "Close", "Volume")
PER_STOCK = ("dp_session_shift", "chan2_event_gap_drift")
BENCH = ("ltcm_relval",) + book1012.BENCH_FAMILIES
_ERF_X = np.linspace(-6, 6, 24001)
_ERF_Y = np.array([math.erf(x) for x in _ERF_X])


def module_of(family):
    return book789 if family in book789.FAMILIES else book1012


class Panel:
    """frames = {symbol: OHLCV frame with a DatetimeIndex}; keeps the last `bars` rows of each."""

    def __init__(self, frames: dict, tf: str, bars: int, bench=None):
        self.tf, self.syms = tf, [s for s, f in frames.items() if f is not None and len(f)]
        self.frames = {s: frames[s].iloc[-bars:] for s in self.syms}
        self.T = max((len(f) for f in self.frames.values()), default=0)
        S = len(self.syms)
        self.n = np.array([len(self.frames[s]) for s in self.syms], int)
        self.ts = np.full((self.T, S), np.iinfo(np.int64).min, np.int64)
        for k in COLS:
            setattr(self, k[0].lower(), np.full((self.T, S), np.nan))
        for j, s in enumerate(self.syms):
            f = self.frames[s]
            self.ts[self.T - len(f):, j] = pd.DatetimeIndex(f.index).tz_localize(None).to_numpy("datetime64[ns]").astype("int64")
            for k in COLS:
                getattr(self, k[0].lower())[self.T - len(f):, j] = f[k].to_numpy(float)
        self.bench = None
        if bench is not None and S:
            b = pd.Series(bench)
            bt = pd.DatetimeIndex(b.index).tz_localize(None).to_numpy("datetime64[ns]").astype("int64")
            i = np.searchsorted(bt, self.ts, "right") - 1               # last index bar at or before the stock's bar (ffill)
            first = np.take_along_axis(self.ts, (self.T - self.n)[None, :], 0)
            v = np.where(i >= 0, b.to_numpy(float)[np.clip(i, 0, None)], np.nan)
            # precompute() reindexes onto the stock's own bars and then fills forward: a bar with no index bar of the same time
            # takes the last earlier *stock bar* that had one
            hit = (i >= 0) & (bt[np.clip(i, 0, None)] == self.ts) & (self.ts >= first)
            self.bench = pd.DataFrame(np.where(hit, v, np.nan)).ffill().to_numpy()
        self._memo = {}

    def memo(self, key, fn):
        if key not in self._memo:
            self._memo[key] = fn()
        return self._memo[key]


def _sh(x, k=1):
    out = np.full_like(x, np.nan, dtype=float)
    if k < len(x):
        out[k:] = x[:-k]
    return out


def _r(x, w, m=None):
    return pd.DataFrame(x).rolling(w, min_periods=w if m is None else m)


def _up(x, thr):
    return (x > thr) & (_sh(x) <= thr)


def _dn(x, thr):
    return (x < thr) & (_sh(x) >= thr)


def _z(x, w):
    r = _r(x, w)
    return (x - r.mean().to_numpy()) / r.std().to_numpy()


def atr14(p: Panel):
    def calc():
        pc = _sh(p.c)
        first = np.isfinite(p.c) & ~np.isfinite(pc)
        pc = np.where(first, p.c, pc)
        tr = np.maximum(p.h - p.l, np.maximum(np.abs(p.h - pc), np.abs(p.l - pc)))
        return pd.DataFrame(tr).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().to_numpy()
    return p.memo("atr", calc)


def _cusum(r, sig, h):
    T, S = r.shape
    ev = np.zeros((T, S), int)
    sp, sn = np.zeros(S), np.zeros(S)
    ok = np.isfinite(sig) & (sig > 0) & np.isfinite(r)
    for i in range(1, T):
        o = ok[i]
        if not o.any():
            continue
        x = np.where(o, r[i], 0.0)
        sp, sn = np.where(o, np.maximum(0.0, sp + x), sp), np.where(o, np.minimum(0.0, sn + x), sn)
        up = o & (sp > h * sig[i])
        dn = o & ~up & (sn < -h * sig[i])
        ev[i] = np.where(up, 1, np.where(dn, -1, 0))
        sp, sn = np.where(up, 0.0, sp), np.where(dn, 0.0, sn)
    return ev


def _adf(p):
    def calc():
        y, w = np.log(p.c), 50
        x, dy = _sh(y), y - _sh(y)
        s = lambda v: _r(v, w).sum().to_numpy()  # noqa: E731
        sx, sy, sxx, sxy, syy = s(x), s(dy), s(x * x), s(x * dy), s(dy * dy)
        sc = sxx - sx * sx / w
        b = (sxy - sx * sy / w) / sc
        a = (sy - b * sx) / w
        sse = syy - 2 * a * sy - 2 * b * sxy + w * a * a + 2 * a * b * sx + b * b * sxx
        # se^2 = floor(sse / (w-2)) / sc; same floor as book789._adf_t (np.where keeps NaN as NaN)
        v = sse / (w - 2)
        t = b / np.sqrt(np.where(v < 1e-18, 1e-18, v) / sc)
        t[~np.isfinite(t)] = np.nan
        return t
    return p.memo("adf", calc)


def _ffd_z(p, d):
    def calc():
        w = [1.0]
        for k in range(1, 50):
            w.append(-w[-1] * (d - k + 1) / k)
        y = np.log(p.c)
        x = np.full_like(y, np.nan)
        if len(y) >= 50:
            acc = np.zeros((len(y) - 49, y.shape[1]))
            for k, wk in enumerate(w):
                acc += wk * y[49 - k:len(y) - k]
            x[49:] = acc
        return _z(x, 100)
    return p.memo(("ffd", d), calc)


def _entropy(p):
    def calc():
        first = np.isfinite(p.c) & ~np.isfinite(_sh(p.c))
        s = ((p.c - np.where(first, p.c, _sh(p.c))) > 0).astype(int)
        prev = np.where(first, 0, np.vstack([np.zeros((1, s.shape[1]), int), s[:-1]]))
        word = s * 2 + prev
        has = np.isfinite(p.c)
        ent = np.zeros(p.c.shape)
        bad = np.zeros(p.c.shape, bool)
        for k in range(4):
            cnt = _r(np.where(has, (word == k).astype(float), np.nan), 30).sum().to_numpy()
            bad |= np.isnan(cnt)
            q = np.round(cnt) / 30
            with np.errstate(divide="ignore", invalid="ignore"):
                ent -= np.where(q > 0, q * np.log2(np.where(q > 0, q, 1)), 0.0)
        ent[bad] = np.nan
        return ent
    return p.memo("ent", calc)


def _vavg(p):
    return p.memo("vavg", lambda: _sh(_r(p.v, 20).mean().to_numpy()))


def _per_stock(p, family, variant, pval):
    out = {k: np.zeros(p.c.shape, int if k == "sig" else bool) for k in ("sig", "xl", "xs")}
    mod = module_of(family)
    for j, s in enumerate(p.syms):
        pre = mod.precompute(p.frames[s], p.tf, family, variant, pval, bench=None)
        for k in out:
            out[k][p.T - p.n[j]:, j] = pre[k]
    return out


@np.errstate(all="ignore")
def signals(p: Panel, family: str, variant: str, pval) -> dict:
    """{'sig', 'xl', 'xs'} matrices, same meaning as precompute()."""
    if family in PER_STOCK:
        return _per_stock(p, family, variant, pval)
    o, h, lo, c, v, atr = p.o, p.h, p.l, p.c, p.v, atr14(p)
    lc = p.memo("lc", lambda: np.log(c))
    shape = c.shape
    sig, xl, xs = np.zeros(shape), np.zeros(shape, bool), np.zeros(shape, bool)
    P = float(pval)
    flip = -1 if variant == "rev" else 1
    if family == "afml_cusum":
        r = lc - _sh(lc)
        sd = p.memo("ewsd", lambda: _sh(pd.DataFrame(r).ewm(span=50, min_periods=50).std().to_numpy()))
        sig = flip * _cusum(r, sd, P)
    elif family == "afml_sadf":
        sig = np.where(_up(_adf(p), P), flip * np.sign(lc - _sh(lc, 50)), 0)
    elif family == "afml_ffd":
        z = _ffd_z(p, P)
        sig = np.where(_dn(z, -2.0), 1, np.where(_up(z, 2.0), -1, 0))
        xl, xs = np.nan_to_num(z, nan=0.0) >= 0, np.nan_to_num(z, nan=0.0) <= 0
    elif family == "afml_entropy":
        sig = np.where(_dn(_entropy(p), P), flip * np.sign(lc - _sh(lc, 30)), 0)
    elif family == "afml_bvc":
        def imb():
            dp = c - _sh(c)
            z = np.nan_to_num(dp / _r(dp, 50).std().to_numpy(), nan=0.0, posinf=0.0, neginf=0.0)
            sv = v * np.interp(z / math.sqrt(2.0), _ERF_X, _ERF_Y)
            return _r(sv, 20).sum().to_numpy() / _r(v, 20).sum().to_numpy()
        x = p.memo("bvc", imb)
        sig = flip * np.where(_up(x, P), 1, np.where(_dn(x, -P), -1, 0))
    elif family == "am_capitulation":
        r = _r(c, 20)
        mid, sd, pc = r.mean().to_numpy(), r.std().to_numpy(), _sh(c)
        hi10, lo10, pa = _sh(_r(c, 10).max().to_numpy()), _sh(_r(c, 10).min().to_numpy()), _sh(atr)
        flush = ((hi10 - pc) / pa >= P) & (pc < _sh(mid - 2 * sd))
        pop = ((pc - lo10) / pa >= P) & (pc > _sh(mid + 2 * sd))
        sig = np.where(flush & (c > o) & (c > pc), 1, np.where(pop & (c < o) & (c < pc), -1, 0))
    elif family == "am_distressed":
        hi, low = _r(c, 252, 120).max().to_numpy(), _r(c, 252, 120).min().to_numpy()
        deep = _r((c <= (1 - P) * hi).astype(float), 60, 1).max().to_numpy() > 0
        high = _r((c >= low / (1 - P)).astype(float), 60, 1).max().to_numpy() > 0
        rel = c - _r(c, 50).mean().to_numpy()
        sig = np.where(deep & _up(rel, 0.0), 1, np.where(high & _dn(rel, 0.0), -1, 0))
    elif family == "am_tsmom":
        mom = np.sign(lc - _sh(lc, int(pval)))
        pm = _sh(mom)
        sig = np.where((mom == 1) & (pm == -1), 1, np.where((mom == -1) & (pm == 1), -1, 0))
        xl, xs = mom == -1, mom == 1
    elif family == "ltcm_relval":
        if p.bench is not None:
            z = p.memo("rel60", lambda: _z(lc - np.log(p.bench), 60))
            sig = np.where(_dn(z, -P), 1, np.where(_up(z, P), -1, 0))
            xl, xs = np.nan_to_num(z, nan=0.0) >= 0, np.nan_to_num(z, nan=0.0) <= 0
    elif family == "dp_flash_fade":
        rng, pc, pa = h - lo, _sh(c), _sh(atr)
        loc = np.where(rng > 0, (c - lo) / rng, 0.5)
        vol = v >= 3 * _vavg(p)
        dn, up = vol & (lo <= pc - P * pa), vol & (h >= pc + P * pa)
        sig = (np.where(dn & (loc >= 0.5), 1, np.where(up & (loc <= 0.5), -1, 0)) if variant == "rev"
               else np.where(up & (loc >= 0.75), 1, np.where(dn & (loc <= 0.25), -1, 0)))
    elif family == "dp_absorb":
        ab = (v >= P * _vavg(p)) & (h - lo <= 0.5 * atr)
        if variant == "brk":
            ahi = _sh(pd.DataFrame(np.where(ab, h, np.nan)).ffill(limit=5).to_numpy())
            alo = _sh(pd.DataFrame(np.where(ab, lo, np.nan)).ffill(limit=5).to_numpy())
            sig = np.where(_up(c - ahi, 0.0), 1, np.where(_dn(c - alo, 0.0), -1, 0))
        else:
            sig = np.where(ab, -np.sign(c - _sh(c, 5)), 0)
    elif family == "dp_sweep_reclaim":
        k = int(P)
        plo, phi = _sh(_r(lo, k).min().to_numpy()), _sh(_r(h, k).max().to_numpy())
        if variant == "swp":
            sig = np.where((lo < plo) & (c > plo), 1, np.where((h > phi) & (c < phi), -1, 0))
        else:
            big = (h - lo >= 2.5 * atr) & (v >= 3 * _vavg(p))
            bup, bdn = _sh((big & (c > phi)).astype(float)) == 1, _sh((big & (c < plo)).astype(float)) == 1
            sig = np.where(bup & (c < _sh(phi)), -1, np.where(bdn & (c > _sh(plo)), 1, 0))
    elif family == "dp_index_lead":
        if p.bench is not None:
            lb = np.log(p.bench)
            rb, rs = lb - _sh(lb), lc - _sh(lc)
            sdb = _sh(_r(rb, 20).std().to_numpy())
            R, B = pd.DataFrame(rs), pd.DataFrame(rb)
            corr = _sh(R.rolling(60, min_periods=60).corr(B).to_numpy())
            beta = _sh(R.rolling(60, min_periods=60).cov(B).to_numpy() / B.rolling(60, min_periods=60).var().to_numpy())
            lag = (rs * np.sign(rb)) <= 0.25 * beta * np.abs(rb)
            sig = np.where((np.abs(rb) >= P * sdb) & (corr >= 0.5) & (beta > 0) & lag, np.sign(rb), 0)
    elif family == "ein_hype_break":
        if variant == "abs" or p.bench is not None:
            x = c if variant == "abs" else c / p.bench
            ext = p.memo(("ein", variant), lambda: x / _r(x, 200).mean().to_numpy() - 1)
            hot = _r((ext >= P).astype(float), 60, 1).max().to_numpy() > 0
            cold = _r((ext <= -P / (1 + P)).astype(float), 60, 1).max().to_numpy() > 0
            lo20, hi20 = _sh(_r(c, 20).min().to_numpy()), _sh(_r(c, 20).max().to_numpy())
            sig = np.where(hot & _dn(c - lo20, 0.0), -1, np.where(cold & _up(c - hi20, 0.0), 1, 0))
            d50 = np.nan_to_num(c - _r(c, 50).mean().to_numpy())
            xs, xl = d50 > 0, d50 < 0
    elif family == "chan2_vr_regime":
        vr = p.memo("vr", lambda: _r(lc - _sh(lc, 10), 250).var().to_numpy() / (10 * _r(lc - _sh(lc), 250).var().to_numpy()))
        z, mom = p.memo("z20", lambda: _z(c, 20)), np.sign(lc - _sh(lc, 20))
        pm = _sh(mom)
        mr, tr = vr < P, vr > 1 / P
        sig = np.where(mr & _dn(z, -1.5), 1, np.where(mr & _up(z, 1.5), -1, 0))
        sig = np.where(tr & (mom == 1) & (pm == -1), 1, np.where(tr & (mom == -1) & (pm == 1), -1, sig))
        zz = np.nan_to_num(z)
        xl, xs = np.where(tr, mom == -1, zz >= 0), np.where(tr, mom == 1, zz <= 0)
    elif family == "chan2_hedge_spread_bb":
        if p.bench is not None:
            L, lb = int(P), np.log(p.bench)
            Bs = pd.DataFrame(lb).rolling(L, min_periods=L)
            beta = pd.DataFrame(lc).rolling(L, min_periods=L).cov(pd.DataFrame(lb)).to_numpy() / Bs.var().to_numpy()
            z = _z(lc - beta * lb, L)
            sig = np.where(_dn(z, -1.0), 1, np.where(_up(z, 1.0), -1, 0))
            xl, xs = np.nan_to_num(z) >= 0, np.nan_to_num(z) <= 0
    elif family == "chan2_roundlevel_break":
        pc = _sh(c)
        step = P * 0.05 * np.power(10.0, np.floor(np.log10(np.where(pc > 0, pc, np.nan))))
        lv, plv = np.floor(c / step), np.floor(pc / step)
        sig = np.where(lv > plv, 1, np.where(lv < plv, -1, 0))
        xl, xs = lv < plv, lv > plv
    elif family == "chan2_signed_volume_flow":
        rng = h - lo
        loc = np.where(rng > 0, (c - lo) / rng, 0.5)
        sv = np.sign(c - _sh(c)) * v if variant == "tick" else (2 * loc - 1) * v
        fl = _r(sv, int(P)).sum().to_numpy() / _r(v, int(P)).sum().to_numpy()
        sig = np.where(_up(fl, 0.3), 1, np.where(_dn(fl, -0.3), -1, 0))
        xl, xs = np.nan_to_num(fl) < 0, np.nan_to_num(fl) > 0
    else:
        raise ValueError(f"unknown family {family!r}")
    sig = np.nan_to_num(np.asarray(sig, float), nan=0.0).astype(int)
    sig[~np.isfinite(atr) | (atr <= 0)] = 0
    return {"sig": sig, "xl": np.asarray(xl, bool), "xs": np.asarray(xs, bool)}
