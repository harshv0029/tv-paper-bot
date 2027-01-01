"""B-2190: the nightly paper book of the rules whose backtested PFnet is above 1 and that no engine of the bot trades (PAPER ONLY): daily and
weekly share rules, and the option, multi-leg and future rules (scripts/fno_paper_book.py for the ones in and out on the same day).

Every rule runs through its own test harness (the code that gave its PFnet): same entry, same stop, same exits. Only signals from
START on count, on the bot's own stock list (main.NSE_FULL_UNIVERSE) at split-adjusted store prices. The harnesses check the stop
before the target inside a candle and fill a gap at the open. Tomorrow's session is one flat candle at the last close, so a signal of
the last day shows up as an order for the next open; a trade still running there is open. Nothing is kept between nights: the same
day's candles always give the same file (share_paper.py reads it).

Adapters: `@adapter(name)` functions get (Ctx, wanted tags) and call ctx.rec() per trade. docs/share_paper_tags.json names the
adapter of every tag. Usage: python3 scripts/share_paper_book.py --out FILE [--only a,b] [--shard k/n] [--start D] [--day D]"""
import argparse
import collections
import datetime as dt
import gzip
import itertools
import json
import os
import re
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
TAGS_FILE = os.path.join(ROOT, "docs", "share_paper_tags.json")
START = "2026-12-24"            # first signal day that counts
PAD = 140                       # flat candles after the last real one: some harnesses drop a trade whose full hold is not there
COLS = ["Open", "High", "Low", "Close", "Volume"]
FAST = {"4h": ((9, 15), (12, 15)), "4h4": ((9, 15), (13, 15)), "1h": tuple((h, 15) for h in range(9, 16)),   # candle starts of a session
        "15m": tuple(divmod(m, 60) for m in range(555, 930, 15)), "5m": tuple(divmod(m, 60) for m in range(555, 930, 5))}
FAST_WARM = {"4h": 320, "1h": 110, "15m": 40, "5m": 20}   # days of candles before START: the longest look-back is 312 candles
FAST_PAD = {"5m": 400, "15m": 200}
ADAPTERS = {}
_RUN = None


def adapter(name):
    def deco(fn):
        ADAPTERS[name] = fn
        return fn
    return deco


def squash(tag):
    """A tag without the parts that only say how it was measured (run id, version), so a harness's own name finds the registered one."""
    return re.sub(r"_rn\d+(?=_|$)", "", re.sub(r"__v\d+$", "", tag))


class Frame:
    """One stock: real candles + PAD flat ones. n = real candles, first = first bar whose close may give a signal."""

    def __init__(self, sym, df, start, tf):
        self.sym, self.n, self.tf = sym, len(df), tf
        self.first = int(df.index.searchsorted(pd.Timestamp(start, tz=df.index.tz)))
        last = df.index[-1]
        if tf in FAST:
            days = pd.bdate_range(last.normalize() + pd.Timedelta(days=1), periods=FAST_PAD.get(tf, PAD) // len(FAST[tf]) + 1)
            extra = pd.DatetimeIndex([d + pd.Timedelta(hours=h, minutes=k) for d in days for h, k in FAST[tf]])
        else:
            extra = pd.bdate_range(last + pd.Timedelta(days=1), periods=PAD) if tf == "1d" else pd.date_range(last + pd.Timedelta(days=7), periods=PAD, freq="7D")
        c, v = float(df["Close"].iloc[-1]), float(df["Volume"].iloc[-20:].mean())
        self.real = df
        self.df = pd.concat([df, pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": v}, index=extra)])
        self.o, self.h, self.l, self.c, self.v = (self.df[x].to_numpy(float) for x in COLS)

    def mask(self, sig):
        """Signals of the counted days only: from START to the last real candle."""
        s = np.array(sig, bool, copy=True)
        s[:self.first] = False
        s[self.n:] = False
        return s


class Ctx:
    def __init__(self, m, day, start, bars, nifty, vix, live):
        self.m, self.day, self.start, self.bars, self.live = m, pd.Timestamp(day), start, bars, live
        self.nifty, self.vix = nifty, vix
        self.cost = m.ROUND_TRIP_COST_PCT / 100.0
        self.trades, self.errors = collections.defaultdict(list), collections.Counter()
        self._fr, self._rs, self._weekly, self._fast = {}, {}, {}, {}

    def weekly(self, sym):
        """Monday-labelled weeks as in the tests; the running week is left out until its last session is in."""
        if sym not in self._weekly:
            d = self.bars[sym]
            wk = d.index.normalize() - pd.to_timedelta(d.index.dayofweek, unit="D")
            w = d.groupby(wk).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            nxt = self.next_session()
            if (nxt - pd.Timedelta(days=nxt.dayofweek)) <= w.index[-1]:
                w = w.iloc[:-1]
            self._weekly[sym] = w
        return self._weekly[sym]

    def next_session(self):
        d = self.day + pd.Timedelta(days=1)
        while not self.m._nse_regular_trading_day(d.date()):
            d += pd.Timedelta(days=1)
        return d

    def fast(self, tf):
        """{stock: candles} of the live list, today's session included; two kinds of 4h candle, as the tests have them:
        "4h" is cut at 12:15 (books, store_replay), "4h4" at 13:15 (all others)."""
        if tf not in self._fast:
            import book789_main_replay_job as J
            if tf == "4h":
                self._fast[tf] = {s: J.to_4h(d) for s, d in self.fast("1h").items()}
            elif tf == "4h4":
                from resample_4h import resample_1h_to_4h
                self._fast[tf] = {s: resample_1h_to_4h(d) for s, d in self.fast("1h").items()}
            else:
                import market_history as mh
                since = pd.Timestamp(self.start) - pd.Timedelta(days=FAST_WARM["4h" if tf == "1h" else tf])
                d = mh.load(tf, [*self.live, "^NSEI", "^INDIAVIX"], f"{since:%Y-%m-%d}", f"{self.day:%Y-%m-%d}")
                d = d.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
                got = {s: g.set_index("ts").sort_index()[COLS].dropna() for s, g in d.groupby("sym")}
                fresh = sum(len(g) > 0 and g.index[-1].tz_localize(None) >= self.day for g in got.values())
                if fresh < 0.8 * len(self.live):   # its rules fail by name in the file, the others go on
                    raise ValueError(f"only {fresh} of {len(self.live)} stocks have {tf} candles of {self.day:%Y-%m-%d}")
                self._fast[tf] = got
        return self._fast[tf]

    def raw(self, sym, tf):
        return self.bars[sym] if tf == "1d" else self.fast(tf).get(sym) if tf in FAST else self.weekly(sym)

    def frames(self, tf="1d", clean=None, min_bars=160, syms=None):
        """{symbol: Frame} of the bot's list. clean = the harness's own bad-candle filter."""
        key = (tf, clean, min_bars)
        if key not in self._fr:
            out = {}
            for s in self.live:
                if s not in self.bars:
                    continue
                df = self.raw(s, tf)
                if tf == "1h" and df is not None:   # loaded for the 4h candles further back than 1h rules look
                    df = df[df.index >= pd.Timestamp(self.start, tz=df.index.tz) - pd.Timedelta(days=FAST_WARM["1h"])]
                if df is None or (tf in FAST and (not len(df) or df.index[-1].tz_localize(None) < self.day)):
                    continue
                df = clean(df) if clean else df
                if len(df) >= min_bars and (tf in FAST or df.index[-1] >= self.day - pd.Timedelta(days=8 if tf == "1w" else 0)):
                    out[s] = Frame(s, df, self.start if tf != "1w" else pd.Timestamp(self.start) - pd.Timedelta(days=6), tf)
            self._fr[key] = out
        fr = self._fr[key]
        return fr if syms is None else {s: fr[s] for s in syms if s in fr}

    def rs(self, tf, lb, within=None):
        """12-month return rank (1 to 99) over the whole market, or inside a list."""
        key = (tf, lb, within)
        if key not in self._rs:
            names = [s for s in self.bars if within is None or s in set(within)]
            closes = pd.DataFrame({s: self.raw(s, tf)["Close"] for s in names})
            ret = closes / closes.shift(lb) - 1
            self._rs[key] = ret.rank(axis=1, pct=True) * 98 + 1
        return self._rs[key]

    def session_no(self, d):
        """Position of a day in the store's calendar since 2016: rules that act every fifth session count from there."""
        if not hasattr(self, "_cal"):
            self._cal = {x: n for n, x in enumerate(self.nifty.index[self.nifty.index >= "2016-01-01"])}
        return self._cal.get(pd.Timestamp(d), 1)

    def index_close(self, tf):
        if tf == "1d":
            return self.nifty
        wk = self.nifty.index.normalize() - pd.to_timedelta(self.nifty.index.dayofweek, unit="D")
        return self.nifty.groupby(wk).last()

    @staticmethod
    def m_atr(f):
        import unwired_rules as U
        return U.atr14(f.h, f.l, f.c)

    def rec(self, tag, f, e, x, gross, reason, stop, base=None):
        """A trade of `tag` on frame f from bar e to bar x. gross = return as the harness gives it, direction included."""
        if e > f.n or e < f.first:
            return
        if stop is None or not np.isfinite(stop):  # user 2026-12-23: "SL is must have"
            raise ValueError(f"{tag}: a trade without a stop")
        idx = f.df.index
        side = -1 if "__short__" in tag else 1
        entry = float(f.o[e])
        if base:  # the harness fills at the signal's close; here it goes in at the next open
            gross = side * (base * (1 + side * gross) / entry - 1)
        fast = f.tf in FAST
        # with the time on fast candles; an entry on the session's first candle keeps the bare date: it goes in at the open
        when = lambda t, opens=False: f"{t:%Y-%m-%d}" if not fast or (opens and (t.hour, t.minute) == (9, 15)) else f"{t:%Y-%m-%d %H:%M}"  # noqa: E731
        row = {"s": f.sym, "sd": when(idx[e - 1]), "e": when(idx[e], True), "ep": round(entry, 2), "d": side}
        row["st"] = round(float(stop), 2)
        if e < f.n and x < f.n:
            row.update(x=when(idx[x]), g=round(float(gross) * 100, 3), r=str(reason)[:24])
        elif e < f.n:
            row["g"] = round((float(f.c[f.n - 1]) / entry - 1) * 100 * side, 3)
        else:
            row["new"] = 1  # goes in at the next open
        self.trades[tag].append(row)


def by_tf(want, cut="4h4"):
    """(candle size in the tag, candle size of ctx.frames, tags)."""
    for tf in sorted({t.split("__")[3] for t in want}):
        yield tf, cut if tf == "4h" else tf, {t for t in want if t.split("__")[3] == tf}


def index_by(want):
    return {squash(t): t for t in want}


# ------------------------------------------------------------------ O'Neil
def _oneil_setup(ctx, tf, rsn=False, rs_mod=None):
    import oneil_research as orx
    cfg = orx.CFG[tf]
    rs = ctx.rs(tf, cfg["rs_lb"], tuple(sorted(ctx.m.SWING_WATCHLIST)) if rsn else None)
    return orx, cfg, ctx.frames(tf, orx.clean_bars, cfg["min_bars"]), rs


def _entries(sig, o, atr, rows, hold_at):
    """Entry bar of each row of a harness that returns trades without it: same skip rules, same one-position rule."""
    out, nxt, k = [], 0, 0
    for t in np.flatnonzero(sig):
        if k == len(rows):
            break
        if t < nxt or t + 1 >= len(o) or np.isnan(atr[t]) or atr[t] <= 0 or not o[t + 1]:
            continue
        out.append(t + 1)
        nxt = t + 1 + hold_at(rows[k])
        k += 1
    assert k == len(rows), "entry bars not recovered"
    return out


@adapter("oneil_research")
def a_oneil_research(ctx, want):
    by = index_by(want)
    for tf in {t.split("__")[3] for t in want}:
        orx, cfg, frames, rs_all = _oneil_setup(ctx, tf)
        cells = [(fam, var, d, ch, rsf, hold, mode, val) for exits in orx.EXIT_SETS.values() for mode, val in exits if mode != "avg" for hold in cfg["holds"]
                 for fam, var, d, ch, rsf in _ONEIL_KEYS(orx)]
        todo = collections.defaultdict(dict)
        for fam, var, d, ch, rsf, hold, mode, val in cells:
            mh = orx.MH_BARS[tf] if mode == "tgtmh" else 0
            if mode == "tgtmh" and hold <= mh:
                continue
            tag = by.get(squash(orx.tag_for(fam, var, d, tf, ch, rsf, mode, val, hold, mh)))
            if tag:
                todo[fam, var, d, ch, rsf][tag] = (hold, mode, val, mh)
        for f in frames.values():
            atr = orx.atr_arr(f.h, f.l, f.c)
            sigs = orx.entry_signals(f.o, f.h, f.l, f.c, f.v, rs_all[f.sym].reindex(f.df.index).to_numpy(float), cfg)
            for key, some in todo.items():
                sg = f.mask(sigs[key])
                if not sg.any():
                    continue
                side = 1 if key[2] == "long" else -1
                for tag, (hold, mode, val, mh) in some.items():
                    rows = orx.simulate(sg, f.o, f.h, f.l, f.c, atr, hold, mode, val, side, ctx.cost, cfg["swing"], mh)
                    for e, r in zip(_entries(sg, f.o, atr, rows, lambda r: r[2]), rows):
                        sp = val if mode == "pct" else orx.tgt_params(mode, val)[0] if mode in ("tgt", "tgtmh") else None
                        stop = f.o[e] * (1 - side * sp / 100) if sp else f.o[e] - side * val * atr[e - 1]
                        ctx.rec(tag, f, e, e + r[2] - 1, r[1], r[3], stop)


def _ONEIL_KEYS(orx):
    pats = ("oneil_cup_handle", "oneil_cup_nohandle", "oneil_saucer", "oneil_double_bottom")
    for d in ("long", "short"):
        for ch in orx.CHASES:
            for rsf in ("none", "80", "qual1"):
                for fam in ("oneil_pivot", "oneil_flatbase") + pats:
                    if rsf != "qual1" or fam == "oneil_cup_handle":
                        yield fam, "breakout", d, ch, rsf
        for rsf in ("none", "80"):
            yield "oneil_newhigh", "first", d, None, rsf
        yield "oneil_rsscreen", "top", d, None, "90" if d == "long" else "20"


@adapter("oneil_replay")
def a_oneil_replay(ctx, want):
    import oneil_replay as R
    for tf in {t.split("__")[3] for t in want}:
        specs = [(t, R.parse_tag(re.sub(r"_srcmain|_rsn200", "", t)), "rsn200" in t) for t in want if t.split("__")[3] == tf]
        for rsn in {x[2] for x in specs}:
            orx, cfg, frames, rs_all = _oneil_setup(ctx, tf, rsn)
            for f in frames.values():
                if f.sym not in rs_all:
                    continue
                rs, atr = rs_all[f.sym], ctx.m.oneil_atr14(f.h, f.l, f.c)
                arr = {}
                for tag, sp, q in specs:
                    if q != rsn:
                        continue
                    key = (sp["family"], sp["dir"], sp["chase"], sp["rs"])
                    if key not in arr:
                        arr[key] = _oneil_signal(ctx, R, sp, f, rs, arr)
                    sg = arr[key]
                    if not sg.any():
                        continue
                    for r in _oneil_walk(ctx, R, sp, f, sg, atr, cfg):
                        ctx.rec(tag, f, *r)


def _oneil_signal(ctx, R, sp, f, rs, cache):
    r = rs.reindex(f.df.index).to_numpy(float)
    if sp["family"] in R.PATTERN_FAMILIES:
        sig = R._pattern_sig(sp, f.o, f.h, f.l, f.c, f.v, r, True, cache.setdefault("pat", {}))
        return f.mask(sig)
    thr = None if sp["rs"] in ("none", "") else sp["rs"]
    s = np.zeros(len(f.c), bool)
    for t in range(max(f.first, 1), f.n):
        s[t] = bool(ctx.m.oneil_signal_at(sp["family"], sp["dir"], sp["tf"], t, f.o, f.h, f.l, f.c, f.v, r, sp["chase"], thr))
    return s


def _oneil_walk(ctx, R, sp, f, sg, atr, cfg):
    """oneil_replay.replay_symbol(use_main=True) for one spec, from the signal bars already known."""
    m, d, side, nxt = ctx.m, sp["dir"], 1 if sp["dir"] == "long" else -1, 0
    mode, val = sp["mode"], sp["val"]
    for t in np.flatnonzero(sg):
        if t < nxt or np.isnan(atr[t]) or atr[t] <= 0 or not f.o[t + 1]:
            continue
        e, ent = t + 1, f.o[t + 1]
        last = e + sp["hold"] - 1
        stop = init = m.oneil_stop_price(ent, atr[t], d, "atr" if mode == "trl" else mode, val)
        target = ent * (1 + side * val / 100.0) if mode == "tgt" else None
        px, x, why = f.c[last], last, "timeout"
        for j in range(e, last + 1):
            if mode == "trl":
                stop = m.oneil_trail_stop(d, f.h, f.l, e, j, cfg["swing"], stop)
            hit = m.oneil_exit_bar(d, f.o[j], f.h[j], f.l[j], f.c[j], j, last, stop, init, target)
            if hit is not None and hit[0] != "timeout":
                px, x, why = hit[1], j, hit[0]
                break
        yield e, x, (px / ent - 1) * side, why, init
        nxt = x + 1


@adapter("oneil_nonoverlap")
def a_oneil_nonoverlap(ctx, want):
    import oneil_nonoverlap as N
    import swing_bandcap as bc
    ox, by = N.ox, index_by(want)
    for tf in {t.split("__")[3] for t in want}:
        for rsn in ("", "200"):
            some = {t for t in want if t.split("__")[3] == tf and ("rsn200" in t) == bool(rsn)}
            if not some:
                continue
            orx, cfg, frames, rs_all = _oneil_setup(ctx, tf, bool(rsn))
            ex, idx = ox.EX[tf], ctx.index_close(tf)
            modes = N.band_modes("trail") if any("rsbandfloor" in t for t in some) else ["off"]
            todo = []
            for name in N.CELL_SETS:
                for spec in N.CELL_SETS[name]:
                    tag0, hold = N.cell_tag(spec, tf, spec[1], ex, cfg["holds"], rsn)
                    for md in modes if spec[0] == "mainentry" else ["off"]:
                        tag = by.get(squash(N.no.nonovl_tag(bc.band_tag(tag0, md))))
                        if tag in some:
                            todo.append((tag, spec, hold, md))
            for f in frames.values():
                if f.sym not in rs_all:
                    continue
                rs, ix = rs_all[f.sym].reindex(f.df.index).to_numpy(float), idx.reindex(f.df.index).ffill().to_numpy(float)
                ms, bull = {}, {}
                matr, atr = ctx.m.oneil_atr14(f.h, f.l, f.c), orx.atr_arr(f.h, f.l, f.c)
                for tag, spec, hold, md in todo:
                    d = spec[1]
                    side = 1 if d == "long" else -1
                    if spec[0] == "mainentry":
                        if d not in ms:
                            ms[d] = ctx.m.oneil_ext_signals(d, tf, f.o, f.h, f.l, f.c, f.v, ix, rs)
                        sg = ms[d].get(N.resolve_key(spec[2], d))
                        if sg is None:
                            continue
                        sg = f.mask(sg)
                        if sg.any():
                            for r in N.nonovl_trades_main(sg, f.o, f.h, f.l, f.c, matr, hold, spec[4], side, ctx.cost, md)[0]:
                                ctx.rec(tag, f, r["entry_i"], r["exit_i"], r["gross"], r["reason"], f.o[r["entry_i"]] - side * spec[4] * matr[r["entry_i"] - 1])
                        continue
                    if d not in bull:
                        bull[d] = ox.bull_signals(*((f.o, f.h, f.l, f.c) if d == "long" else ox.mirror(f.o, f.h, f.l, f.c, ix, rs)[:4]), f.v,
                                                  *((ix, rs) if d == "long" else ox.mirror(f.o, f.h, f.l, f.c, ix, rs)[4:]), cfg, ex)
                    E, brk, F, _X = bull[d]
                    mode, val, stopm = "base", 0, 3.0
                    if spec[0] == "filter":
                        sg = brk & F[spec[2]] if spec[2] in F else None
                    elif spec[0] == "entry":
                        sg, stopm = E.get(spec[2]), spec[4]
                    else:
                        sg, mode, val = brk, spec[2], ex["six"]
                    if sg is None:
                        continue
                    sg = f.mask(sg)
                    if sg.any():
                        for r in N.nonovl_trades(sg, f.o, f.h, f.l, f.c, f.v, atr, hold, stopm, mode, val, None, side, ctx.cost, ex)[0]:
                            ctx.rec(tag, f, r["entry_i"], r["exit_i"], r["gross"], r["reason"], f.o[r["entry_i"]] - side * stopm * atr[r["entry_i"] - 1])


@adapter("oneil_ext")
def a_oneil_ext(ctx, want):
    import oneil_ext_research as ox
    by = index_by(want)
    for tf in {t.split("__")[3] for t in want}:
        orx, cfg, frames, rs_all = _oneil_setup(ctx, tf)
        ex, idx, holds = ox.EX[tf], ctx.index_close(tf), cfg["holds"]
        for f in frames.values():
            rs, ix = rs_all[f.sym].reindex(f.df.index).to_numpy(float), idx.reindex(f.df.index).ffill().to_numpy(float)
            atr = orx.atr_arr(f.h, f.l, f.c)
            for d, side in (("long", 1), ("short", -1)):
                if not any(f"__{d}__" in t and f"__{tf}__" in t for t in want):
                    continue
                a = (f.o, f.h, f.l, f.c, ix, rs) if d == "long" else ox.mirror(f.o, f.h, f.l, f.c, ix, rs)
                E, brk, F, X = ox.bull_signals(*a[:4], f.v, *a[4:], cfg, ex)

                def go(tag, sg, hold, sm, mode="base", val=0, arr=None):
                    tag = by.get(squash(tag))
                    if tag is None or not sg.any():
                        return
                    rows = ox.simulate_x(sg, f.o, f.h, f.l, f.c, f.v, atr, hold, sm, mode, val, arr, side, ctx.cost, ex)
                    for e, r in zip(_entries(sg, f.o, atr, rows, lambda r: r[2]), rows):
                        ctx.rec(tag, f, e, e + r[2] - 1, r[1], r[3], f.o[e] * (1 - side * 0.10) if mode == "sc" else f.o[e] - side * sm * atr[e - 1])
                for (fam, var, pk), sg in E.items():
                    sg = f.mask(sg)
                    if sg.any():
                        for hold in holds:
                            for sm in ox.STOPS:
                                go(ox.ptag(fam, var, d, tf, {"h": hold, "atr": sm, **({} if pk == "na" else {"p": pk})}), sg, hold, sm)
                brk = f.mask(brk)
                if not brk.any():
                    continue
                for pam in (2.0, 3.0):
                    bt = ox.ptag("oneil_pivot", "breakout", d, tf, {"h": holds[1], "atr": pam, "chase": 10})
                    for (ffam, fvar, fpk), fm in F.items():
                        go(ox.combo(bt, ox.ptag(ffam, fvar, d, tf, {} if fpk == "na" else {"p": fpk})), brk & fm, holds[1], pam)
                    for mode, val in ox.EXIT_MODES:
                        hold = ex[mode] + 5 if mode in ("dull", "six") else holds[-1]
                        key = None if mode in ("base", "sc", "belock", "ddpk", "giveback", "climaxvol", "exhaust", "dull", "six", "noearly") else ox._exit_key(mode, val)
                        if key is not None and X.get(key) is None:
                            continue
                        go(ox.ptag("oneil_pivot", "exit", d, tf, {"h": hold, "atr": pam, "chase": 10, "xm": mode + (str(int(val)) if val else "")}), brk, hold, pam, mode,
                           ex[mode] if mode in ("dull", "six") else val, X.get(key) if key is not None else None)


# ------------------------------------------------------------------ candle patterns and pairs of them
@adapter("pattern_lab")
def a_pattern_lab(ctx, want):
    import combo_lab as C
    os.environ.setdefault("UNI", "n200")
    import pattern_lab as P
    P.UNI = "n200"
    for tf, bars, some in by_tf(want):
        _pattern_lab_tf(ctx, P, C, some, tf, bars)


def _pattern_signals(P, f):
    """Fast candles need the calendar, band and base rules only."""
    if f.tf not in FAST:
        return P.all_signals(f.df)
    x, out = (f.o, f.h, f.l, f.c, f.v), {}
    for fn in (P.r_calendar, P.r_lunar):
        out.update(fn(*x, idx=f.df.index))
    for fn in (P.r_ma_systems, P.r_bands, P.r_bases) if f.tf == "1h" else ():
        out.update(fn(*x))
    return out


def _pattern_lab_tf(ctx, P, C, want, tf, bars):
    specs = []
    for t in want:
        fam, var, d, _tf, par = t.split("__")[:5]
        k = re.search(r"atr(\d+(?:d\d+)?)_h(\d+)", par)
        if k:
            specs.append((t, fam, var, d, float(k[1].replace("d", ".")), int(k[2])))
    for f in ctx.frames(bars, P.clean_bars, 200).values():
        atr = P.atr_arr(f.h, f.l, f.c)
        sigs = {a.replace("__", "_"): v for a, v in _pattern_signals(P, f).items()}
        near = {}
        for t, fam, var, d, k, hold in specs:
            i, side = (0, 1) if d == "long" else (1, -1)
            if fam == "combo":
                a, b = _pair(var, sigs)
                if a is None:
                    continue
                ctx.seen.add(t)
                if (b, i) not in near:
                    near[b, i] = C.near(np.asarray(sigs[b][i], bool))
                sg = np.asarray(sigs[a][i], bool) & near[b, i]
            else:
                rule = fam if var == "base" else f"{fam}_{var.replace('fade_full', 'fade')}" if fam == "starc" else f"{fam}_{var}"
                if rule not in sigs:
                    continue
                ctx.seen.add(t)
                sg = np.asarray(sigs[rule][i], bool)
            sg = f.mask(sg)
            if not sg.any():
                continue
            if "_fl1515__" in t:
                import intraday_flatten_rerun as F
                _cut, late, end = F.flatten_masks(f.df.index, tf)
                r, _g, hd, _w = F.simulate_flat(sg, f.o, f.h, f.l, f.c, atr, hold, k, 0.0, side, late, end)
                sg = sg & ~late
            else:
                r, hd = P.simulate(sg, f.o, f.h, f.l, f.c, atr, hold, k, 0.0, side)
            for e, g, n in zip(_entries(sg, f.o, atr, hd, lambda x: x), r, hd):
                ctx.rec(t, f, e, e + n - 1, g, "stop" if n < hold else "timeout", f.o[e] - side * k * atr[e - 1])


def _pair(var, sigs):
    for cut in [m.start() for m in re.finditer("_x_", var)]:
        a, b = var[:cut], var[cut + 3:]
        if a in sigs and b in sigs:
            return a, b
    return None, None


# ------------------------------------------------------------------ Elder harnesses that share simulate()
def _er_family(ctx, want, mod, families, simulate, specs=None, tagfam=None):
    for tf, bars, some in by_tf(want):
        _er_family_tf(ctx, some, mod, families, simulate, specs, tagfam, tf, bars)


def _er_family_tf(ctx, want, mod, families, simulate, specs, tagfam, tf, bars):
    # _rr1 = "run again" in the tag, __nonovl = one trade at a time: the rule is the one without it
    er, by = __import__("elder_indicators_research"), {squash(re.sub(r"_rr1(?=_)|__nonovl", "", t)): t for t in want}
    if len(by) != len(want):
        raise KeyError(f"{len(want) - len(by)} rules are listed twice")
    todo = []
    for fam in families:
        for spec in (specs or mod.variant_specs)(fam):
            var, params, fn, opt = (*spec, None)[:4]
            for d in ("long", "short"):
                for am in er.ATR_MULTS:
                    t = by.get(squash(er.make_tag((tagfam or {}).get(fam, fam), var, d, tf, {**params, "atr": am})))
                    if t:
                        ctx.seen.add(t)
                        todo.append((fn, d, am, opt, t))
    groups = collections.defaultdict(list)
    for fn, d, am, opt, t in todo:
        groups[id(fn)].append((fn, d, am, opt, t))
    for f in ctx.frames(bars, None, 160).values() if todo else ():
        for some in groups.values():
            try:
                sig = some[0][0](f.df)
            except Exception as ex:  # noqa: BLE001 - the harness skips such a rule for this stock too
                ctx.errors[f"{mod.__name__}: {str(ex)[:60]}"] += 1
                continue
            for _fn, d, am, opt, t in some:
                sg = f.mask(sig[d])
                if sg.any():
                    side = 1 if d == "long" else -1
                    for e, x, ret, why, px in simulate(f, {**sig, d: sg}, d, am, opt):
                        ctx.rec(t, f, e, x, ret, why, px - side * am * _atr(er, f)[e - 1])


def _atr(er, f):
    if not hasattr(f, "er_atr"):
        f.er_atr = er.atr(f.df).to_numpy()
    return f.er_atr


def _er_sim(f, sig, d, am, opt):
    import elder_indicators_research as er
    for r in er.simulate(f.df, sig, d, am, opt, cost=0.0):
        yield r["s"] + 1, r["s"] + r["hold"], r["ret"], r["reason"], f.o[r["s"] + 1]


def _eb3_sim(f, sig, d, am, _opt):
    import elder_batch3_research as E3
    for r in E3.sim2(f.df, sig[d], d, am, sig["stop_" + d], sig["tgt_" + d], sig["exit_" + d], cost=0.0):
        yield r["entry_i"], r["entry_i"] + r["hold"] - 1, r["ret"], r["reason"], f.o[r["entry_i"]]


def _tm_sim(f, sig, d, am, opt):
    import douglas_trade_mgmt_research as D
    for r in D.sim_r(f.df, sig, d, am, opt, cost=0.0):
        yield r["i0"], r["i1"], r["ret"], r["reason"], f.o[r["i0"]]


@adapter("elder")
def a_elder(ctx, want):
    """The six harnesses built on elder_indicators_research."""
    import elder_indicators_research as er
    import elder_indicators_research_ext as x2
    import elder_macd_dirgap_research as gapx
    import elder_patterns_research as pat
    import elder_trend_context_research as ctxr
    import macd_divergence_research as mdv
    for mod in (er, x2, gapx, pat, ctxr):
        _er_family(ctx, want, mod, mod.FAMILIES, _er_sim)
    _er_family(ctx, want, mdv, ("macddiv",), _er_sim, lambda _f: [(*(s[1:] if len(s) == 5 else s),) for s in mdv.variant_specs()])


@adapter("elder_batch3")
def a_elder_batch3(ctx, want):
    import elder_batch3_research as E3
    _er_family(ctx, want, E3, ("osc", "struct", "chan"), _eb3_sim, lambda fam: E3.variant_specs(fam, "1d"))


@adapter("trade_mgmt")
def a_trade_mgmt(ctx, want):
    import douglas_trade_mgmt_research as D
    _er_family(ctx, want, D, D.FAMILIES, _tm_sim, None, D.TAGFAM)


@adapter("elder_inval")
def a_elder_inval(ctx, want):
    import elder_invalidation_research as V
    er, by, D = V.er, index_by(want), __import__("douglas_trade_mgmt_research")
    for f in ctx.frames("1d", None, 160).values():
        fl = V.flags(f.df)
        for base, bf in D.BASES.items():
            sig = bf(f.df)
            for d, side in (("long", 1), ("short", -1)):
                sg = f.mask(sig[d])
                if not sg.any():
                    continue
                for var in ("stoponly", "inval_ema", "inval_macd", "inval_ray", "inval_any", "inval_all"):
                    for am in er.ATR_MULTS + (4.0, 6.0):
                        t = by.get(squash(er.make_tag("elderinval", f"{base}_{var}", d, "1d", {"atr": am})))
                        if t is None:
                            continue
                        a = _atr(er, f)
                        rows = V.sim(f.df, {d: sg}, fl, d, am, var, cost=0.0)
                        for e, r in zip(_entries(sg, f.o, a, rows, lambda r: r["hold"] - 1), rows):
                            ctx.rec(t, f, e, e + r["hold"] - 1, r["ret"], r["reason"], f.o[e] - side * am * a[e - 1])


@adapter("swing_min_rr")
def a_swing_min_rr(ctx, want):
    import swing_min_rr_research as W
    er, by = W.er, index_by(want)
    need = {tuple(re.match(r"swingminrr__(.+)_(gatetarget|gate|target|base)__(long|short)", t).group(1, 3)) for t in want}
    for f in ctx.frames("1d", None, 160).values():
        for entry, d in need:
            lo = max(0, f.first - W.WINDOW[entry])
            dfm = f.df.iloc[lo:f.n].copy()
            dfm.insert(0, "Date", dfm.index.astype(str))
            pf = W._prefilter

            def late_only(df, en, di, k=f.first - lo):
                z = np.asarray(pf(df, en, di)).copy()
                z[:k] = False
                return z
            W._prefilter = late_only
            try:
                s = W.signal_bars(dfm.reset_index(drop=True), entry, d, ctx.m)
            finally:
                W._prefilter = pf
            sg = np.zeros(len(f.c), bool)
            sg[lo:f.n] = s
            if not sg.any():
                continue
            side = 1 if d == "long" else -1
            for am in er.ATR_MULTS:
                for suffix, params, opt in W.cells():
                    t = by.get(squash(er.make_tag(W.FAMILY, f"{entry}_{suffix}", d, "1d", {**params, "atr": am})))
                    if t:
                        for r in W.sim(f.df, sg, d, am, opt, cost=0.0)[0]:
                            ctx.rec(t, f, r["e"], r["e"] + r["hold"] - 1, r["ret"], r["reason"], f.o[r["e"]] - side * am * _atr(er, f)[r["e"] - 1])


# ------------------------------------------------------------------ rules that share book789's stops and exits
def _book_walk(ctx, f, pre, tag, d, k, ex, hold, cost=None):
    """cost: round trip in % when the rule was not tested at the shares' 0.8% (futures)."""
    import book789_main_replay_job as J
    side = 1 if d == "long" else -1
    bars = {"Open": f.o, "High": f.h, "Low": f.l, "Close": f.c}
    for e, x, g, why in J.walk(ctx.m, bars, pre, k, side, hold, ex):
        ctx.rec(tag, f, e, x, g if cost is None else g + ctx.cost - cost / 100, why, f.o[e] - side * k * pre["atr"][e - 1])


def _book_params(tag):
    p = tag.split("__")[4]
    m = re.search(r"(?:^|_)atr(\d+d\d+|\d+)", p), re.search(r"_exit([a-z0-9]+)", p), re.search(r"_hold(\d+)", p)
    return float(m[0][1].replace("d", ".")), m[1][1], int(m[2][1])


@adapter("store_replay")
def a_store_replay(ctx, want):
    """Tags with _idx were tested on the indices alone (scripts/store_replay.py --universe index): same rule, other instruments."""
    import store_replay as R
    import unwired_rules as U
    for tf, idx in sorted({(t.split("__")[3], "_idx" in t) for t in want}):
        some = {t: _book_params(t) for t in want if t.split("__")[3] == tf and ("_idx" in t) == idx}
        rules = collections.defaultdict(list)
        for name, fn, hold in R.specs(ctx.m, "unwired", tf, None, "ext"):
            for d in ("long", "short"):
                for t, (k, ex, h) in some.items():
                    if h == hold and f"__{d}__" in t and name(d, k, ex) == t.replace("_idx__", "__"):
                        rules[fn].append((t, d, k, ex, hold))
        lost = set(some) - {c[0] for v in rules.values() for c in v}
        if lost:
            raise KeyError(f"{len(lost)} rules not known to the harness, like {min(lost)}")
        if idx and tf != "1d":
            raise KeyError("index rules are kept for daily candles only")
        for f in (_index_frames(ctx, R.INDICES) if idx else ctx.frames(tf, None, 120 if tf == "1w" else 160)).values():
            nif, vix = (ctx.fast(tf)[s]["Close"] for s in ("^NSEI", "^INDIAVIX")) if tf in FAST else (ctx.nifty, ctx.vix)
            ref = {"events": (), "breadth": _breadth(ctx) if tf == "1d" else None, "bench": R.aligned(nif, f.df.index, tf), "bench_s": nif, "vix": R.aligned(vix, f.df.index, tf)}
            for fn, cells in rules.items():
                pre = fn(f.df, ref)
                ok = f.mask(pre["sig"] != 0)
                if ok.any():
                    pre = {**pre, "sig": np.where(ok, pre["sig"], 0)}
                    for t, d, k, ex, hold in cells:
                        _book_walk(ctx, f, pre, t, d, k, ex, hold)


@adapter("gap_rules")
def a_gap_rules(ctx, want):
    """B-1536 gaps on daily candles, and every rule of scripts/b1599_port_replay.py on 4h and 1h."""
    import b1599_port_replay as R
    seen = set()
    for tf, fam, var, p, hold, fn in [(tf, *x) for tf in sorted({t.split("__")[3] for t in want}) for x in R.rules(tf)]:
        cells = [(t, t.split("__")[2], *_book_params(t)[:2]) for t in want]
        cells = [(t, d, k, ex) for t, d, k, ex in cells if R.tag(fam, var, d, tf, p, hold, k, ex) == t]
        seen |= {c[0] for c in cells}
        for f in ctx.frames(tf, None, 160).values() if cells else ():
            pre = R.precompute(f.df, fn, tf)
            ok = f.mask(pre["sig"] != 0)
            if ok.any():
                for t, d, k, ex in cells:
                    _book_walk(ctx, f, {**pre, "sig": np.where(ok, pre["sig"], 0)}, t, d, k, ex, hold)
    if seen != set(want):
        raise KeyError(f"{len(set(want) - seen)} gap rules not known to the harness")


@adapter("combo_stop")
def a_combo_stop(ctx, want):
    """The pair rules of scripts/combo_stop_replay.py: tested without a stop first, here only with one."""
    import b1599_port_replay as R
    import combo_stop_replay as V
    cells, fns = collections.defaultdict(list), {}
    for _fam, var, _p, hold, fn in V.rules("1d"):
        fns[var, hold] = fn
    for t in want:
        k, ex, hold = _book_params(t)
        cells[t.split("__")[1].removesuffix("_mr"), hold].append((t, t.split("__")[2], k, ex))
    if set(cells) - set(fns):
        raise KeyError(f"rules not known to the harness: {sorted(set(cells) - set(fns))[:3]}")
    for f in ctx.frames("1d", None, 160).values():
        for key, some in cells.items():
            pre = R.precompute(f.df, fns[key])
            ok = f.mask(pre["sig"] != 0)
            if ok.any():
                pre = {**pre, "sig": np.where(ok, pre["sig"], 0)}
                for t, d, k, ex in some:
                    _book_walk(ctx, f, pre, t, d, k, ex, key[1])
        V._SIG.clear()


def _breadth(ctx):
    if not hasattr(ctx, "breadth"):
        import unwired_rules as U
        ctx.breadth = U._I.breadth_table(pd.DataFrame({s: ctx.bars[s]["Close"] for s in ctx.live if s in ctx.bars}).sort_index())
    return ctx.breadth


@adapter("book_ideas")
def a_book_ideas(ctx, want):
    from types import SimpleNamespace

    import book_ideas_daily as D
    import idea_replay as I
    import unwired_rules as U
    seen = set()
    for tf in {t.split("__")[3] for t in want}:
        cells = collections.defaultdict(list)
        for t in want:
            fam, var, d, tf2, p = t.split("__")[:5]
            if tf2 == tf:
                rest = tuple(sorted(x for x in p.split("_") if not re.match(r"atr\d|exit|hold\d", x)))
                cells[fam, var.removesuffix("_mr"), rest].append((t, d, *_book_params(t)))
        for f in ctx.frames(tf, None, 120 if tf == "1w" else 160).values():
            x = SimpleNamespace(o=f.o, h=f.h, l=f.l, c=f.c, v=f.v, n=len(f.c), sym=f.sym, base=0, day=f.df.index.normalize(), index=f.df.index)
            x.atr = U.atr14(x.h, x.l, x.c)
            first = ctx.first_day.get(f.sym)
            x.listed, x.late = first is not None and pd.Timestamp("2016-03-31") < first < pd.Timestamp("2026-01-01"), first is not None and first >= pd.Timestamp("2026-01-01")
            x.split = ctx.splits.get(f.sym, pd.Series(dtype=float)).reindex(f.df.index).fillna(0).to_numpy(float)
            for fn in D.ONE_STOCK.values():
                if fn is D.twotf:
                    continue
                for flip, y in ((1, x), (-1, I.mirrored(x))):
                    for (fam, var, p), (s, way) in fn(y).items():
                        key = (fam, var, tuple(sorted(p.split("_"))))
                        if key not in cells:
                            continue
                        seen.add((tf, key))
                        d = "long" if way * flip == 1 else "short"
                        sg = f.mask(s)
                        if not sg.any():
                            continue
                        no = np.zeros(len(f.c), bool)
                        pre = {"sig": np.where(sg, way * flip, 0), "atr": x.atr, "eod": no, "xl": no, "xs": no}
                        for t, d2, k, ex, hold in cells[key]:
                            if d2 == d:
                                _book_walk(ctx, f, pre, t, d, k, ex, hold)


@adapter("books_7_12")
def a_books_7_12(ctx, want):
    """Books 7 to 12 on 4h, 1h, 15m and 5m candles, as scripts/book789_main_replay_job.py runs them."""
    import book1012
    import book789
    import book789_main_replay_job as J
    seen = set()
    for tf in {t.split("__")[3] for t in want}:
        bench = ctx.fast(tf)["^NSEI"]["Close"]
        for B, pre_fn in ((book789, ctx.m.book789_precompute), (book1012, ctx.m.book1012_precompute)):
            cells = collections.defaultdict(list)
            for fam, (variants, pname, pvals) in B.FAMILIES.items():
                for var, pv, k, ex, d in itertools.product(variants, pvals, B.ATR_KS_EXT, B.EXITS_EXT, ("long", "short")):
                    t = B.tag(fam, var, d, tf, pname, pv, k, ex)
                    if t in want:
                        cells[fam, var, pv].append((t, d, k, ex))
                        seen.add(t)
            for f in ctx.frames(tf, None, J.MIN_BARS).values() if cells else ():
                if not J.keep_frame(f.real):
                    continue
                for (fam, var, pv), some in cells.items():
                    pre = pre_fn(f.df, tf, fam, var, pv, bench=bench if fam in getattr(B, "BENCH_FAMILIES", ("ltcm_relval",)) else None)
                    ok = f.mask(np.asarray(pre["sig"]) != 0)
                    if ok.any():
                        pre = {**pre, "sig": np.where(ok, pre["sig"], 0)}
                        for t, d, k, ex in some:
                            _book_walk(ctx, f, pre, t, d, k, ex, B.HOLD[tf])
    if seen != want:
        raise KeyError(f"{len(want - seen)} rules not known to the harness, like {min(want - seen)}")


# ------------------------------------------------------------------ Minervini entry with the exit / filter variants
@adapter("minervini_lab")
def a_minervini_lab(ctx, want):
    import bar_hygiene as bh
    import minervini_lab_main_replay_job as V
    import swing_bandcap as bc
    m, by, todo = ctx.m, {}, collections.defaultdict(list)
    for t in want:
        p = t.split("__")
        by[t] = p
        lab, d, par = p[1].removesuffix("_srcmain"), p[2], p[4]
        base = lab.startswith("baseline_")
        ex, feat, flag = m.minervini_lab_parse_variant(lab.removeprefix("baseline_"))
        md = "off" if "rsbandfloor" not in par else next((f"live_{k}" for k, v in bc.TRAIL_PARAM.items() if par.endswith("_" + v)), "live")
        todo[d, base].append((t, ex, feat, flag, int(re.search(r"h(\d+)", par)[1]), md))
    closes, highs, lows = (pd.DataFrame({s: b[x] for s, b in ctx.bars.items() if s not in m.ETF_SYMBOLS}) for x in ("Close", "High", "Low"))
    rs_rank, nhnl = m.minervini_lab_rs_nhnl_panels(closes, highs, lows)
    ic = ctx.nifty
    s50, s200 = ic.rolling(50).mean(), ic.rolling(200).mean()
    for f in ctx.frames("1d", _hygiene(bh), 300).values():
        if f.sym in m.ETF_SYMBOLS:
            continue
        df, arrs = f.df, (f.o, f.h, f.l, f.c, m.minervini_lab_moving_averages(f.c))
        for (d, base), cells in todo.items():
            sigs = [s for s in V.baseline_signals(df, d) if f.first <= s[0] < f.n] if base else _vcp_signals(ctx, V, f, d)
            if not sigs:
                continue
            up = 1 if d == "long" else -1
            idx = ic.reindex(df.index, method="ffill")
            reg = {"regime_nifty50": ((ic - s50) * up > 0).reindex(df.index, method="ffill"), "regime_nifty200": ((ic - s200) * up > 0).reindex(df.index, method="ffill")}
            rs, nn = rs_rank[f.sym].reindex(df.index).ffill().to_numpy(float), nhnl.reindex(df.index).ffill().fillna(False).to_numpy(bool)
            feats = {}
            for s in sigs if not base else ():
                try:
                    feats[s[0]] = m.minervini_lab_features(df, s[0], idx.to_numpy(float), None if np.isnan(rs[s[0]]) else rs[s[0]], nn[s[0]])
                except Exception:  # noqa: BLE001 - as in the harness
                    feats[s[0]] = {}
            for t, ex, feat, flag, hold, md in cells:
                ok = None
                if feat is not None:
                    want_on = flag in ("on", True)
                    ok = (lambda i, feat=feat, w=want_on: feat in feats.get(i, {}) and bool(feats[i][feat]) == w)
                elif ex in reg:
                    ok = (lambda i, r=reg[ex]: bool(r.iloc[i]))
                pos = {df.index[s[0] + 1]: s for s in sigs}
                at = {q: j for j, q in enumerate(df.index)}
                for r in V.walk(m, ex, df, arrs, sigs, d, ctx.cost, ok, hold, bc.make_band(df, md)):
                    sg = pos[r["entry_date"]]
                    ps = m.minervini_lab_open_position(ex, f.o[sg[0] + 1], sg[2], sg[3], f.c[sg[0]], sg[0] + 1, d)
                    ctx.rec(t, f, sg[0] + 1, at[r["exit_date"]], r["gross"], r["reason"], ps["stop"])


def _hygiene(bh):
    if not hasattr(bh, "_paper"):
        bh._paper = lambda df: bh.clean_bars(df)
    return bh._paper


def _vcp_signals(ctx, V, f, d):
    """strategy_signals of the harness, for the counted days."""
    key = "vcp_" + d
    if not hasattr(f, key):
        old, V.FIRST_BAR = V.FIRST_BAR, max(210, f.first)
        try:
            s = V.strategy_signals(ctx.m, f.df.iloc[:f.n + 2], d)
        finally:
            V.FIRST_BAR = old
        setattr(f, key, [x for x in s if x[0] < f.n])
    return getattr(f, key)


# ------------------------------------------------------------------ sector rotation
@adapter("sector_rotation")
def a_sector_rotation(ctx, want):
    for tf, bars, some in by_tf(want):
        _sector_rotation_tf(ctx, some, tf, bars)


def _sector_rotation_tf(ctx, want, tf, bars):
    import bar_hygiene as bh
    import sector_rotation_main_replay as Z
    m = ctx.m
    smap = m._sector_of_symbol()
    cells = collections.defaultdict(list)
    for t in want:
        g = re.match(r"sector_rotation__(momentum|fade)(_n200)?_main1p__(long|short)__(?:1d|4h)__atr([\dd]+)(_ec1)?_fl(gap|stop|close)_h(\d+)_l(\d+)_n(\d+)", t)
        if g:
            cells[bool(g[2])].append((t, g[1], g[3], Z.parse_atr(g[4]), bool(g[5]), {v: k for k, v in Z.FILL_TOK.items()}[g[6]], int(g[7]), int(g[8]), int(g[9])))
    for n200, some in cells.items():
        names = [s for s in ctx.bars if smap.get(s) and (not n200 or s in set(m.SWING_WATCHLIST))]
        fr = {}
        for s in names:
            d = bh.clean_bars(ctx.bars[s].iloc[-400:]) if tf == "1d" else ctx.fast(bars).get(s)
            if d is not None and len(d) >= 100 and d.index[-1].strftime("%Y-%m-%d") == f"{ctx.day:%Y-%m-%d}":
                f = Frame(s, d, ctx.start, bars)
                fr[s] = (f, _dated(f, len(f.df)))
        syms, dates, P = Z.build_panel(m, {s: x for s, (_f, x) in fr.items()})
        n = max(i for i, x in enumerate(dates) if x[:10] == f"{ctx.day:%Y-%m-%d}") + 1
        first = next((i for i, x in enumerate(dates) if x >= ctx.start), n)
        col = {s: j for j, s in enumerate(syms)}
        sigs = {}
        for t, var, d, atr, ec1, fill, hold, L, N in some:
            key = (Z.side_of(var, d), L)
            if key not in sigs:
                sigs[key] = []
                v, dd = {"strong": ("momentum", "long"), "weak": ("momentum", "short")}[key[0]]
                for i in range(first, n):
                    dfs = {s: Z._View(P["C"][:i + 1, j]) for j, s in enumerate(syms)}
                    sigs[key] += [(i, col[s], r) for r, s in enumerate(m.sector_rotation_cell_picks(dfs, v, dd, L, 10))]
            busy = {}
            for i, j, rank in sigs[key]:
                f = fr[syms[j]][0]
                if rank >= N or busy.get(j, -1) >= i + 1:
                    continue
                r = Z.simulate(m, P, [(i, j, 0)], 1, d, atr, hold, fill, ctx.cost, "signal_close" if ec1 else "next_open", False)
                if not r:
                    continue
                busy[j] = i + r[0]["held"]
                e = f.df.index.get_indexer([pd.Timestamp(dates[i + 1], tz=f.df.index.tz)])[0]
                if f.sym in ctx.live and e > 0:
                    ctx.rec(t, f, e, e + r[0]["held"] - 1, r[0]["gross"], r[0]["reason"], m.sector_rotation_cell_stop(f.o[e], P["ATR"][i, j], atr, d))


# ------------------------------------------------------------------ Chan
@adapter("chan")
def a_chan(ctx, want):
    import chan_ext_research as X
    import chan_research as C
    for tf, bars, some in by_tf(want):
        _chan_tf(ctx, X, C, {re.sub(r"__nonovl__v2$", "__v1", t): t for t in some}, tf, bars)


def _chan_tf(ctx, X, C, names, tf, bars):
    fams = {t.split("__")[0] for t in names}
    flat = {t for t in names if t.endswith("_fl1515__v2")}   # out at 15:15, no signal that could not be out by then
    if flat:
        import intraday_flatten_rerun as F
    for f in ctx.frames(bars, None, 160).values():
        if (f.o <= 0).any() or (np.abs(f.c[1:] / f.c[:-1] - 1) > 0.4).any():  # as the harness: no stock with a bad jump
            continue
        atr = C.atr_arr(f.h, f.l, f.c)
        base = list(C.ts_cells(f.o, f.h, f.l, f.c, atr, tf))
        runs = [(b, None, None) for b in base]
        for g, mask in X.vix_masks(f.df.index, ctx.vix).items() if tf == "1d" else ():
            if g != "none":
                runs += [(b, g, mask) for b in base]
        if flat:
            cut, late, _ = F.flatten_masks(f.df.index, tf)
            for fam, var, par, sig, hold, xl, xs in X.kalman_cells(f.c, tf):
                runs.append(((fam, var, par, np.where(late, 0, sig), hold, xl | cut, xs | cut), "fl", None))
        runs += [(b, None, None) for gen in (X.vwma_cells(f.c, f.v, tf), X.mr_gate_cells(f.c, tf), X.kalman_cells(f.c, tf) if "chan_kalman" in fams else ()) for b in gen]
        for (fam, var, params, sig, hold, xl, xs), g, mask in runs:
            for d, side in (("long", 1), ("short", -1)):
                for k in C.KS:
                    t = names.get(C.tag(fam, var, d, tf, {**params, "atr": C.kfmt(k), **({"vix": g} if g not in (None, "fl") else {})}).replace("__v1", "_fl1515__v2" if g == "fl" else "__v1"))
                    if t is None:
                        continue
                    ctx.seen.add(t)
                    s = np.where(f.mask(sig != 0) & (np.ones(len(f.c), bool) if mask is None else mask), sig, 0)
                    if (s == side).any():
                        for sd, e, x, gr, why in C.simulate(f.o, f.h, f.l, f.c, atr, s, k, hold, xl, xs):
                            if sd == side:
                                ctx.rec(t, f, e, x, gr, why, f.o[e] - side * k * atr[e - 1])


# ------------------------------------------------------------------ wired swing families under the resting-stop / trail models
EXIT_FNS = ("brk20_min_rr_exit_reason", "_swingminrr_exit_adapter", "_gapfade_exit_adapter", "pl1d_exit_reason", "_short_swing_exit_reason", "tasuki_short_exit_reason",
            "_oneil_swing_exit_adapter")   # pure: the same trade under eleven trail models asks them the same question


class Gate:
    """main, with the entry functions silent before START, and entry and exit functions answered once per bar and question."""

    def __init__(self, m, names, start):
        self._m, self._names, self._start, self._cache = m, {*names, *EXIT_FNS}, start, {}

    def reset(self):
        self._cache.clear()

    def __getattr__(self, name):
        fn = getattr(self._m, name)
        if name not in self._names:
            return fn

        def call(df, *a, **k):
            day = str(df["Date"].iloc[-1])   # with the time on fast candles
            if day < self._start:
                return None
            key = (name, day, len(df) if name in EXIT_FNS else 0, a, tuple(sorted(k.items())))
            if key not in self._cache:
                self._cache[key] = fn(df, *a, **k)
            return self._cache[key]
        return call


class Remember:
    """While open, main's own week-building helpers answer once per frame end (they are asked again for every tag and trail model)."""
    NAMES = ("oneil_weekly_from_daily", "_oneil_weekly_ext_last_bar_signals")

    def __init__(self, m):
        self.m, self.old, self.seen = m, {}, {}

    def __enter__(self):
        for n in self.NAMES:
            fn = self.old[n] = getattr(self.m, n)

            def call(df, n=n, fn=fn):
                key = (n, len(df), str(df["Date"].iloc[-1]) if "Date" in df.columns else str(df.index[-1]), float(df["Close"].iloc[-1]), float(df["Close"].iloc[0]))
                if key not in self.seen:
                    self.seen[key] = fn(df)
                r = self.seen[key]
                return r.copy() if hasattr(r, "columns") else r
            setattr(self.m, n, call)
        return self

    def __exit__(self, *_):
        for n, fn in self.old.items():
            setattr(self.m, n, fn)


def _live_tags():
    """{registered tag: (live tag, mode)} from the stored result files of swing_bandcap_replay.py."""
    import glob

    import swing_bandcap as bc
    out = {}
    for p in glob.glob(os.path.join(ROOT, "docs", "backtest_data", "swing_bandcap_run_*.json")):
        for r in json.load(open(p))["rows"]:
            out.setdefault(r["band_tag"], (r["tag"], bc.normalize_mode(r.get("mode") or r.get("band_cap") or "live")))
    return out


@adapter("swing_bandcap")
def a_swing_bandcap(ctx, want):
    import swing_bandcap as bc
    import swing_bandcap_replay as B
    B._load_mods()
    live, m = _live_tags(), Gate(ctx.m, B.MEMO_FNS, ctx.start)
    of = {t: fam for fam in B.FAMILIES for t in B.family_tags(ctx.m, fam)}
    todo = collections.defaultdict(lambda: collections.defaultdict(list))
    for t in want:
        if t not in live or live[t][0] not in of:
            ctx.errors[f"no live cell: {t}"] += 1
            continue
        tag, _md = live[t]
        md = next((f"live_{k}" for k, v in bc.TRAIL_PARAM.items() if re.search(f"_{v}(_|$)", t.split("__")[4])), "live")
        todo[of[tag]][md].append((tag, t))
    etf = set(ctx.m.ETF_SYMBOLS)
    dated = {s: _dated(f, f.n + 1) for s, f in ctx.frames("1d", None, 160).items()}
    if "oneil" in todo:
        ix = ctx.nifty.rename("Close").rename_axis("Date").reset_index()
        B.cl.prepare_oneil(ctx.m, {s: d.iloc[:-1].reset_index(drop=True) for s, d in dated.items()}, lambda s: ix if s == "^NSEI" else None)
    memo = Remember(ctx.m)
    loops, old_min = {k: getattr(B, k).MIN_BARS for k in ("ss", "tsm", "pl", "ir", "br")}, B.cl.min_bars
    try:
        with memo:
            _bandcap_walks(ctx, B, bc, m, memo, todo, dated, etf, loops, old_min)
    finally:
        B.cl.min_bars = old_min
        for k, v in loops.items():
            getattr(B, k).MIN_BARS = v


def _bandcap_walks(ctx, B, bc, m, memo, todo, dated, etf, loops, old_min):
    for fam, modes in todo.items():
        for f in ctx.frames("1d", None, 160).values():
            if fam == "tasuki_short" and f.sym not in etf:
                continue
            cut = max(0, f.first - (520 if fam == "oneil" else 260))
            df = dated[f.sym].iloc[cut:].reset_index(drop=True)
            m.reset()
            memo.seen.clear()
            at = min(f.first - cut, len(df) - 4)      # the harness loops start here: nothing can open earlier
            B.cl.min_bars = lambda m_, fam_, a=at: max(old_min(m_, fam_), a)
            for k, v in loops.items():
                getattr(B, k).MIN_BARS = max(v, at)
            for md, cells in modes.items():
                bc.reset_trail()
                res = B.replay(m, fam, df, sorted({a for a, _ in cells}), ctx.cost, md, f.sym)
                for tag, t in cells:
                    for r in res[tag]:
                        x = r["exit_i"] + cut
                        e = x - r["held"] + 1
                        ctx.rec(t, f, e, max(x, e), r["gross"], r["reason"], r.get("stop0") or _tag_stop(ctx, f, t, e), base=None if fam == "brk20" else f.c[e - 1])


def _tag_stop(ctx, f, tag, e):
    """First stop of a rule whose harness does not hand it out: k x ATR14 of the signal candle, k from the tag."""
    if not hasattr(f, "m_atr"):
        f.m_atr = ctx.m._atr_array(f.h, f.l, f.c, 14)
    k = float(re.search(r"(?:^|_)atr(\d+(?:d\d+)?)", tag.split("__")[4])[1].replace("d", "."))
    return f.c[e - 1] - (-1 if "__short__" in tag else 1) * k * f.m_atr[e - 1]


def _dated(f, n):
    d = f.df.iloc[:n].reset_index(names="Date")
    d["Date"] = d["Date"].dt.strftime("%Y-%m-%d %H:%M" if f.tf in FAST else "%Y-%m-%d")
    return d


# ------------------------------------------------------------------ smaller groups
@adapter("exit_family")
def a_exit_family(ctx, want):
    import exit_family_research as X
    m, by = ctx.m, {}
    for t in want:
        by[squash(re.sub(r"_rsbandfloor|_rsintraday", "", t))] = by.get(squash(re.sub(r"_rsbandfloor|_rsintraday", "", t)), []) + [t]
    for f in ctx.frames("1d", X.clean_bars, X.MIN_BARS).values():
        df = f.df.iloc[:f.n + 1]
        S = {}
        for key, (_fam, d) in X.ENTRY_SETS.items():
            cells = [(c, t) for c in X.CELLS for t in by.get(squash(X.cell_tag(key, c, version=1)), ())]
            if not cells:
                continue
            lo = max(0, f.first - 220)
            idx = [i + lo for i in X.collect_signals(df.iloc[lo:], key) if f.first <= i + lo < f.n]
            side = 1 if d == "long" else -1
            if idx and side not in S:
                S[side] = X.prepare(f.df, side)
            for cell, t in cells if idx else ():
                free = -1
                for i in idx:
                    if i < free:
                        continue
                    r = X.simulate(S[side], i, cell)
                    if r is None or r == "rejected":
                        continue
                    free = i + r[1]
                    ctx.rec(t, f, i + 1, max(i + r[1], i + 1), r[0], r[2], abs(X.initial_stop(S[side], i, cell)), base=f.c[i])


@adapter("island")
def a_island(ctx, want):
    import island_validation as V
    er, names = V.er, {squash(re.sub("__nonovl", "", t)): t for t in want}
    for tf, f in [(tf, f) for tf, bars, _ in by_tf(want) for f in ctx.frames(bars, None, 160).values()]:
        for flt in ("none", "px20", "turn1cr", "gap05", "liq_gap"):
            sig = None
            for d, side in (("long", 1), ("short", -1)):
                for am in er.ATR_MULTS:
                    t = names.get(squash(er.make_tag("reversal", f"island_{flt}", d, tf, {"atr": am, "within": V.WITHIN})))
                    if t is None:
                        continue
                    ctx.seen.add(t)
                    sig = sig or V.build_signal(f.df, flt)
                    sg = f.mask(sig[d])
                    if sg.any():
                        for e, x, g, why, px in _er_sim(f, {**sig, d: sg}, d, am, None):
                            ctx.rec(t, f, e, x, g, why, px - side * am * _atr(er, f)[e - 1])


@adapter("island_tfs")
def a_island_tfs(ctx, want):
    import island_tf_dir_sweep_replay as V
    m = Gate(ctx.m, ("island_top_signal_on_last_bar", "island_bottom_signal_on_last_bar", "island_short_entry_signal", "island_swing_entry_signal"), ctx.start)
    todo = collections.defaultdict(list)
    for t in want:
        g = re.match(r"reversal__island_(\w+?)_tfs__(long|short)__(1d|4h)__atr([\dd]+)_", t)
        todo[g[3], g[1], g[2]].append((t, float(g[4].replace("d", "."))))
    for tf, f in [(tf, f) for tf, bars, _ in by_tf(want) for f in ctx.frames(bars, None, 160).values()]:
        cut = max(0, f.first - 60)
        df = _dated(f, f.n + 1).iloc[cut:].reset_index(drop=True)
        m.reset()
        for (tf2, flt, d), cells in todo.items():
            if tf2 != tf:
                continue
            sigs = sorted(V.collect_signals(m, df, flt, d).items())
            for t, k_atr in cells:
                free = 0
                for k, s in sigs:
                    if "_b0_" in t and f.df.index[k + cut].hour != 9:  # B-1603: only signals of the first half of the session
                        continue
                    ep = s["entry_price"]
                    stop = ctx.m.brk20_stop_price(ep, s["atr_at_entry"], k_atr, d)
                    if k < free or stop <= 0 or not ((stop < ep) if d == "long" else (stop > ep > 0)):
                        continue
                    tr, free = V.run_trade(ctx.m, df, k, ep, stop, d, df["Date"].to_numpy(), ctx.cost)
                    ctx.rec(t, f, k + cut + 1, k + cut + tr["held"], tr["gross"], tr["reason"], stop, base=ep)


def _band_mode(bc, tag):
    p = tag.split("__")[4] + "_"
    return "off" if "rsbandfloor" not in p else next((f"live_{a}" for a, v in bc.TRAIL_PARAM.items() if f"_{v}_" in p), "live")


@adapter("tri_desc")
def a_tri_desc(ctx, want):
    """scripts/tri_desc_main_replay.py with FILL=close: every signal is a trade of its own."""
    import tri_desc_main_replay as V
    m, first_bar = Gate(ctx.m, ("tri_desc_signal_on_last_bar", "tri_desc_entry_signal"), ctx.start), V.MIN_BARS
    for some, f in [(some, f) for _, bars, some in by_tf(want) for f in ctx.frames(bars, None, 160).values()]:
        cut = max(0, f.first - ctx.m.TRIDESC_CALC_WINDOW)
        df, sigs = _dated(f, f.n + 40).iloc[cut:].reset_index(drop=True), {}
        dates = df["Date"].to_numpy()
        m.reset()
        for t in some:
            suf = next((x for x in V.TRAIL_RULES if f"_{x}__" in t), None)
            src = t.replace(f"_{suf}__", "__") if suf else t
            if src not in sigs:
                V.MIN_BARS = max(first_bar, f.first - cut + 1)
                sigs[src] = {k: s for k, s in V.collect_signals(m, df.iloc[:f.n - cut + 1], src).items() if f.first <= k + cut < f.n}
            for k, s in sigs[src].items():
                x = V.run_trade(m, df, k, s, dates, ctx.cost, V.TRAIL_RULES.get(suf))
                ctx.rec(t, f, k + cut + 1, k + cut + x["held"], x["gross"], x["reason"], s["stop_loss"], base=s["entry_price"])


@adapter("brk20")
def a_brk20(ctx, want):
    import brk20_replay as V
    from nse_fo_chain import STOCK_FO_UNDERLYINGS as FO
    m = Gate(ctx.m, ("brk20_min_rr_entry_signal",), ctx.start)
    import swing_bandcap as bc
    for some, f in [(some, f) for _, bars, some in by_tf(want) for f in ctx.frames(bars, None, 160).values()]:
        cut = max(0, f.first - 260)
        df = _dated(f, f.n + 1).iloc[cut:].reset_index(drop=True)
        m.reset()
        for t in some:
            if "_nonfno__" in t and f.sym[:-3] in FO:  # B-1454: tested on stocks without a future
                continue
            g = re.search(r"__(long|short)__1[dh]__atr([\dd]+)(?:_be([\dd]+))?_rr([\dd]+)", t)
            v = [float(x.replace("d", ".")) if x else None for x in g.group(2, 4, 3)]
            for r in V.replay_symbol(m, df, g[1], v[0], v[1], v[2], ctx.cost, _band_mode(bc, t)):
                ctx.rec(t, f, r["exit_i"] + cut - r["held"] + 1, r["exit_i"] + cut, r["gross"], r["reason"], r["stop0"])


@adapter("brk20_filter")
def a_brk20_filter(ctx, want):
    """20-day breakout kept by share price, traded value or stop width (portfolio_overlay_research): each group on its own."""
    import douglas_trade_mgmt_research as D
    er = D.er
    cells = []
    for t in want:
        g = re.match(r"pf(?:ovl|oos)__brk20_(pricebucket|tvquartile|passtrade\d)(?:_full)?__(long|short)__1d__atr([\dd]+)", t)
        cells.append((t, g[1], g[2], float(g[3].replace("d", "."))))
    fr = ctx.frames("1d", None, 160)
    tv = pd.DataFrame({s: (f.df["Close"] * f.df["Volume"]).rolling(20).mean() for s, f in fr.items()})
    low = tv.stack().quantile(0.25)
    for f in fr.values():
        sig, a = D.BASES["brk20"](f.df), _atr(er, f)
        for t, kind, d, am in cells:
            sg = f.mask(sig[d])
            if kind == "pricebucket":
                sg &= f.c < 20
            elif kind == "tvquartile":
                sg &= (tv[f.sym].reindex(f.df.index) <= low).to_numpy()
            else:
                sg &= am * a / f.c <= int(kind[9:]) / 100
            if sg.any():
                for e, x, g, why, px in _tm_sim(f, {**sig, d: sg}, d, am, {}):
                    ctx.rec(t, f, e, x, g, why, px - (1 if d == "long" else -1) * am * a[e - 1])


@adapter("lunar")
def a_lunar(ctx, want):
    import lunar_sweep as Z
    for f in ctx.frames("1d", None, 160).values():
        atr, masks = Z.chn.atr_arr(f.h, f.l, f.c), Z.signal_masks(f.df.index, "1d")
        for t in want:
            g = re.match(r"lunar__(\w+)__(long|short)__1d__atr([\dd]+)_hd(\d+)", t)
            k, side = float(g[3].replace("d", ".")), 1 if g[2] == "long" else -1
            sg = f.mask(masks[g[1]])
            if sg.any():
                for _s, e, x, gr, why in Z.chn.simulate(f.o, f.h, f.l, f.c, atr, np.where(sg, side, 0), k, int(g[4])):
                    ctx.rec(t, f, e, x, gr, why, f.o[e] - side * k * atr[e - 1])


@adapter("minervini_trail")
def a_minervini_trail(ctx, want):
    import bar_hygiene as bh
    import minervini_lab_main_replay_job as V
    import minervini_sweep_lab as Z
    for f in ctx.frames("1d", _hygiene(bh), 300).values():
        if f.sym in ctx.m.ETF_SYMBOLS:
            continue
        for t in want:
            g = re.search(r"__(long|short)__1d__atr([\dd]+)_h(\d+)", t)
            for i, _ep, stop, atr in _vcp_signals(ctx, V, f, g[1]):
                r = Z.simulate(f.df, i, g[1], _ep, stop, atr, float(g[2].replace("d", ".")), int(g[3]), 0.0)
                if r:
                    ctx.rec(t, f, i + 1, i + r[2], r[0], r[3], stop)


@adapter("elder_b3_main")
def a_elder_b3_main(ctx, want):
    import elder_b3_main_replay as V
    m = ctx.m
    for f in ctx.frames("1d", None, 160).values():
        cut = max(0, f.first - 400)
        df, sigs = _dated(f, f.n + 1).iloc[cut:].reset_index(drop=True), {}
        for t in want:
            src, d, am = m.ELDER_B3_TAG_INFO[t]
            if src not in sigs:
                sigs[src] = {s: r for s in range(f.first - cut, f.n - cut) for r in [m.elder_b3_last_bar_signals(df.iloc[:s + 1], src)] if r["long"] or r["short"]}
            for r in V.simulate_tag(m, df, t, sorted(k for k, v in sigs[src].items() if v[d]), 0.0)[0]:
                ctx.rec(t, f, r["entry_i"] + cut, r["entry_i"] + cut + r["held"] - 1, r["gross"], r["reason"], _tag_stop(ctx, f, t, r["entry_i"] + cut))


@adapter("gap_and_go_exits")
def a_gap_and_go_exits(ctx, want):
    import gap_and_go_exitfamily_replay as V
    m = ctx.m
    live = {V.bc.band_tag(t, "live"): t for t in m.GAP_AND_GO_EXITFAMILY_CELLS}
    for f in ctx.frames("1d", None, 160).values():
        cut = max(0, f.first - 260)
        df = _dated(f, f.n + 1).iloc[cut:].reset_index(drop=True)
        sigs = {i: s for i, s in V.entry_signals(m, df).items() if i + cut >= f.first}
        for t in want if sigs else ():
            if t not in live and t not in m.GAP_AND_GO_EXITFAMILY_CELLS:
                raise KeyError(f"no cell: {t}")
            for r in V.replay_exitfamily(m, df, live.get(t, t), ctx.cost, "live" if t in live else "off", sigs):
                x = r["exit_i"] + cut
                ctx.rec(t, f, x - r["held"] + 1, max(x, x - r["held"] + 1), r["gross"], r["reason"], r["stop0"], base=f.c[x - r["held"]])


@adapter("morning_star")
def a_morning_star(ctx, want):
    import morning_star_bos as V
    num = lambda x: float(x.replace("d", "."))  # noqa: E731
    for f in ctx.frames("1d", None, 160).values():
        if (np.abs(f.c[1:] / f.c[:-1] - 1) > 0.4).any():
            continue
        a, k = V.atr_arr(f.h, f.l, f.c), max(0, f.first - 200)
        for t in want:
            g, out = re.search(r"__long__1d__bf([\dd]+)_rr([\dd]+)", t), []
            V.run(*(x[k:f.n + 1] for x in (f.o, f.h, f.l, f.c, a)), 0.0, 1, num(g[1]), num(g[2]), out)
            for i, e, x, gr, stop in out:
                if i + k >= f.first and e + k < f.n:  # a limit order: it is a trade only once the price came back to it
                    ctx.rec(t, f, e + k, x + k, gr, "stop" if gr < 0 else "exit", stop, base=f.o[e + k] and min(f.h[i - 1 + k], f.o[e + k]))


@adapter("main_swing")
def a_main_swing(ctx, want):
    """Single cells of the live swing rules that differ from the wired one by one number (main.py's own entry and exit functions)."""
    m = ctx.m
    spec = {"gap_and_go__swing__long__1d__hold60__v1": (m.gap_and_go_entry_signal, "SWING_GAP_AND_GO_MAX_HOLD_DAYS", 60, lambda d, p: (m.gap_and_go_exit_reason(d, p["day"], p["stop"], p["low"]), p["top"])),
            "idea4_no_target": (m.idea4_entry_signal, "IDEA4_MAX_HOLD_DAYS", m.IDEA4_MAX_HOLD_DAYS, lambda d, p: (m.idea4_exit_reason(d, p["day"], p["stop"]), p["top"])),
            "order_block_delta__retest__long__1d__trail4d5__v1": (m.order_block_entry_signal, "ORDER_BLOCK_ATR_TRAIL_MULT", 4.5, lambda d, p: m.order_block_exit_reason(d, p["day"], p["stop"], p["atr"], p["top"])),
            "volume_profile_poc__bounce__long__1d__trail4d5__v1": (m.volume_profile_poc_entry_signal, "VP_ATR_TRAIL_MULT", 4.5, lambda d, p: m.volume_profile_poc_exit_reason(d, p["day"], p["stop"], p["atr"], p["top"]))}
    for t in want:
        entry, const, value, leave = spec[t]
        old = getattr(m, const)
        setattr(m, const, value)
        try:
            for f in ctx.frames("1d", None, 160).values():
                df, pos = _dated(f, f.n + 1), None
                for i in range(f.first, f.n + 1):
                    win = df.iloc[max(0, i - 219):i + 1]
                    if pos is None:
                        s = entry(win) if i < f.n else None
                        if s:
                            pos = {"day": df["Date"].iloc[i], "i": i, "px": float(s["entry_price"]), "stop": float(s["stop_loss"]), "atr": s.get("atr_at_entry"), "low": s.get("gap_low"), "top": float(s["entry_price"])}
                        continue
                    why, pos["top"] = leave(win, pos) if i < f.n else ("open", pos["top"])
                    if why:
                        ctx.rec(t, f, pos["i"] + 1, i, f.c[i] / pos["px"] - 1, why, pos["stop"], base=pos["px"])
                        pos = None
        finally:
            setattr(m, const, old)


@adapter("kalman_v1")
def a_kalman_v1(ctx, want):
    import chan_kalman_main_replay_job as K
    import swing_bandcap as bc
    m = ctx.m
    for tf, some, f in [(tf, some, f) for tf, bars, some in by_tf(want) for f in ctx.frames(bars, None, 160).values()]:
        pres = {}
        for t in some:
            p = t.split("__")
            g = re.search(r"atr([\dd]+)_hold(\d+).*?_ve([\dd]+)e4_z([\dd]+)", p[4])
            k, z, ve = float(g[1].replace("d", ".")), float(g[4].replace("d", ".")), float(g[3].replace("d", ".")) / 1e4
            if (z, ve) not in pres:
                pre = m.chan_kalman_band_v1_precompute(f.df, tf, z, ve)
                pres[z, ve] = {**pre, "sig": np.where(f.mask(pre["sig"] != 0), pre["sig"], 0)}
            pre = pres[z, ve]
            sides = (1, -1) if "_comb" in p[1] else ((1,) if p[2] == "long" else (-1,))
            for sd, _i, e, x, gr, why in K.walk(m, f.df, tf, pre, k, sides, int(g[2]), bc.make_band(f.df, _band_mode(bc, t))):
                if sd == (1 if p[2] == "long" else -1):
                    ctx.rec(t, f, e, x, gr, why, f.o[e] - sd * k * pre["atr"][e - 1])


# ------------------------------------------------------------------ rules that compare stocks, and open-interest rules on shares
def _panel(ctx):
    if not hasattr(ctx, "panel"):
        names = [s for s in ctx.bars]
        ctx.panel = {k: pd.DataFrame({s: ctx.bars[s][c] for s in names}).sort_index().iloc[-800:] for k, c in zip("ohlcv", COLS)}
        ind = json.load(open(os.path.join(ROOT, "docs", "sector_map.json")))["map"]
        ctx.industry = {s: v["industry"] for s, v in ind.items() if s in ctx.panel["c"]}
    return ctx.panel


@adapter("book_panel")
def a_book_panel(ctx, want):
    """docs/research/book_panel_20261223.py for the last days: rankscore, groupwash, crashsector."""
    P = _panel(ctx)
    C, V, H = P["c"], P["v"], P["h"]
    groups = collections.defaultdict(list)
    for s, g in ctx.industry.items():
        groups[g].append(s)
    groups = {g: v for g, v in groups.items() if len(v) >= 5}
    cr = (C * V).rolling(20).mean() / 1e7
    r = C.pct_change(fill_method=None)
    r = r.where(r.abs() < 0.4)
    S = collections.defaultdict(list)
    mom, r5 = C / C.shift(126) - 1, C / C.shift(5) - 1
    for lead in (1, 2):
        for x in (0.05, 0.08):
            down, up, fr = (pd.DataFrame(False, C.index, C.columns) for _ in range(3))
            for mem in groups.values():
                L = mom[mem].where(cr[mem] >= 1).rank(axis=1, ascending=False).shift(1) <= lead
                hit = ((r[mem] <= -x) & L).rolling(3).max().sum(axis=1) >= lead
                jump = ((r[mem] >= x) & L).rolling(3).max().sum(axis=1) >= lead
                new, newj = hit & ~hit.shift(1, fill_value=False), jump & ~jump.shift(1, fill_value=False)
                peer = ~L & (cr[mem] >= 1)
                down[mem] = (peer & (r5[mem] > -0.02)).mul(new, axis=0)
                up[mem] = (peer & (r5[mem] < 0.02)).mul(newj, axis=0)
                m10 = C[mem] / C[mem].shift(10) - 1
                back = m10.where(L.shift(10, fill_value=False)).mean(axis=1) >= x
                fr[mem] = (peer & (m10 < 0)).mul(back & new.shift(10, fill_value=False), axis=0)
            p = (f"l{lead}", f"x{int(x * 100)}")
            S["groupwash", "peers", p] += [(down, -1), (up, 1)]
            S["groupwash", "failrally", p] += [(fr, -1)]
    # factor signs as fitted on 2016 to 2021 (docs/research/book_panel_20261223.py)
    sign = {"mom": 1.0, "rev": -1.0, "high": 1.0, "vol": -1.0}
    F = {"mom": C.shift(21) / C.shift(252) - 1, "rev": r5, "high": C / H.rolling(252).max(), "vol": V.rolling(5).mean() / V.rolling(50).mean()}
    F = {k: v.where(cr >= 1).rank(axis=1, pct=True) - 0.5 for k, v in F.items()}
    grid = pd.Series([ctx.session_no(d) % 5 == 0 for d in C.index], C.index)
    for name, z in (("all4", sum(sign[k] * v for k, v in F.items())), *((k, sign[k] * v) for k, v in F.items())):
        q = z.rank(axis=1, pct=True)
        S["rankscore", "decile", (f"f{name}",)] += [((q >= 0.9).mul(grid, axis=0), 1), ((q <= 0.1).mul(grid, axis=0), -1)]
    nif = ctx.nifty.reindex(C.index).ffill()
    deep = (nif / nif.rolling(250, min_periods=100).max() - 1 <= -0.15).rolling(60, min_periods=1).max() > 0
    over = nif > nif.rolling(20).mean()
    gi = pd.DataFrame({g: (1 + r[m].mean(axis=1).fillna(0)).cumprod() for g, m in groups.items()})
    fall = gi / gi.rolling(250, min_periods=100).max() - 1
    for name, some in (("fworst3", lambda o: o.index[:3]), ("fbest3", lambda o: o.index[-3:])):
        z = pd.DataFrame(False, C.index, C.columns)
        for d in C.index[deep & over & ~over.shift(1, fill_value=False)]:
            z.loc[d, [s for g in some(fall.loc[d].sort_values()) for s in groups[g] if cr.at[d, s] >= 1]] = True
        S["crashsector", "floor", (name,)] += [(z, 1)]
    _panel_book(ctx, want, S)


def _panel_book(ctx, want, S):
    import unwired_rules as U
    for t in want:
        fam, var, d, _tf, p = t.split("__")[:5]
        rest = tuple(sorted(x for x in p.split("_") if not re.match(r"atr\d|exit|hold\d", x)))
        side, (k, ex, hold) = 1 if d == "long" else -1, _book_params(t)
        parts = S.get((fam, var.removesuffix("_mr"), rest))
        if parts is None:
            ctx.errors[f"rule not built: {fam} {var} {rest}"] += 1
            continue
        for f in ctx.frames("1d", None, 160).values():
            sg = np.zeros(len(f.c), bool)
            for z, way in parts:
                if way == side and f.sym in z:
                    sg |= z[f.sym].reindex(f.df.index).eq(True).to_numpy()
            sg = f.mask(sg)
            if sg.any():
                if not hasattr(f, "u_atr"):
                    f.u_atr = U.atr14(f.h, f.l, f.c)
                no = np.zeros(len(f.c), bool)
                _book_walk(ctx, f, {"sig": np.where(sg, side, 0), "atr": f.u_atr, "eod": no, "xl": no, "xs": no}, t, d, k, ex, hold)


def _path(ctx, f, tag, sg, dist, atr, side, hold, tgt=None, trail=None):
    """Next-open entry with one position at a time. dist = first stop as a share of the entry price (per bar); trail = (kind, size, arm R),
    kinds be / atr / pct. The stop in force during a candle is the one known the evening before."""
    nxt = 0
    for t in np.flatnonzero(sg):
        if t < nxt or not np.isfinite(dist[t]) or dist[t] <= 0 or not f.o[t + 1] > 0:
            continue
        e, ent, R = t + 1, f.o[t + 1], dist[t]
        hi, lo = (f.h, f.l) if side == 1 else (f.l, f.h)
        ret = lambda px: side * (px / ent - 1)  # noqa: E731
        st, best, out = -R, 0.0, None
        for j in range(e, e + hold):
            if ret(lo[j]) <= st:
                out = j, min(st, ret(f.o[j])) if j > e else st, "stop"
                break
            if tgt and ret(hi[j]) >= tgt * R:
                out = j, max(tgt * R, ret(f.o[j])) if j > e else tgt * R, "target"
                break
            best = max(best, ret(f.c[j]))
            if trail and best >= trail[2] * R:
                k, size, _arm = trail
                st = max(st, 0.0 if k == "be" else best - size * atr[t] / ent if k == "atr" else (1 + best) * (1 - size) - 1)
        j, g, why = out or (e + hold - 1, ret(f.c[e + hold - 1]), "time")
        ctx.rec(tag, f, e, j, g, why, ent * (1 - side * R))
        nxt = j + 1


@adapter("oi_share")
def a_oi_share(ctx, want):
    """B-2165 / B-2123 signals (oi_washout.compute's own arithmetic) bought as shares."""
    import market_history as mh
    import unwired_rules as U
    fno = mh.load("fno_nse", None, f"{pd.Timestamp(ctx.start) - pd.Timedelta(days=30):%Y-%m-%d}", f"{ctx.day:%Y-%m-%d}")
    fno = fno[fno["typ"] == "STF"]
    oi = fno.groupby(["date", "sym"])["oi"].sum().unstack()
    for f in ctx.frames("1d", None, 160).values():
        s = f.sym.removesuffix(".NS")
        if s not in oi:
            continue
        x = oi[s].reindex(f.df.index)
        doi = (x / x.shift(5) - 1).to_numpy()
        atr, c, lo = U.atr14(f.h, f.l, f.c), pd.Series(f.c), pd.Series(f.l)
        ok = np.abs(doi) < 1.5
        with np.errstate(invalid="ignore"):
            move = (c / c.shift(5) - 1).to_numpy() / (atr / f.c * np.sqrt(5))
            sig = {"oidnpxdnw5t100": ok & (doi < -0.10) & (move < -0.5)}
            for n in (20, 55):
                low = lo.rolling(n).min().shift().to_numpy()
                sig[f"brk{n}dnoidn5"] = ok & (doi < -0.05) & (f.c < low) & np.r_[False, f.c[:-1] >= low[:-1]]
        for t in want:
            g = re.match(r"fno_oi(?:_brk)?__(\w+)_share__long__1d__(atr|pct)([\dd]+)_(none|be0|tr(?:atr|pct)[\dd]+?)(?:(?:at)?(\dd\d)r)?_t([\dd]+)r_h(\d+)", t.replace("_be0d5r_", "_be0at0d5r_").replace("_be1d0r_", "_be0at1d0r_"))
            sg = f.mask(sig[g[1]])
            if not sg.any():
                continue
            num = lambda q: float(q.replace("d", "."))  # noqa: E731
            dist = num(g[3]) * atr / f.c if g[2] == "atr" else np.full(len(f.c), num(g[3]) / 100)
            trail = None if g[4] == "none" else ("be", 0, num(g[5])) if g[4] == "be0" else (g[4][2:5], num(g[4][5:]) / (100 if g[4][2:5] == "pct" else 1), num(g[5]))
            _path(ctx, f, t, sg, dist, atr, 1, int(g[7]), num(g[6]) or None, trail)


@adapter("industry_rs")
def a_industry_rs(ctx, want):
    """docs/research/industry_rs_b2136_20261222.py: strong stocks of strong industries and their controls."""
    P = _panel(ctx)
    c, H, L = P["c"], P["h"], P["l"]
    liq = ((c * P["v"]).rolling(20, min_periods=15).median() > 5e7) & (c > 20)
    r6 = (c.shift(1) / c.shift(127) - 1).where(liq)
    rk = r6.rank(axis=1, pct=True)
    G = collections.defaultdict(list)
    for s, g in ctx.industry.items():
        G[g].append(s)
    G = {g: v for g, v in G.items() if len(v) >= 5}
    gr = pd.DataFrame({g: r6[m].median(axis=1).where(r6[m].notna().sum(axis=1) >= 5) for g, m in G.items()}).rank(axis=1, pct=True)
    cols = [s for m in G.values() for s in m]
    grs = pd.DataFrame({s: gr[g] for g, m in G.items() for s in m})
    wr, wb, st = (pd.DataFrame(np.nan, c.index, cols) for _ in range(3))
    for m in G.values():
        wr[m], wb[m] = r6[m].rank(axis=1, ascending=False), r6[m].rank(axis=1)
        a = rk[m] >= .8
        st[m] = np.maximum(np.asarray(a.sum(axis=1))[:, None] - a.values, 0)
    rk = rk[cols]
    week = np.array([ctx.session_no(d) % 5 == 0 for d in c.index])
    hi = (c > H.rolling(50).max().shift())[cols]
    hi &= ~hi.shift(fill_value=False)
    pc = c.shift()
    tr = np.fmax(H - L, np.fmax((H - pc).abs(), (L - pc).abs()))
    atr = tr.rolling(14, min_periods=14).mean()
    for t in want:
        g = re.match(r"industry_rs__(wk|brk)(\w+?)__long__1d__(.+?)__v1", t)
        z = {"topgrp0d9lead3": (grs >= .9) & (wr <= 3) & (st >= 1) & (rk >= .8), "topgrp0d8lead3": (grs >= .8) & (wr <= 3) & (st >= 1) & (rk >= .8),
             "topgrp0d9laggard3": (grs >= .9) & (wb <= 3) & (rk < .8), "topgrp0d8laggard3": (grs >= .8) & (wb <= 3) & (rk < .8), "ctlstrongany": rk >= .95,
             "strongweakgrp": (rk >= .8) & (grs < .5), "lead3midgrp": (wr <= 3) & (rk >= .8) & (grs < .8) & (grs >= .5)}[g[2]]
        z = z & hi if g[1] == "brk" else z.mul(week, axis=0)
        par = g[3]
        k, hold = float(re.search(r"atr([\dd]+)", par)[1].replace("d", ".")), int(re.search(r"_h(\d+)", par)[1])
        ex = par.replace(f"_h{hold}", "")
        be, tg = re.search(r"_be(\d*d?\d+)", ex), re.search(r"_(\d+(?:d\d+)?)r(?:_|$)|_r(\d+(?:d\d+)?)", ex)
        num = lambda q: float(q.replace("d", "."))  # noqa: E731
        for f in ctx.frames("1d", None, 160).values():
            if f.sym in z:
                sg = f.mask(z[f.sym].reindex(f.df.index).eq(True).to_numpy())
                if sg.any():
                    a = atr[f.sym].reindex(f.df.index).to_numpy(float)
                    _path(ctx, f, t, sg, k * a / f.c, a, 1, hold, num(tg[1] or tg[2]) if tg else None, ("be", 0, num(be[1])) if be else None)


@adapter("xs_momentum")
def a_xs_momentum(ctx, want):
    """chan_ext_research's 12-month winners: every fifth week the top tenth of the liquid stocks, stop k ATR, 25 days."""
    import chan_research as C
    P = _panel(ctx)
    c = P["c"]
    turn = (c * P["v"]).rolling(20).median()
    wk = pd.Series(c.index.isocalendar().week.to_numpy(), c.index)
    first = (wk != wk.shift(1)) & (wk % 5 == 0)
    rk = (c / c.shift(252) - 1).where(turn >= C.LIQ_MIN_TURNOVER).rank(axis=1, pct=True) > 0.9
    dd = (ctx.nifty / ctx.nifty.rolling(60, min_periods=1).max() - 1).reindex(c.index, method="ffill")
    for f in ctx.frames("1d", None, 260).values():
        if f.sym not in rk:
            continue
        atr = C.atr_arr(f.h, f.l, f.c)
        for t in want:
            g = re.search(r"atr([\dd]+)_crash(none|cr(\d+))_hold(\d+)", t)
            ok = first if g[2] == "none" else first & (dd >= -int(g[3]) / 100)
            sg = f.mask((rk[f.sym] & ok).reindex(f.df.index).eq(True).to_numpy())
            k = float(g[1].replace("d", "."))
            if sg.any():
                for _s, e, x, gr, why in C.simulate(f.o, f.h, f.l, f.c, atr, np.where(sg, 1, 0), k, int(g[4])):
                    ctx.rec(t, f, e, x, gr, why, f.o[e] - k * atr[e - 1])


# ------------------------------------------------------------------ rules on the index itself (paper, index level)
def _index_frames(ctx, names=("^NSEI", "^BSESN")):
    if not hasattr(ctx, "ixf"):
        ctx.ixf = {}
    if tuple(names) not in ctx.ixf:
        import market_history as mh
        d = mh.load("idx1d", list(names), f"{ctx.day - pd.Timedelta(days=1200):%Y-%m-%d}", f"{ctx.day:%Y-%m-%d}")
        d = d.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        ctx.ixf[tuple(names)] = {s: Frame(s, g.set_index("ts").sort_index()[COLS].dropna(subset=COLS[:4]).fillna(0), ctx.start, "1d") for s, g in d.groupby("sym")}
    return ctx.ixf[tuple(names)]


@adapter("index_day")
def a_index_day(ctx, want):
    import index_category_sweep as I
    M = I.m
    I.apply_index_profile()
    fams, by = M.build_families(ctx.m), collections.defaultdict(list)
    for t in want:
        p = t.split("__")
        var, sym = p[1].rsplit("_", 1)
        by[p[0], var, p[2]].append((t, ("nifty", "sensex") if sym == "pool" else (sym,), p[4]))
    fr = {n: _index_frames(ctx)[s] for n, s in I.SYMS.items() if s in _index_frames(ctx)}
    for fam in fams[0] if isinstance(fams, tuple) else fams:
        for variant, lspec, sspec in fam.variants:
            for d in ("long", "short"):
                cells = by.pop((M.slug(fam.name), M.slug(variant), d), None) or by.pop((fam.name, M.slug(variant), d), None)
                for n, f in fr.items() if cells else ():
                    df = f.df.iloc[:f.n + 1].copy()
                    df["Date"] = df.index.tz_localize("UTC")
                    use = df if d == "long" else M.mirror(df)
                    M.CTX["daily"] = df
                    spec = lspec if d == "long" or sspec is None else ("vtf", lambda _d, _t, z=M.signal_indices(sspec, df, "1d")[0]: z)
                    sig, flag = M.signal_indices(spec, use, "1d")
                    sig = np.array([i for i in sig if f.first <= i < f.n], int)
                    if not len(sig):
                        continue
                    o, h, l, c = (use[x].to_numpy(float) for x in COLS[:4])
                    a = M.atr14(use)
                    flat, ok = I.same_day_bounds(df.index, "1d")
                    for t, syms, par in cells:
                        if n not in syms:
                            continue
                        k = float(re.match(r"atr([\dd]+)", par)[1].replace("d", "."))
                        mode = next(x for x in M.MODES if M.cell_tag("a", "b", "c", "long", "1d", k, x).split("__")[4] == par)
                        for g, i, j in M.simulate(o, h, l, c, a, sig, k, mode, flat_i=flat, entry_ok=ok, rule=flag, cost=0.0):
                            ctx.rec(t, f, i, j, g, "day end", f.o[i] - k * a[i - 1] if d == "long" else 1 / (o[i] - k * a[i - 1]))
    for k in by:
        ctx.errors[f"index rule not found: {k}"] += len(by[k])


@adapter("index_breadth")
def a_index_breadth(ctx, want):
    import elder_batch3_research as E3
    by, state = index_by(want), {"sums": {}, "top": {}}
    P = _panel(ctx)
    for s in P["c"]:
        df = pd.DataFrame({n: P[k][s] for k, n in zip("ohlcv", COLS)}).dropna()
        if len(df) > 60:
            E3.breadth_accumulate(df, state)
    f = _index_frames(ctx)["^NSEI"]
    bd = E3.breadth_merge_states([state])
    for rule, (params, lg, sh) in E3.breadth_signals(f.df, bd).items():
        for d, z in (("long", lg), ("short", sh)):
            sg = f.mask(E3.B(z))
            for am in E3.er.ATR_MULTS if sg.any() else ():
                t = by.get(squash(E3.er.make_tag("breadth", rule, d, "1d", {**params, "atr": am})))
                if t:
                    for r in E3.sim2(f.df, sg, d, am, cost=0.0):
                        e = r["entry_i"]
                        ctx.rec(t, f, e, e + r["hold"] - 1, r["ret"], r["reason"], f.o[e] - (1 if d == "long" else -1) * am * _atr(E3.er, f)[e - 1])


# ------------------------------------------------------------------ run
@adapter("index_fno")
def a_index_fno(ctx, want):
    """Options, spreads and futures on NIFTY and SENSEX, same day in and out, on the bot's minute tape (scripts/fno_paper_book.py)."""
    import fno_paper_book as F
    trail_of = {v["tag"]: ctx.m._fno_momo_trail(v) for v in ctx.m.FNO_MOMO_VARIANTS}
    days, d = [], pd.Timestamp(ctx.start)
    while d <= ctx.day:
        if ctx.m._nse_regular_trading_day(d.date()):
            days.append(d)
        d += pd.Timedelta(days=1)
    for d, after in zip(days, [*days[1:], ctx.next_session()]):
        try:
            got = F.one_day(d.date(), want, ctx.fno_dir, after.date(), ctx.store, trail_of)
        except FileNotFoundError:
            if d == ctx.day:
                raise
            ctx.errors[f"no minute tape of {d:%Y-%m-%d}"] += 1
            continue
        for tag, row in got["trades"]:
            if tag in want or tag.endswith("__sold"):
                row["g"] = round(row.pop("n") + 100 * ctx.cost, 3)   # the file holds results before the 0.8%; these are net already
                ctx.trades[tag].append(row)
        for why, n in got["left_out"].items():
            ctx.errors[why] += n


FNO_EXITS = {"time": "time", "r1": "1R", "r1d5": "1.5R", "r2": "2R", "r3": "3R", "be0d5": "be.5", "be1": "be1", "atrtrail": "trA", "atrtrail1r": "tr1R",
             "tr2pct": "tr2", "tr5pct": "tr5"}


def fno_eod_rules(want):
    """{(script, signal, stock or index): [(tag, long, stop in ATR, exit, days)]} of the open-interest and futures-premium rules."""
    out = collections.defaultdict(list)
    for name, script in (("b2123_fno_oi_20261222", "fno_oi_20261222"), ("b2128_b2130_fno_20261222", "fno_oi_b2128_b2130_20261222")):
        for r in json.load(open(os.path.join(ROOT, "docs", "backtest_data", name + ".json")))["rows"]:
            if r["tag"] in want:
                part = "" if name.startswith("b2123") else "prem" if r["tag"].startswith("fno_prem") else "oi"
                out[(script, part, r["sig"], r["grp"])].append((r["tag"], r["dir"] == "long", float(r["k"]), r["exit"], int(r["hold"])))
    return out


@adapter("fno_eod")
def a_fno_eod(ctx, want):
    """B-2123 / B-2128 / B-2130: open interest, put-call ratio and futures premium after the close; in at the next open on the price of the
    share or index (as tested), 0.10% cost. The two research scripts run as they are, on the last 14 months and without their own sums."""
    rules, day = fno_eod_rules(want), f"{ctx.day:%Y-%m-%d}"
    since = ctx.day - pd.DateOffset(months=14)
    for script, part in sorted({k[:2] for k in rules}):
        src = open(os.path.join(ROOT, "docs", "research", script + ".py")).read()
        for a, b, n in (("sys.path.insert(0,'/home/user/tv-paper-bot')\n", "", 1), ("range(2021,2027)", f"range({since.year},{ctx.day.year + 1})", 1),
                        ('f"{y}-01-01",f"{y}-12-31"', f'max(f"{{y}}-01-01","{since:%Y-%m-%d}"),min(f"{{y}}-12-31","{day}")', 1),
                        ('"2020-10-01","2026-12-21"', f'"{since:%Y-%m-%d}","{day}"', 2), ("\nstk=[s for s in SP", "\nrun=HOOK\nstk=[s for s in SP", 1)):
            if src.count(a) != n:
                raise ValueError(f"{script}: the research script has changed")
            src = src.replace(a, b)
        src = src[:src.index("\nD=pd.DataFrame(rows")]
        env = {"__name__": f"{script}:{part}"}
        env["HOOK"] = lambda name, sig, grp, e=env, k=(script, part): _fno_eod_walk(ctx, e, sig, rules.get((*k, name, grp), ()))
        argv, sys.argv = sys.argv, [script, "", part]
        try:
            exec(compile(src, script + ".py", "exec"), env)  # noqa: S102 - our own committed research script
        finally:
            sys.argv = argv


def _fno_eod_walk(ctx, env, sig, cells):
    for s, on in sig.items() if cells else ():
        m = env["SP"][s]
        if m.ts.iloc[-1] != ctx.day:
            continue
        key = ("fno_eod", env["__name__"], s)
        if key not in ctx._fr:
            real = m.set_index("ts")[["o", "h", "l", "c", "v"]].set_axis(COLS, axis=1)
            f = Frame({"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK"}.get(s, s + ".NS"), real, ctx.start, "1d")
            pad = lambda x, last: np.r_[x, np.full(PAD, last)]  # noqa: E731
            f.adj = [pad(m["A" + k].to_numpy(float), float(m.Ac.iloc[-1])) for k in "ohlc"]
            ctx._fr[key] = f
        f = ctx._fr[key]
        for i in np.flatnonzero(on.to_numpy(bool)):
            if i < f.first or i <= 20 or not m.atr.iloc[i] > 0:
                continue
            for tag, up, k, ex, hold in cells:
                d, w = 1 if up else -1, slice(i + 1, i + 1 + hold)
                o, h, lo, c = (x[w] for x in f.adj)
                e0, a = o[0], float(m.atr.iloc[i])
                pt = [x[None, :] for x in (d * (o / e0 - 1), d * ((h if up else lo) / e0 - 1), d * ((lo if up else h) / e0 - 1), d * (c / e0 - 1))]
                r, n = env["sim"]((*pt, np.array([a / e0]), None), k, ex, hold)
                ctx.rec(tag, f, i + 1, i + int(n[0]), float(r[0]) - .001 + ctx.cost, ex, f.o[i + 1] * (1 - d * k * a / e0))


@adapter("futures")
def a_futures(ctx, want):
    """B-2118 Herrick payoff index and B-2151 roll return on the joined futures series, with the bot's stops and exits, at the cost in the name."""
    sys.path.insert(0, os.path.join(ROOT, "docs", "research"))
    import futures_ideas_20261223 as F
    import futures_series_20261223 as S
    import market_history as mh
    since, real, day = ctx.day - pd.DateOffset(months=16), mh.load, f"{ctx.day:%Y-%m-%d}"
    mh.load = lambda ds, syms, a, b: real(ds, syms, max(a, f"{since:%Y-%m-%d}"), min(b, day))
    try:
        fut = S.build(since.year, ctx.day.year, 120)
    finally:
        mh.load = real
    fut = {s: g for s, g in fut.items() if g.date.iloc[-1] == ctx.day}
    cells = collections.defaultdict(list)
    for t in want:
        fam, var, d, tf, p, _v = t.split("__")
        k, ex, hold = _book_params(t)
        name = re.sub(r"_(idx|c0d1|c0d35)(?=_|$)", "", re.sub(r"^atr[0-9d]+_exit[a-z0-9]+_|_?hold\d+", "", p)).strip("_")
        cells[(fam, var[:-3], name, tf, "_idx" in p)].append((t, d, k, ex, hold, .1 if "_c0d1" in p else .35))
    G = pd.DataFrame({s: pd.Series((np.log(g.s1 / g.s2) * 365 / (g.e2 - g.e1).dt.days).to_numpy(), g.date) for s, g in fut.items() if s not in F.INDEX}).sort_index()
    G = G.where(G.abs() < 1)
    first = pd.Series(G.index, G.index).groupby(G.index.to_period("M")).first()
    if first.iloc[0] != G.index[0] or G.index[0].day > 3:
        first = first.iloc[1:]
    top = {n: z.rank(axis=1, ascending=False).loc[first] for n, z in (("f1day", G), ("f3day", G.rolling(3, min_periods=2).median()))}
    nxt = ctx.next_session()
    for s, g in fut.items():
        for tf in {k[3] for k in cells}:
            b = g if tf == "1d" else F.weekly(g)
            if tf == "1w" and nxt.to_period("W-FRI") == b.date.iloc[-1].to_period("W-FRI"):
                b = b.iloc[:-1]
            scale = float(g.raw.iloc[-1] / g.c.iloc[-1])
            df = pd.DataFrame({"Open": b.o * scale, "High": b.h * scale, "Low": b.l * scale, "Close": b.c * scale, "Volume": b.vol}).set_axis(pd.DatetimeIndex(b.date))
            f = Frame(s + " future", df, ctx.start if tf == "1d" else pd.Timestamp(ctx.start) + pd.Timedelta(days=1), tf)
            x = argparse.Namespace(**{k: b[k].to_numpy(float) for k in "ohlc"}, v=b.vol.to_numpy(float), oi=b.oi.to_numpy(float), n=len(b))
            sides = dict(F.payoff(x)) if any(k[0] == "herrick" and k[3] == tf for k in cells) else {}
            if s not in F.INDEX and tf == "1d":
                sides[("rollreturn", "control", "fall")] = ((b.date.isin(first).to_numpy(), 1),)
                for n, rk in top.items():
                    for many in (5, 10, 20):
                        sides[("rollreturn", "highest", f"{n}_n{many}")] = ((b.date.isin(rk.index[rk[s] <= many]).to_numpy(), 1),)
            atr, no = ctx.m_atr(f), np.zeros(len(f.df), bool)
            for key, some in sides.items():
                mine = cells.get((*key, tf, s in F.INDEX), ())
                for on, way in some if mine else ():
                    sig = f.mask(np.r_[on, np.zeros(PAD, bool)])
                    if sig.any():
                        for t, d, k, ex, hold, cost in mine:
                            if (d == "long") == (way > 0):
                                _book_walk(ctx, f, {"sig": np.where(sig, way, 0), "atr": atr, "eod": no, "xl": no, "xs": no}, t, d, k, ex, hold, cost)


@adapter("spread_pairs")
def a_spread_pairs(ctx, want):
    """B-443 / B-444: a sector index against NIFTY, Brent against WTI: in at the close, out at the mean, at the stop (2 deviations further) or
    after 61 days; futures cost 0.35% for both legs."""
    import market_history as mh
    names = {"brent_wti": ("BZ=F", "CL=F"), **{f"nifty_{x.lower()}": ("^CNX" + x, "^NSEI") for x in ("AUTO", "IT", "METAL")}}
    d = mh.load("idx1d", sorted({s for p in names.values() for s in p}), None, f"{ctx.day:%Y-%m-%d}")
    px = {s: g.set_index("ts")["c"].sort_index() for s, g in d.groupby("sym")}
    for tag in sorted(want):
        _f, pair, _d, _tf, p, _v = tag.split("__")
        look, z0 = int(p.split("_")[0][4:]), float(p.split("_z")[1].replace("d", "."))
        a, b = names[pair]
        t = pd.concat([np.log(px[a][px[a] > 0]), np.log(px[b][px[b] > 0])], axis=1).dropna()
        y, x = t.iloc[:, 0], t.iloc[:, 1]
        vx, vy, cv = x.rolling(look).var(), y.rolling(look).var(), y.rolling(look).cov(x)
        beta = (cv / vx).clip(.1, 5)
        sd = np.sqrt((vy - 2 * beta * cv + beta ** 2 * vx).clip(lower=1e-12)).to_numpy()
        mu = (y.rolling(look).mean() - beta * x.rolling(look).mean()).to_numpy()
        Y, X, B = y.to_numpy(), x.to_numpy(), beta.to_numpy()
        z, i, n = (Y - B * X - mu) / sd, look * 2, len(Y)
        while i < n:
            if not np.isfinite(z[i]) or not z0 <= abs(z[i]) <= z0 + 1:
                i += 1
                continue
            side, out = -np.sign(z[i]), None
            for j in range(i + 1, min(n, i + 62)):
                zz = side * (Y[j] - B[i] * X[j] - mu[i]) / sd[i]
                if zz >= 0 or zz < -(z0 + 2) or j == i + 61:
                    out = "mean" if zz >= 0 else "stop" if zz < -(z0 + 2) else "time"
                    break
            if f"{t.index[i]:%Y-%m-%d}" >= ctx.start:
                j = j if out else n - 1
                g = side * ((np.exp(Y[j] - Y[i]) - 1) - B[i] * (np.exp(X[j] - X[i]) - 1)) / (1 + B[i])
                row = {"s": f"{a}/{b}", "sd": f"{t.index[i]:%Y-%m-%d}", "e": f"{t.index[i]:%Y-%m-%d}", "ep": round(float(np.exp(Y[i])), 2), "d": int(side),
                       "st": round(float(np.exp(mu[i] + B[i] * X[i] - side * (z0 + 2) * sd[i])), 2), "g": round((float(g) - .0035 + ctx.cost) * 100, 3)}
                ctx.trades[tag].append({**row, **({"x": f"{t.index[j]:%Y-%m-%d}", "r": out} if out else {})})
            if not out:
                break
            i = j + 1


def load(m, day, start, years=3.2):
    import market_history as mh
    live = [s for s in m.NSE_FULL_UNIVERSE if s.endswith(".NS")]
    names = sorted(set(m._load_nse_universe_from_file()) | set(live))
    d = mh.load("1d", names, f"{pd.Timestamp(day) - pd.Timedelta(days=int(365.25 * 6.2)):%Y-%m-%d}", day)
    d = d.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
    bars, splits = {}, {}
    for s, g in d.groupby("sym", sort=True):
        g = g.set_index("ts").sort_index()
        x = g[COLS].dropna()
        x = x[(x > 0).all(axis=1) | ((x[COLS[:4]] > 0).all(axis=1))]
        if len(x) >= 60:
            bars[s] = x
            if (g["split"] > 0).any():
                splits[s] = g["split"][g["split"] > 0]
    ix = mh.load("idx1d", ["^NSEI", "^INDIAVIX"], None, day)
    ref = {s: g.set_index("ts")["c"].sort_index() for s, g in ix.groupby("sym")}
    c = Ctx(m, day, start, bars, ref["^NSEI"], ref["^INDIAVIX"], live)
    h = mh.load("1d", live, None, day)
    c.splits, c.first_day = splits, h.groupby("sym")["ts"].min().to_dict()
    return c


KEEP_DAYS = 90   # closed trades older than this are kept as sums only
KEEP_DAYS_FNO = 5   # same: about 4,000 option trades a day


def run_one(name):
    """One adapter in its own process: (name, trades, errors, seconds, failure)."""
    ctx, by = _RUN
    ctx.trades, ctx.errors, t0, bad = collections.defaultdict(list), collections.Counter(), time.time(), None
    try:
        ctx.seen = set()
        ADAPTERS[name](ctx, set(by[name]))
        lost = set(by[name]) - ctx.seen if ctx.seen else ()   # adapters that note what they matched
        if lost:
            raise KeyError(f"{len(lost)} rules not known to the harness, like {min(lost)}")
    except Exception as e:  # noqa: BLE001 - one group must not cost the others; the file names it
        import traceback
        traceback.print_exc()
        bad = f"{type(e).__name__}: {str(e)[:150]}"
    return name, dict(ctx.trades), dict(ctx.errors), round(time.time() - t0, 1), bad


def rows_of(ctx, trades, tags):
    """The file: first line = what it is, then one line per rule, last line = how many there were."""
    cut = f"{ctx.day - pd.Timedelta(days=KEEP_DAYS):%Y-%m-%d}"
    near = f"{ctx.day - pd.Timedelta(days=KEEP_DAYS_FNO):%Y-%m-%d}"
    goes_in, lines = set(), []
    for t in sorted(tags):
        old, keep = [0, 0, 0.0, 0.0], []
        for r in sorted(trades.get(t, ()), key=lambda r: (r["e"], r["s"])):
            if r.get("new") and r["s"] in ctx.live:
                goes_in.add(r["s"])
            if r.get("x", "9") < (near if "t" in r else cut):
                net = r["g"] - 100 * ctx.cost
                old = [old[0] + 1, old[1] + (net > 0), old[2] + max(net, 0.0), old[3] + max(-net, 0.0)]
            else:
                keep.append(r)
        lines.append({"tag": t, "t": keep, **({"old": [old[0], old[1], round(old[2], 3), round(old[3], 3)]} if old[0] else {})})
    splits = {s: [[f"{d:%Y-%m-%d}", float(k)] for d, k in x.items() if f"{d:%Y-%m-%d}" >= ctx.start] for s, x in ctx.splits.items()}
    head = {"day": f"{ctx.day:%Y-%m-%d}", "next": f"{ctx.next_session():%Y-%m-%d}", "start": ctx.start, "tags": len(lines), "goes_in": sorted(goes_in),
            "splits": {s: x for s, x in splits.items() if x and s in ctx.live}}
    return head, lines


def prune(store, keep=20):
    """Only the newest `keep` day files stay in the release."""
    mine = sorted(n for n in store.assets() if re.fullmatch(r"share_paper_\d{4}-\d\d-\d\d\.json\.gz", n))
    for n in mine[:-keep]:
        store.gh("api", "-X", "DELETE", f"repos/{store.repo}/releases/assets/{store.assets()[n][0]}")


def last_session(m, now):
    """The last trading day whose session is over."""
    d = now.date()
    while not m._nse_regular_trading_day(d) or (d == now.date() and now.hour < 16):
        d -= dt.timedelta(days=1)
    return f"{d:%Y-%m-%d}"


def fast_sizes(tags):
    """The candle sizes under a day in these tags. B-2327: a tag without four parts (idea4_no_target) trades daily candles."""
    return sorted({p[3] for p in (t.split("__") for t in tags) if len(p) > 3} & set(FAST))


def main_cli(argv=None):
    global _RUN
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="{day} in the name is replaced by the trading day")
    ap.add_argument("--only", default="")
    ap.add_argument("--day", default="")
    ap.add_argument("--start", default=START)
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--fno-dir", default="", help="folder of the minute tape and of finished option days; without it they are fetched")
    a = ap.parse_args(argv)
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    import main as m
    t0 = time.time()
    by = json.load(open(TAGS_FILE))["adapters"]
    names = a.only.split(",") if a.only else sorted(by, key=lambda n: -len(by[n]))
    ctx = load(m, a.day or last_session(m, m.ist_now()), a.start)
    print(f"candles of {len(ctx.bars)} stocks to {ctx.day:%Y-%m-%d}, {time.time() - t0:.0f} s", flush=True)
    fresh = sum(b.index[-1] == ctx.day for s, b in ctx.bars.items() if s in set(ctx.live))
    if fresh < 0.5 * len(ctx.live):  # B-2251: was 0.8; on 30-Dec-2026 Yahoo never brought 63 of 250 candles. A stock without one has no signal that day.
        print(f"::error::only {fresh} of {len(ctx.live)} stocks have a candle of {ctx.day:%Y-%m-%d}: nothing published")
        return 1
    import tempfile
    ctx.fno_dir, ctx.store = a.fno_dir or tempfile.mkdtemp(), None
    if a.publish:
        from market_history_collect import ReleaseStore
        ctx.store = ReleaseStore()
    for tf in fast_sizes(t for n in names for t in by[n]):   # read once, before the processes split
        try:
            ctx.fast(tf)
        except ValueError as e:
            print(f"::error::{e}")
    _RUN = (ctx, by)
    if a.procs > 1:
        import multiprocessing as mp
        with mp.get_context("fork").Pool(a.procs, maxtasksperchild=1) as pool:
            got = list(pool.imap_unordered(run_one, names, chunksize=1))
    else:
        got = [run_one(n) for n in names]
    trades, failed, took = {}, {}, {}
    for name, tr, errs, sec, bad in sorted(got):
        trades.update(tr)
        took[name] = sec
        if bad:
            failed[name] = bad
        print(f"{name}: {len(by[name])} rules, {len(tr)} with trades, {sum(map(len, tr.values()))} trades, {sec} s {bad or ''} {errs or ''}", flush=True)
    known = [t for n in names for t in by[n]]
    head, lines = rows_of(ctx, trades, known + sorted(t for t in trades if t.endswith("__sold")))  # View 6 seller twins: not a rule of their own
    head["failed"] = failed
    out = a.out.replace("{day}", head["day"])
    with open(out, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:   # same candles, same bytes
        for d in (head, *lines, {"end": len(lines)}):
            f.write((json.dumps(d, separators=(",", ":")) + "\n").encode())
    print(f"{out}: {os.path.getsize(out) / 1e6:.2f} MB, {len(lines)} rules, {len(head['goes_in'])} stocks go in on {head['next']}, {time.time() - t0:.0f} s", flush=True)
    if a.publish:
        import share_paper
        ctx.store.put(os.path.abspath(out), share_paper.ASSET.format(day=head["day"]))
        prune(ctx.store)
        print("published")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main_cli())
