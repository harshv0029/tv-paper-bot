"""Entry rules for a batch of book ideas (B-2110, B-2111, B-2124, B-2125, B-2127, B-2135, B-2139, B-2140, B-2143, B-2146, B-2148, B-2163).
RESEARCH ONLY: nothing imports this into the live bot; scripts/idea_replay.py scores it with the bot's own stops and exits.
Each function gets one stock's bars `a` (o h l c v atr, plus n, first = its first bar's position in time) and returns
{(family, variant, params): (bool array, way)}. way +1 = buy on these bars, -1 = sell short. The caller runs it a second time on
reciprocal prices, where every way flips, so each rule is tested in both directions. A signal at bar t uses bars <= t only."""
import numpy as np
import pandas as pd


def rmax(x, n):
    return pd.Series(x).rolling(n).max().to_numpy()


def rmin(x, n):
    return pd.Series(x).rolling(n).min().to_numpy()


def rmean(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def lag(x, k=1):
    return np.r_[np.full(k, np.nan), x[:-k]]


def fresh(x):
    return x & ~np.r_[False, x[:-1]]


def pivots(x, n, high=True):
    """Bars whose value is the highest (lowest) of n bars each side. Known n bars later."""
    s = pd.Series(x)
    best = (s.rolling(2 * n + 1).max() if high else s.rolling(2 * n + 1).min()).to_numpy()
    i = np.arange(2 * n, len(x)) - n
    i = i[x[i] == best[i + n]]
    return i[np.r_[True, np.diff(i) > n]] if len(i) else i


def last_known(piv, n, size, back=0):
    """Per bar: position of the last pivot already known (back=1: the one before it); -1 = none."""
    k = np.searchsorted(piv + n, np.arange(size), side="right") - 1 - back
    return np.where(k >= 0, piv[np.maximum(k, 0)], -1) if len(piv) else np.full(size, -1)


def gapforce(a):
    """B-2110 (Elder): gap over the last high; Force Index on the gap bar tells a real gap from a common one."""
    h1, l1 = lag(a.h), lag(a.l)
    fi = (a.c - lag(a.c)) * a.v
    size = np.abs(fi)
    up, dn = a.l > h1, a.h < l1
    out = {("gapforce", "go", "fnone"): (up, 1), ("gapforce", "fade", "fnone"): (dn, 1),
           ("gapforce", "fade", "fsmall"): (dn & (size < lag(rmean(size, 20))), 1)}
    for n in (20, 50):
        out["gapforce", "go", f"fhi{n}"] = (up & (fi >= lag(rmax(fi, n))), 1)
    after = np.r_[np.zeros(3, bool), up[:-3]] & (rmean(a.v, 3) > lag(rmean(a.v, 3), 4)) & (rmin(a.l, 3) > lag(h1, 3))
    held = np.r_[np.zeros(3, bool), up[:-3]] & (rmin(a.l, 3) > lag(h1, 3))
    out["gapforce", "go3", "fheld"], out["gapforce", "go3", "fvolafter"] = (held, 1), (after, 1)
    return out


def volborder(a):
    """B-2111 (Elder): a tight range with the close near its top; does rising volume tell the side of the break? And a widening
    triangle after a fall: close above its last swing high."""
    out = {}
    for n, w in ((20, 5), (40, 7)):
        top, bot = rmax(a.h, n), rmin(a.l, n)
        near = (top - bot <= w * a.atr) & (a.c >= top - 0.25 * (top - bot))
        rise = rmean(a.v, 5) >= 1.3 * lag(rmean(a.v, 15), 5)
        out["rangeborder", "neartop", f"fnone_n{n}"] = (fresh(near), 1)
        out["rangeborder", "neartop", f"fvolup_n{n}"] = (fresh(near & rise), 1)
        out["rangeborder", "neartop", f"fvoldn_n{n}"] = (fresh(near & ~rise), 1)
    for n in (5, 10):
        ph, pl = pivots(a.h, n), pivots(a.l, n, False)
        h1, h2, l1, l2 = last_known(ph, n, a.n), last_known(ph, n, a.n, 1), last_known(pl, n, a.n), last_known(pl, n, a.n, 1)
        ok = (h2 >= 0) & (l2 >= 0)
        wide = ok & (a.h[h1] > a.h[h2]) & (a.l[l1] < a.l[l2]) & (a.c[np.minimum(h2, l2)] < lag(a.c, 60)[np.minimum(h2, l2)])
        out["widening", "break", f"n{n}"] = (fresh(wide & (a.c > a.h[h1])), 1)
    return out


def trendline(a):
    """B-2124 (Murphy): third touch, channel failure, channel break, third fan line."""
    out, t = {}, np.arange(a.n)
    for n in (5, 10):
        pl, ph = pivots(a.l, n, False), pivots(a.h, n)
        i1, i2, i3 = (last_known(pl, n, a.n, k) for k in (0, 1, 2))
        new = np.zeros(a.n, bool)
        new[(pl + n)[pl + n < a.n]] = True
        up = (i2 >= 0) & (a.l[i1] > a.l[i2])
        with np.errstate(invalid="ignore", divide="ignore"):
            slope = (a.l[i1] - a.l[i2]) / (i1 - i2)
            line = a.l[i1] + slope * (t - i1)
            s23 = (a.l[i2] - a.l[i3]) / (i2 - i3)
            on = np.abs(a.l[i2] + s23 * (i1 - i2) - a.l[i1]) <= 0.5 * a.atr
        out["trendline", "touch2", f"n{n}"] = (new & up & (a.c > line), 1)
        out["trendline", "touch3", f"n{n}"] = (new & up & (i3 >= 0) & (a.l[i2] > a.l[i3]) & on & (a.c > line), 1)
        # the channel: parallel through the highest swing high between the two lows
        j1 = last_known(ph, n, a.n)
        width = np.full(a.n, np.nan)
        for q in np.flatnonzero(new & up):
            hi = ph[(ph > i2[q]) & (ph < i1[q])]
            if len(hi):
                width[q] = np.max(a.h[hi] - (a.l[i1[q]] + slope[q] * (hi - i1[q])))
        grp = np.maximum.accumulate(np.where(new, t, 0))
        width = np.where(up, width[grp], np.nan)
        with np.errstate(invalid="ignore"):
            out["trendline", "chbreak", f"n{n}"] = (fresh(a.c > line + width), 1)
            under = fresh(up & (a.c < line))
            short_of = (j1 > i1) & (a.h[j1] < a.l[i1] + slope * (j1 - i1) + 0.75 * width)
            out["trendline", "break", f"fnone_n{n}"] = (under, -1)
            out["trendline", "break", f"fchfail_n{n}"] = (under & short_of, -1)
        out["trendline", "fan3", f"n{n}"], out["trendline", "fan1", f"n{n}"] = ((x, 1) for x in _fan(a, ph, n))
    return out


def _fan(a, ph, n):
    """Lines from a major high through later swing highs: bars that close above the third line, and above the first."""
    third, one = np.zeros(a.n, bool), np.zeros(a.n, bool)
    top, k, top_until = -1, 0, 0
    for q in ph:
        if q < top_until or (len(third) and a.h[q] < np.max(a.h[max(0, q - 120):q + 1])):
            continue
        top, k, frm = q, 0, q
        end = min(a.n, q + 250)
        above = np.flatnonzero(a.c[q + 1:end] > a.h[q])
        end = q + 1 + int(above[0]) if len(above) else end
        for p in ph[(ph > q) & (ph < end)]:
            if p < frm:
                continue
            t = np.arange(p + n, end)
            hit = np.flatnonzero(a.c[t] > a.h[q] + (a.h[p] - a.h[q]) / (p - q) * (t - q)) if len(t) else t
            if not len(hit):
                break
            k, frm = k + 1, t[hit[0]]
            if k == 1:
                one[frm] = True
            if k == 3:
                third[frm] = True
                break
        top_until = end
    return third, one


def speedline(a, w=120):
    """B-2125 (Murphy): lines from the start of an advance through 2/3 (62%) and 1/3 (38%) of it at its high."""
    out = {}
    if a.n <= w + 5:
        return out
    L = np.lib.stride_tricks.sliding_window_view(a.l, w)
    H = np.lib.stride_tricks.sliding_window_view(a.h, w)
    il = L.argmin(1)
    ih = np.where(np.arange(w)[None, :] >= il[:, None], H, -np.inf).argmax(1)
    r = np.arange(len(L))
    low, high, t = L[r, il], H[r, ih], np.full(len(L), w - 1)
    c, lo, atr = a.c[w - 1:], a.l[w - 1:], a.atr[w - 1:]
    ok = (high - low >= 6 * atr) & (t - ih >= 3) & (ih - il >= 10)
    for name, hi, lw in (("speed", 2 / 3, 1 / 3), ("fib", 0.62, 0.38)):
        with np.errstate(invalid="ignore", divide="ignore"):
            f = (t - il) / (ih - il) * (high - low)
        up, dn = low + hi * f, low + lw * f
        out["speedline", "bounce", f"q{name}"] = (np.r_[np.zeros(w - 1, bool), fresh(ok & (lo <= up) & (c > up))], 1)
        out["speedline", "break", f"q{name}"] = (np.r_[np.zeros(w - 1, bool), fresh(ok & (c < dn))], -1)
    return out


def traps(a):
    """B-2127 (Murphy): bull trap, and a head and shoulders top whose neckline break is taken back."""
    out, vm = {}, rmean(a.v, 50)
    for n in (20, 55):
        top = lag(rmax(a.h, n))
        s = np.flatnonzero(fresh(a.c > top))
        for f in ("none", "vol"):
            sig = np.zeros(a.n, bool)
            for i in s if f == "none" else s[a.v[s] < vm[s]]:
                j = np.flatnonzero((a.c[i + 1:i + 6] < top[i]) & ((a.v[i + 1:i + 6] > vm[i + 1:i + 6]) | (f == "none")))
                if len(j):
                    sig[i + 1 + j[0]] = True
            out["bulltrap", "back", f"f{f}_n{n}"] = (sig, -1)
    for n in (5, 10):
        ph = pivots(a.h, n)
        brk, fail = np.zeros(a.n, bool), np.zeros(a.n, bool)
        for x, y, z in zip(ph[:-2], ph[1:-1], ph[2:]):
            if not (a.h[y] > a.h[x] + a.atr[y] and a.h[y] > a.h[z] + a.atr[y] and z - x <= 20 * n):
                continue
            p, q = x + int(a.l[x:y + 1].argmin()), y + int(a.l[y:z + 1].argmin())
            t = np.arange(z + n, min(a.n, z + n + 6 * n))
            neck = a.l[p] + (a.l[q] - a.l[p]) / (q - p) * (t - p)
            b = np.flatnonzero(a.c[t] < neck)
            if not len(b):
                continue
            brk[t[b[0]]] = True
            back = np.flatnonzero(a.c[t[b[0] + 1:b[0] + 21]] > neck[b[0] + 1:b[0] + 21])
            if len(back):
                fail[t[b[0] + 1 + back[0]]] = True
        out["headshoulders", "break", f"n{n}"], out["headshoulders", "failed", f"n{n}"] = (brk, -1), (fail, 1)
    return out


def bases(a):
    """B-2140, B-2146, B-2148: breakouts from a pause of 5 to 26 weeks above a rising 200-day mean, counted since the stock last
    crossed it; swing lows undercut inside the base; a drifting handle; a rise straight from the low of the base."""
    names = ("k12", "k3", "k4p", "any", "u0", "u1", "u2p", "u1vol", "wedge", "nowedge", "straight", "nostraight", "clean")
    sig = {x: np.zeros(a.n, bool) for x in names}
    fail = {x: np.zeros(a.n, bool) for x in ("k13", "k4p")}
    ma, vm = rmean(a.c, 200), rmean(a.v, 50)
    good = (a.c > ma) & (ma > lag(ma, 20))
    below = a.c < ma
    run10 = rmean(below.astype(float), 10) >= 1.0
    pl = pivots(a.l, 3, False)
    on, k, m, tm = False, 0, 0.0, 0
    for t in range(220, a.n):
        if not on:
            if good[t]:
                on, k, m, tm = True, 0, a.h[t], t
            continue
        if run10[t]:
            on = False
            continue
        if a.c[t] > m and 25 <= t - tm <= 130:
            lows, base_low = a.l[tm:t], a.l[tm:t].min()
            if base_low >= 0.65 * m:
                k += 1
                sig["any"][t] = True
                sig["k12" if k <= 2 else "k3" if k == 3 else "k4p"][t] = True
                u = uv = 0
                for p in pl[(pl > tm) & (pl + 3 < t)]:
                    b = np.flatnonzero(a.l[p + 4:t] < a.l[p])
                    if len(b):
                        j = p + 4 + int(b[0])
                        r = np.flatnonzero(a.c[j:min(t, j + 6)] > a.l[p])
                        if len(r):
                            u, uv = u + 1, uv + (a.v[j + r[0]] > vm[j + r[0]])
                sig["u0" if u == 0 else "u1" if u == 1 else "u2p"][t] = True
                sig["u1vol"][t] = uv > 0
                wedge = np.polyfit(np.arange(10), a.l[t - 10:t], 1)[0] > 0 and a.h[t - 10:t].max() < m
                after = a.h[tm + int(lows.argmin()):t]
                straight = (np.maximum.accumulate(after) - a.l[tm + int(lows.argmin()):t]).max() < 1.5 * a.atr[t] + (after[0] - base_low)
                for x, y in (("wedge", wedge), ("nowedge", not wedge), ("straight", straight), ("nostraight", not straight), ("clean", not wedge and not straight)):
                    sig[x][t] = y
                f = np.flatnonzero(a.c[t + 1:t + 11] < m)
                if len(f):
                    fail["k4p" if k >= 4 else "k13"][t + 1 + f[0]] = True
        if a.h[t] > m:
            m, tm = a.h[t], t
    fam = {"k": "basecount", "a": "basecount", "u": "undercut"}
    out = {(fam.get(x[0] if x not in ("nowedge",) else "n", "handlefault"), "breakout", "f" + x): (s, 1) for x, s in sig.items()}
    out.update({("basecount", "fail", "f" + x): (s, -1) for x, s in fail.items()})
    return out


def listing(a):
    """B-2135, B-2143: first base after a listing (45 to 250 days old), and 55-day breakouts by the stock's age. A stock whose first
    candle is in the store's first quarter was listed before 2016; first candles of 2026 are left out (late starts, renames)."""
    out, age = {}, np.arange(a.n)
    ath = lag(np.maximum.accumulate(a.h))
    since = age - lag(np.maximum.accumulate(np.where(a.h >= np.r_[0, np.maximum.accumulate(a.h)[:-1]], age, 0)).astype(float))
    new = a.c > ath
    low = lag(rmin(a.l, 20))
    first_base = new & (since >= 20) & (low >= 0.65 * ath)
    young = a.listed
    none = np.zeros(a.n, bool)
    out["newlisting", "firstbase", "fnew"] = (first_base & (age >= 45) & (age <= 250) if young else none, 1)
    out["newlisting", "firstbase", "fold"] = (first_base & (age > 750), 1)
    b = fresh(a.c > lag(rmax(a.h, 55)))
    for name, lo, hi in (("y0to3", 60, 750), ("y3to5", 750, 1250), ("y5to10", 1250, 99999)):
        out["listingage", "brk55", "f" + name] = (b & (age >= lo) & (age < hi) if young else none, 1)
    out["listingage", "brk55", "folder"] = (none if young or a.late else b, 1)
    return out


def splitrun(a):
    """B-2139 (O'Neil): around the day a split takes effect."""
    ex = np.flatnonzero(a.split > 0)
    out = {}
    run = a.c / lag(a.c, 10) - 1
    for name, at in (("d10before", -10), ("d1after", 0), ("d10after", 9)):
        s = np.zeros(a.n, bool)
        i = ex + at
        s[i[(i >= 0) & (i < a.n)]] = True
        out["splitrun", "hold", "f" + name] = (s, 1)
    near = np.zeros(a.n, bool)
    for i in ex:
        near[max(0, i - 10):i + 10] = True
    out["splitrun", "climax", "fsplit"] = (fresh((run >= 0.25) & near), -1)
    out["splitrun", "climax", "fall"] = (fresh(run >= 0.25), -1)
    return out


def twotf(a):
    """B-2163 (Douglas), 1h candles: a dip to the last swing low that holds, with the daily chart in an uptrend / whatever / not."""
    n = 5
    pl = pivots(a.l, n, False)
    i1 = last_known(pl, n, a.n)
    sup = np.where(i1 >= 0, a.l[i1], np.nan)
    with np.errstate(invalid="ignore"):
        dip = fresh((a.l <= sup + 0.5 * a.atr) & (a.c > sup) & (a.c > a.o))
    day = a.day
    d = pd.DataFrame({"d": day, "h": a.h, "l": a.l}).groupby("d").agg(h=("h", "max"), l=("l", "min"))
    dh, dl = d.h.to_numpy(), d.l.to_numpy()
    ph, pq = pivots(dh, 3), pivots(dl, 3, False)
    x = [last_known(p, 3, len(d), k) for p in (ph, pq) for k in (0, 1)]
    trend = (x[1] >= 0) & (x[3] >= 0) & (dh[x[0]] > dh[x[1]]) & (dl[x[2]] > dl[x[3]])
    known = pd.Series(np.r_[False, trend[:-1]], index=d.index)[day].to_numpy()  # the last finished day
    return {("twotf", "dip", "fnone"): (dip, 1), ("twotf", "dip", "fup"): (dip & known, 1), ("twotf", "dip", "fnotup"): (dip & ~known, 1)}


ONE_STOCK = {"gapforce": gapforce, "volborder": volborder, "trendline": trendline, "speedline": speedline, "traps": traps, "bases": bases,
             "listing": listing, "splitrun": splitrun, "twotf": twotf}
