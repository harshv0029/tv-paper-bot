"""B-2190: one day of the index option, multi-leg and index-future rules above 1.00, on the bot's own minute tape (PAPER ONLY).

The rules are those of the tests that gave their PFnet: signals, gates, stops and exits come from scripts/b2075_iv_families.py (B-2076
to B-2081), b2022_idxgap_options.py (B-2073) b2101_gtt_options.py (B-2101) and b2194_sellers.py (B-2194) on the stored index candles. The tests worked their option
prices out from VIX; here every option price is the quote the bot saw in that minute (docs/fno_tape), on the contract of the nearest
expiry. A trade with no quote at its entry is left out and counted. Same day in, same day out: nothing is carried.
Spread and cost as in each test. A rule without a stop (condors held to the close, or with a target only) is refused (user
2026-12-23: "SL is must have"). `day_trades(day, tags)` -> [(tag, row)], rows as in share_paper_book.py."""
import bisect
import collections
import datetime as dt
import glob
import gzip
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import b2022_idxgap_options as G  # noqa: E402
import b2075_iv_families as B  # noqa: E402
import b2101_gtt_options as T  # noqa: E402
import b2194_sellers as Z  # noqa: E402

FH, P = B.FH, B.P
FAMILIES = ("ivrv_gamma", "trend_debit", "idxgap_v6x", "idxgap_opt", "expiry_condor", "fut_vixdiv", "fut_hedge_iv", "gtt_opt", "sold_opt", "credit_spread")
NAMES = ("NIFTY", "SENSEX")
ALL_NAMES = ("NIFTY", "SENSEX", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
LOTS = {"NIFTY": 65, "SENSEX": 20, "BANKNIFTY": 30, "FINNIFTY": 60, "MIDCPNIFTY": 120}   # only spreads the fixed Rs 20 an order
WAIT_MIN = 3    # an entry needs a quote this soon after the signal candle closes
RIGHT = {"call": "CE", "put": "PE"}


def has_stop(tag):
    p = tag.split("__")
    return p[0] in FAMILIES and not (p[0] == "expiry_condor" and "_sl" not in p[4])


def hm(t):
    return t.hour * 60 + t.minute


class Tape:
    """The quotes of one index on one day: spot by minute and, per contract of the nearest expiry, price and delta by minute."""

    def __init__(self, day, name, snaps):
        self.name, self.spot, self.q = name, {}, collections.defaultdict(dict)
        exps = {r[0].split()[-1] for s in snaps for r in s["rows"].get(name, ())}
        exps = sorted((dt.datetime.strptime(e, "%d-%b-%Y").date(), e) for e in exps)
        exps = [e for e in exps if e[0] >= day]
        self.exp, text = exps[0] if exps else (None, None)
        for s in snaps:
            m, col = int(s["minute"][:2]) * 60 + int(s["minute"][3:]), {c: i for i, c in enumerate(s["cols"])}
            for r in [*s["rows"].get(name, ()), *(s.get("wings") or {}).get(name, ())]:  # wings: far legs of SENSEX (B-2194)
                _n, k, cp, e = r[0].split()
                if e == text and r[col["lastPrice"]]:
                    self.q[(float(k), cp)][m] = (float(r[col["lastPrice"]]), abs(r[col["delta"]] or 0.0))
                    self.spot[m] = float(r[col["underlyingValue"]])
        self.mins = sorted(self.spot)
        self.at = {k: sorted(v) for k, v in self.q.items()}

    def label(self, k, right):
        return f"{self.name} {k:.0f} {RIGHT[right]} {self.exp:%d-%b-%Y}"

    def entry(self, k, right, m):
        """(minute, price) of the first quote from minute m on, None if there is none within WAIT_MIN."""
        ms = self.at.get((float(k), RIGHT[right]), ())
        i = bisect.bisect_left(ms, m)
        return (ms[i], self.q[(float(k), RIGHT[right])][ms[i]][0]) if i < len(ms) and ms[i] <= m + WAIT_MIN else None

    def price(self, k, right, m):
        """The quote at minute m. Older than WAIT_MIN (the strike left the band the bot asks for): its last time value + today's intrinsic."""
        ms = self.at[(float(k), RIGHT[right])]
        i = bisect.bisect_right(ms, m) - 1
        last = ms[max(i, 0)]
        px = self.q[(float(k), RIGHT[right])][last][0]
        if m - last <= WAIT_MIN:
            return px
        side = 1 if right == "call" else -1
        inner = lambda s: max(side * (s - k), 0.0)  # noqa: E731
        return max(px - inner(self.spot_at(last)), 0.0) + inner(self.spot_at(m))

    def spot_at(self, m):
        return self.spot[self.mins[max(bisect.bisect_right(self.mins, m) - 1, 0)]]

    def by_delta(self, right, m, target):
        best = [(abs(v[m][1] - target), k) for (k, cp), v in self.q.items() if cp == RIGHT[right] and m in v and v[m][1]]
        return min(best)[1] if best else None


def tapes(day, folder, names=NAMES):
    snaps = {}
    for f in sorted(glob.glob(os.path.join(folder, f"{day:%Y-%m-%d}_*.json.gz"))):
        with gzip.open(f, "rt") as fh:
            for s in json.load(fh)["tape"]:
                snaps[s["minute"]] = s
    snaps = [snaps[m] for m in sorted(snaps)]
    out = {n: Tape(day, n, snaps) for n in names}
    return {n: t for n, t in out.items() if t.exp and len(t.mins) > 60}


def use_store(day):
    """The harness files read the stored candles up to `day` instead of their own proxy files."""
    import market_history as mh
    import pandas as pd
    sym = {G.FILES["NIFTY"]: "^NSEI", G.FILES["SENSEX"]: "^BSESN"}
    data = {}
    for tf, back in (("5m", 40), ("15m", 40), ("1h", 60)):
        d = mh.load(tf, list(sym.values()), f"{pd.Timestamp(day) - pd.Timedelta(days=back):%Y-%m-%d}", f"{day:%Y-%m-%d}")
        for fn, s in sym.items():
            g = d[d["sym"] == s].sort_values("ts")
            data[(tf, fn)] = [(t.to_pydatetime().replace(tzinfo=None), float(o), float(h), float(l), float(c))
                              for t, o, h, l, c in zip(g["ts"], g["o"], g["h"], g["l"], g["c"])]
    G.load = lambda tf, fn: data[(tf, fn)]
    v = mh.load("idx1d", ["^INDIAVIX"], None, f"{day:%Y-%m-%d}").sort_values("ts")
    B.VIX.clear()
    B.VIX.update({t.date(): float(c) for t, c in zip(v["ts"], v["c"]) if c == c})
    B.VDAYS[:] = sorted(B.VIX)


class Day:
    def __init__(self, day, folder, next_session):
        self.day, self.next_session, self.lost = day, next_session, collections.Counter()
        self.tape = tapes(day, folder)
        self.out = []
        self._c = {}

    def memo(self, key, fn):
        if key not in self._c:
            self._c[key] = fn()
        return self._c[key]

    def rows(self, n, tf):
        return self.memo(("r", n, tf), lambda: G.load(tf, G.FILES[n]))

    def atr(self, n, tf):
        return self.memo(("a", n, tf), lambda: G.atr14(self.rows(n, tf)))

    def trig(self, n, tf, kind, cut):
        t = self.memo(("t", n, tf, cut), lambda: B.triggers(self.rows(n, tf), tf, dt.time(*cut)))
        return [e for e in t[kind] if e[0] == self.day]

    def gap(self, n, tf):
        return [e for e in self.memo(("g", n, tf), lambda: G.trades_for(n, tf, self.rows(n, tf), None)) if e[0] == self.day]

    def rv(self, n):
        return self.memo(("rv", n), lambda: B.daily_closes(n))

    def end(self, n, tf, i):
        """Minute at which candle i is closed."""
        return hm(self.rows(n, tf)[i][0]) + B.TF_MIN[tf]

    def exit_minute(self, n, tf, xp, i):
        """The minute inside candle i in which the index first stood at xp; its last minute if the tape did not see it."""
        rows, last = self.rows(n, tf), self.end(n, tf, i)
        if xp == rows[i][4]:
            return last
        way = 1 if xp >= rows[i - 1][4] else -1
        t = self.tape[n]
        for m in t.mins[bisect.bisect_left(t.mins, last - B.TF_MIN[tf]):]:
            if m > last:
                break
            if (t.spot[m] - xp) * way >= 0:
                return m
        return last

    def index_exit(self, n, tf, ev, k, ex):
        def work():
            _d, side, e, path = ev
            xp, xi = B.under_exit(self.rows(n, tf), e, path, side, k * self.atr(n, tf)[e], ex)
            return xp, self.exit_minute(n, tf, xp, xi)
        return self.memo(("x", n, tf, ev[1], ev[2], k, ex), work)

    def rec(self, tag, what, side, m0, m1, ep, stop, net_pct, why):
        if stop is None or not stop == stop:
            raise ValueError(f"{tag}: a trade without a stop")
        d = f"{self.day:%Y-%m-%d}"
        self.out.append((tag, {"s": what, "sd": d, "e": d, "ep": round(ep, 2), "d": side, "st": round(float(stop), 2), "x": d,
                               "n": round(net_pct, 3), "r": why, "t": f"{m0 // 60:02d}:{m0 % 60:02d}-{m1 // 60:02d}:{m1 % 60:02d}"}))


def kx(p):
    """'atr2d5_be0d5' -> (2.5, 'be0d5')"""
    a, ex = p.split("_", 1)
    return float(a[3:].replace("d", ".")), ex


def single(D, tag, n, tf, ev, k, ex, otm=0):
    """Bought option on an index signal, out when the index reaches the stop or the target (ivrv_gamma, idxgap_opt)."""
    t, side, right, e = D.tape[n], ev[1], "call" if ev[1] > 0 else "put", ev[2]
    c0 = D.rows(n, tf)[e][4]
    strike = P.strike_for(c0, G.STEP[n], right, otm)
    got = t.entry(strike, right, D.end(n, tf, e))
    if not got or got[1] <= .5:
        D.lost[f"{n} no quote"] += 1
        return
    xp, m1 = D.index_exit(n, tf, ev, k, ex)
    m0, p0 = got
    p1 = t.price(strike, right, max(m1, m0))
    net = p1 * (1 - G.HALF) / (p0 * (1 + G.HALF)) - 1 - G.COST if tag.startswith("idxgap") else (p1 - p0 - G.HALF * 2 * p0) / p0 - G.COST
    D.rec(tag, t.label(strike, right), 1, m0, max(m1, m0), p0, c0 - side * k * D.atr(n, tf)[e], net * 100, "index exit")


def f_ivrv_gamma(D, tag, n, v, tf, p):
    kind, gate, cut = v.split("_")
    if B.gate_iv(gate, D.day, D.rv(n)):
        for ev in D.trig(n, tf, kind, (int(cut[1:-2]), int(cut[-2:]))):
            single(D, tag, n, tf, ev, *kx(p))


def f_trend_debit(D, tag, n, v, tf, p):
    kind, gate, w = v.split("_")
    if not B.gate_iv(gate, D.day, D.rv(n)):
        return
    k, ex = kx(p)
    for ev in D.trig(n, tf, kind, (14, 45)):
        t, side, right, e = D.tape[n], ev[1], "call" if ev[1] > 0 else "put", ev[2]
        c0 = D.rows(n, tf)[e][4]
        kb, ks = (P.strike_for(c0, G.STEP[n], right, x) for x in (0, int(w[1:])))
        a, b = t.entry(kb, right, D.end(n, tf, e)), t.entry(ks, right, D.end(n, tf, e))
        if not a or not b or a[1] - b[1] <= .5:
            D.lost[f"{n} no quote"] += 1
            continue
        m0, p0 = max(a[0], b[0]), a[1] - b[1]
        m1 = max(D.index_exit(n, tf, ev, k, ex)[1], m0)
        p1 = t.price(kb, right, m1) - t.price(ks, right, m1)
        net = (p1 - p0 - G.HALF * 4 * p0) / p0 - G.COST
        D.rec(tag, f"{t.label(kb, right)} / sold {ks:.0f}", 1, m0, m1, p0, c0 - side * k * D.atr(n, tf)[e], net * 100, "index exit")


def _gap_events(D, n, v, tf):
    mode, g, _w, otm = v.split("_")
    for d, gap, e, path in D.gap(n, tf):
        if abs(gap) >= float(g[1:].replace("d", ".")):
            yield (d, (1 if gap > 0 else -1) * (1 if mode == "cont" else -1), e, path), int(otm[3:])


def f_idxgap_opt(D, tag, n, v, tf, p):
    for ev, otm in _gap_events(D, n, v, tf):
        single(D, tag, n, tf, ev, *kx(p), otm=otm)


def f_idxgap_v6x(D, tag, n, v, tf, p):
    """View 6's own exit: 3% under the premium, trailing 3% once 3% up, out after 15 / 30 minutes."""
    hold = int(p.split("_hold")[1])
    trail = next(x[1] for x in B.FNO_C5_EXITS if x[0] == p)
    for ev, otm in _gap_events(D, n, v, tf):
        t, right = D.tape[n], "call" if ev[1] > 0 else "put"
        strike = P.strike_for(D.rows(n, tf)[ev[2]][4], G.STEP[n], right, otm)
        got = t.entry(strike, right, D.end(n, tf, ev[2]))
        if not got or got[1] <= .5:
            D.lost[f"{n} no quote"] += 1
            continue
        m0, p0 = got
        stop, best, px, m1, why = p0 * (1 - trail), p0, p0, m0, "time"
        for m1 in [m for m in t.mins if m0 < m <= m0 + hold] or [m0]:
            px = t.price(strike, right, m1)
            if px <= stop:
                why = "stop"
                break
            best = max(best, px)
            if best >= p0 * (1 + trail):
                stop = max(stop, best * (1 - trail))
        D.rec(tag, t.label(strike, right), 1, m0, m1, p0, p0 * (1 - trail), (px * (1 - G.HALF) / (p0 * (1 + G.HALF)) - 1 - G.COST) * 100, why)


def f_expiry_condor(D, tag, n, v, tf, p):
    struct, dte, gate = v.split("_")
    t, vix = D.tape[n], B.vix_prev(D.day)[0]
    if (0 if t.exp == D.day else 1 if t.exp == D.next_session else 9) != int(dte[3:]):
        return
    if (gate == "vixlt15" and vix >= 15) or (gate == "vixlt13" and vix >= 13) or (gate == "vixge15" and vix < 15):
        return
    ex, step, start = p.split("_", 1)[1], G.STEP[n], 9 * 60 + 45 if tf != "1h" else 10 * 60 + 15
    s0 = t.spot_at(start)
    atm = round(s0 / step) * step
    off = max(round(s0 * {"fly": 0, "c0d5": .005, "c1d0": .01}[struct] / step), 0) * step
    legs = ((atm + off, "call", -1), (atm - off, "put", -1), (atm + off + 4 * step, "call", 1), (atm - off - 4 * step, "put", 1))
    got = [t.entry(k, r, start) for k, r, _q in legs]
    if not all(got):
        D.lost[f"{n} condor: a leg without a quote"] += 1
        return
    m0, prem0 = max(g[0] for g in got), [g[1] for g in got]
    credit = -sum(q * x for (_k, _r, q), x in zip(legs, prem0))
    if credit <= .5 or credit >= 4 * step:
        D.lost[f"{n} condor: no usable credit"] += 1
        return
    stop, prem1, m1, why = credit * (3 if ex == "sl2x" else 2), prem0, m0, "close"
    for m1 in [m for m in t.mins if m0 < m <= hm(G.SQ)] or [m0]:
        prem1 = [t.price(k, r, m1) for k, r, _q in legs]
        now = -sum(q * x for (_k, _r, q), x in zip(legs, prem1))
        if now >= stop or ("tp50" in ex and now <= .5 * credit):
            why = "stop" if now >= stop else "half the credit"
            break
    lot = B.LOT[n]
    spread = sum(max(G.HALF * x, .25) for x in prem0 + prem1)
    cost = sum(FH.round_trip_cost("opt", a * lot, b * lot) for a, b in zip(prem0, prem1))
    back = -sum(q * x for (_k, _r, q), x in zip(legs, prem1))
    net = ((credit - back - spread) * lot - cost) / ((4 * step - credit) * lot)
    D.rec(tag, f"{n} {atm - off:.0f} PE / {atm + off:.0f} CE sold, wings 4 {t.exp:%d-%b-%Y}", -1, m0, m1, credit, stop, net * 100, why)


def f_future(D, tag, n, v, tf, p):
    kind, gate, hedge = (v.split("_") + ["none"])[:3]
    vix, (k, ex) = B.vix_prev(D.day), kx(p)
    for ev in D.trig(n, tf, kind, (14, 45)):
        side, e = ev[1], ev[2]
        thr = .03 if gate == "vixdiv3" else 0.
        if gate != "none" and not ((side > 0 and vix[1] < -thr) or (side < 0 and vix[1] > thr)):
            continue
        t, c0, lot, m0 = D.tape[n], D.rows(n, tf)[e][4], B.LOT[n], D.end(n, tf, e)
        xp, m1 = D.index_exit(n, tf, ev, k, ex)
        way, what = "long" if side > 0 else "short", f"{n} future (index price)"
        if hedge == "none":
            net = FH.trade_result(way, lot, c0, xp)["net_pct"]
        else:
            hr = "put" if side > 0 else "call"
            m = next((x for x in t.mins if m0 <= x <= m0 + WAIT_MIN), None)
            kh = None if m is None else P.strike_for(c0, G.STEP[n], hr, 0) if hedge == "atm" else t.by_delta(hr, m, .25)
            a = kh and t.entry(kh, hr, m)
            sr = "call" if side > 0 else "put"
            ks = t.by_delta(sr, m, .25) if a and hedge == "collar25" else None
            b = ks and t.entry(ks, sr, m)
            if not a or (hedge == "collar25" and not b):
                D.lost[f"{n} no hedge quote"] += 1
                continue
            m1 = max(m1, a[0])
            r = FH.trade_result(way, lot, c0, xp, a[1] * (1 + G.HALF), t.price(kh, hr, m1) * (1 - G.HALF))
            net, cap = r["net_inr"], r["capital_inr"]
            what += f" + {t.label(kh, hr)}"
            if b:
                s0, s1 = b[1] * (1 - G.HALF), t.price(ks, sr, m1) * (1 + G.HALF)
                net += (s0 - s1) * lot - FH.round_trip_cost("opt", s1 * lot, s0 * lot)
                cap -= s0 * lot
                what += f" / sold {ks:.0f}"
            net = net / max(cap, 1.) * 100
        D.rec(tag, what, side, m0, max(m1, m0), c0, c0 - side * k * D.atr(n, tf)[e], net, "index exit")


def f_gtt_opt(D, tag, n, v, tf, p):
    parts = v.split("_")
    mark, otm, code, want = parts[0][1:], int(parts[1] == "otm1"), parts[-2], parts[-1]
    t = D.tape[n]
    if ("noexp" in parts and t.exp == D.day) or ("vixlt15" in parts and B.vix_prev(D.day)[0] >= 15):
        return
    b = 0. if code == "now" else (1 if code[:3] == "brk" else -1) * int(code[3:]) / 100
    s, r = p.split("_")
    s, r = int(s[2:]) / 100, None if r == "close" else float(r[1:].replace("d", "."))
    rows = [x for x in D.rows(n, "5m") if x[0].date() == D.day]
    for mk in ((10, 20), (11, 20), (12, 20)) if mark == "all" else ((int(mark[:2]), int(mark[2:])),):
        m = mk[0] * 60 + mk[1]
        spot = t.spot_at(m)
        atm = round(spot / G.STEP[n]) * G.STEP[n]
        for right, sg in (("call", 1), ("put", -1)):
            if not T.want(want, right, spot >= rows[0][1]):
                continue
            k = atm + sg * otm * G.STEP[n]
            if not t.entry(k, right, m):
                D.lost[f"{n} no quote"] += 1
                continue
            ms = [x for x in t.mins if m <= x <= 15 * 60 + 15]
            q = [t.price(k, right, x) for x in ms]
            w = T.walk(q, q, q, q, b, s, r)
            if w:
                D.rec(tag, t.label(k, right), 1, m, ms[w[1]], q[0] * (1 + b), q[0] * (1 + b) * (1 - s), w[0] * 100, w[2])


def f_sold(D, tag, n, v, tf, p):
    """B-2194: a put sold on a rise, a call on a fall, with or without a bought wing."""
    q = v.split("_")
    wing = int(q.pop()[1:]) if q[-1][0] == "w" else 0
    otm = int(q.pop()[3:])
    if q[0].startswith("gap"):
        evs = [ev for ev, _o in _gap_events(D, n, f"{q[0][3:]}_{q[1]}_w_otm0", tf)]
    else:
        evs = D.trig(n, tf, q[0], (int(q[2][1:-2]), int(q[2][-2:]))) if B.gate_iv(q[1], D.day, D.rv(n)) else ()
    sl, tg = p.split("_")
    sl, tg = int(sl[2:]) / 100, None if tg == "close" else int(tg[2:]) / 100
    for _d, side, e, _path in evs:
        t, c0, m = D.tape[n], D.rows(n, tf)[e][4], D.end(n, tf, e)
        legs = Z.legs_of(n, c0, side, otm, wing)
        got = [t.entry(k, r, m) for k, r, _q in legs]
        if not all(got):
            D.lost[f"{n} seller: no quote"] += 1
            continue
        m0, p0 = max(g[0] for g in got), [g[1] for g in got]
        value = lambda px: -sum(q * x for (_k, _r, q), x in zip(legs, px))  # noqa: E731
        credit = value(p0)
        if credit <= .5 or (wing and credit >= wing * G.STEP[n]):
            D.lost[f"{n} seller: no usable credit"] += 1
            continue
        p1, m1, why = p0, m0, "close"
        for m1 in [x for x in t.mins if m0 < x <= hm(G.SQ)] or [m0]:
            p1 = [t.price(k, r, m1) for k, r, _q in legs]
            if value(p1) >= credit * (1 + sl) or (tg and value(p1) <= credit * (1 - tg)):
                why = "stop" if value(p1) >= credit * (1 + sl) else "target"
                break
        D.rec(tag, "sold " + t.label(*legs[0][:2]) + (f" / bought {legs[1][0]:.0f}" if wing else ""), -1, m0, m1, credit, credit * (1 + sl),
              100 * Z.net_of(n, c0, legs, p0, p1, credit, value(p1), wing), why)


RUN = {"ivrv_gamma": f_ivrv_gamma, "trend_debit": f_trend_debit, "idxgap_v6x": f_idxgap_v6x, "idxgap_opt": f_idxgap_opt,
       "expiry_condor": f_expiry_condor, "fut_vixdiv": f_future, "fut_hedge_iv": f_future, "gtt_opt": f_gtt_opt, "sold_opt": f_sold, "credit_spread": f_sold}


def day_trades(day, tags, folder, next_session):
    """(trades, what was left out) of one day. Raises when the day has no tape or no index candles."""
    use_store(day)
    D = Day(day, folder, next_session)
    if not D.tape:
        raise FileNotFoundError(f"no minute tape of {day}")
    for n in D.tape:
        if not any(r[0].date() == day for r in D.rows(n, "5m")):
            raise ValueError(f"no {n} candles of {day} in the store")
    for tag in sorted(tags):
        if not has_stop(tag):
            raise ValueError(f"{tag}: a rule without a stop")
        fam, v, _d, tf, p = re.sub(r"__v\d+$", "", tag).split("__")
        for n in D.tape:
            RUN[fam](D, tag, n, v, tf, p)
    return D.out, dict(D.lost)


def view6_sold(day, folder, ledger, trail_of):
    """The seller twin of every View 6 paper trade of the day (B-2191 / B-2194), tag "<tag>__sold": the opposite option of the same strike and
    expiry is sold when the bought one goes in and bought back when that one goes out, with a stop from entry that trails by the
    variant's own width (what the real seller side does). Return on 15% of the index value (an estimate of the margin)."""
    tape, out, lost = tapes(day, folder, ALL_NAMES), [], collections.Counter()
    ist = lambda ts: (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=ts, minutes=330))  # noqa: E731
    up = lambda x: hm(x) + (x.second + x.microsecond > 0)  # noqa: E731 - the first minute mark after the moment
    for r in ledger:
        if r["day"] != f"{day:%Y-%m-%d}" or r["status"] != "closed" or r["close_reason"] == "stale_quote_exit":
            continue
        n, k, cp, _exp = r["contract"].split()
        t, k, right, trail = tape.get(n), float(k), "put" if cp == "CE" else "call", trail_of.get(r["tag"])
        got = t and trail and r["contract"].endswith(f"{t.exp:%d-%b-%Y}") and t.entry(k, right, up(ist(r["opened_ts"])))
        if not got:
            lost["seller twin: no quote or no stop width"] += 1
            continue
        m0, p0 = got
        px, low, m1, why = p0, p0, m0, "bought twin closed"
        for m1 in [x for x in t.mins if m0 < x <= up(ist(r["close_ts"]))] or [m0]:
            px = t.price(k, right, m1)
            if px >= low * (1 + trail):
                why = "stop"
                break
            low = min(low, px)
        lot = LOTS[n]
        net = ((p0 - px) - max(G.HALF * p0, .25) - max(G.HALF * px, .25)) - FH.round_trip_cost("opt", px * lot, p0 * lot) / lot
        d = f"{day:%Y-%m-%d}"
        out.append((r["tag"] + "__sold", {"s": "sold " + t.label(k, right), "sd": d, "e": d, "ep": round(p0, 2), "d": -1, "st": round(p0 * (1 + trail), 2), "x": d,
                                          "n": round(100 * net / (Z.MARGIN * t.spot_at(m0)), 4), "r": why, "t": f"{m0 // 60:02d}:{m0 % 60:02d}-{m1 // 60:02d}:{m1 % 60:02d}"}))
    return out, dict(lost)


# ------------------------------------------------------------------ the day files (one per trading day, kept in the data release)
FILE = "fno_paper_{day}.json.gz"


def fetch_tape(day, folder, repo):
    """The tape files of one day from the main branch, where the bot commits them."""
    import subprocess
    import urllib.request
    out = subprocess.run(["gh", "api", f"repos/{repo}/contents/docs/fno_tape?ref=main", "--jq", ".[] | [.name, .download_url] | @tsv"],
                         check=True, capture_output=True, text=True, timeout=120).stdout
    for name, url in (ln.split("\t") for ln in out.splitlines() if ln.startswith(f"{day:%Y-%m-%d}_")):
        with urllib.request.urlopen(url, timeout=120) as r, open(os.path.join(folder, name), "wb") as f:
            f.write(r.read())


LEDGER = "docs/tables/fno_momo_paper_trades.json"   # View 6 paper trades, pushed to main by the bot


def read_ledger(folder, repo=None):
    import urllib.request
    path = os.path.join(folder, "view6_ledger.json")
    if not os.path.exists(path) and repo:
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{repo}/main/{LEDGER}", timeout=300) as r, open(path, "wb") as f:
            f.write(r.read())
    if not os.path.exists(path):
        raise FileNotFoundError("no View 6 ledger")
    with open(path) as f:
        return json.load(f)["rows"]


def one_day(day, tags, folder, next_session, store=None, trail_of=None):
    """The day's trades from the release if they were worked out before (an old day never changes), else from its tape."""
    name = FILE.format(day=f"{day:%Y-%m-%d}")
    path = os.path.join(folder, name)
    if os.path.exists(path) or (store and store.get(name, path)):
        with gzip.open(path, "rt") as f:
            return json.load(f)
    if store:
        fetch_tape(day, folder, store.repo)
    trades, lost = day_trades(day, tags, folder, next_session)
    if trail_of:
        sold, lost2 = view6_sold(day, folder, read_ledger(folder, store and store.repo), trail_of)
        trades, lost = trades + sold, {**lost, **lost2}
    got = {"day": f"{day:%Y-%m-%d}", "trades": trades, "left_out": lost}
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:
        f.write(json.dumps(got, separators=(",", ":")).encode())
    if store:
        store.put(path, name)
    return got
