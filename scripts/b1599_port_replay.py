"""B-1599 (also B-1536, B-1586, B-1587, B-1665, B-1667, B-1668): replay of researched rules that had PFnet > 1.00 only in
their own research harness, on the stored data (market_history.py) with main.py's stops and exits (scripts/store_replay.py).
RESEARCH ONLY: nothing here is imported by the bot.

The entry and state-exit rules are the research detectors themselves, not a rewrite:
  consol tri_asc / tri_sym, bars quiet_wild, trendline channel   scripts/elder_patterns_research.py (B-1599)
  gaps breakaway / continuation / exhaust_fade / common_fade     scripts/elder_macd_dirgap_research.py (B-1536)
  osc reversal (RSI 14 leaves an extreme)                        scripts/elder_batch3_research.py (B-1665)
  chan_tsm lookback_sign                                         scripts/chan_research.py (B-1586)
  chan_vwma band                                                 scripts/chan_ext_research.py (B-1587)
  brk20 roomgate: close beyond the last 20 bars while the 60-bar extreme is still rr x k ATR away (B-1667; the rule of
      main.brk20_min_rr_entry_signal, tests hold the two equal)
  dip / brk20 month: scripts/douglas_trade_mgmt_research BASES, entries only in one calendar month (B-1668); m0 = every month
  chan_kalman band on 5m / 15m bars, flat by 15:15 IST (B-1503: the exits of the intraday cells had only one setting)
  vcp / order_block / volume_profile base and room gate (B-1534): the bot's own entry functions called bar by bar (scripts/
      swing_min_rr_research.signal_bars), long only for the last two (the bot has no short version)
  chan_kalman band on 1h bars, held over nights (B-1502)
  struct (B-1585): the same two base entries, closed on a structure break instead of the 13-bar average: none = no rule exit;
      low5 / low10 = close beyond the lowest low (highest high) of the last 5 / 10 bars; swing = a lower high followed by a
      close under the last swing low (3 bars each side, known 3 bars later), mirrored for shorts
Every rule is one run of store_replay.run_fast (all stops x exits, one position per stock, signal at the close, next open).
Usage: python3 scripts/b1599_port_replay.py --tf 1d --families consol,bars --out r.json [--limit 50]"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import book789  # noqa: E402
import chan_ext_research as CX  # noqa: E402
import chan_research as CR  # noqa: E402
import douglas_trade_mgmt_research as DM  # noqa: E402
import elder_batch3_research as B3  # noqa: E402
import elder_macd_dirgap_research as MG  # noqa: E402
import elder_patterns_research as EP  # noqa: E402
import store_replay as SR  # noqa: E402
import unwired_rules as U  # noqa: E402

SPLIT = {"1d": "2024-01-01", "4h": "2025-07-01", "1h": "2025-07-01", "5m": "2026-11-16", "15m": "2026-11-16"}
SR.SOURCE.setdefault("15m", "5m")  # the store keeps 5m bars; 15m is built from them


def to_15m(df):
    d = df.resample("15min", origin="start_day").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
    return d.dropna(subset=["Open"])


def _pack(sig, df):
    """research signal dict -> (sig, xl, xs); a bar that says both long and short is no signal."""
    lo, sh = np.asarray(sig["long"], bool), np.asarray(sig["short"], bool)
    n = len(df)
    xl, xs = (np.asarray(sig.get(k) if sig.get(k) is not None else np.zeros(n), bool) for k in ("exit_long", "exit_short"))
    return lo.astype(int) - sh.astype(int), xl, xs


def roomgate(df, rr, k):
    h, l, c = (df[x] for x in ("High", "Low", "Close"))
    atr = U.atr14(h.to_numpy(float), l.to_numpy(float), c.to_numpy(float))
    up = (c > h.shift(1).rolling(20).max()) & (h.shift(1).rolling(60).max() - c >= rr * k * atr)
    dn = (c < l.shift(1).rolling(20).min()) & (c - l.shift(1).rolling(60).min() >= rr * k * atr)
    return {"long": up, "short": dn}


def line_fit(x, n):
    """Rolling least-squares line over n values: (slope per bar, value at the last bar), as np.polyfit on every window."""
    t = np.arange(n) - (n - 1) / 2.0
    y = np.asarray(x, float)
    slope, last = np.full(len(y), np.nan), np.full(len(y), np.nan)
    if len(y) >= n:
        w = np.lib.stride_tricks.sliding_window_view(y, n)
        slope[n - 1:] = w @ t / (t @ t)
        last[n - 1:] = w.mean(axis=1) + slope[n - 1:] * (n - 1) / 2.0
    return slope, last


def triangle(df, kind, vol, look=20, tol=0.02):
    """elder_patterns_research.d_triangle with the rolling line fits done at once (tests hold the two equal)."""
    h, l, c, v = df["High"], df["Low"], df["Close"], df["Volume"]
    sh, sl = (pd.Series(line_fit(x, look)[0], df.index) * look / x.rolling(look).mean() for x in (h, l))
    shape = (sh.abs() < tol) & (sl > tol) if kind == "asc" else (sh < -tol) & (sl > tol)
    ent = shape & (c > h.shift(1).rolling(look).max())
    if vol:
        ent = ent & (v >= 1.5 * v.shift(1).rolling(5).mean())
    return ent, EP._exit_ema(df)


def channel(df, look=30, zone=0.25):
    """elder_patterns_research.d_channel, same remark."""
    c = df["Close"]
    slope, last = (pd.Series(x, df.index) for x in line_fit(c, look))
    sd = c.rolling(look).std()
    pos = (c - (last - 2 * sd)) / (4 * sd).replace(0, np.nan)
    return (slope > 0) & (pos <= zone) & (c > c.shift(1)), pos >= 0.9


def _sign(s, z=None):
    d = {"long": s > 0, "short": s < 0}
    if z is not None:
        d.update(exit_long=z >= 0, exit_short=z <= 0)
    return d


def _month(base, m):
    def f(df):
        s = dict(DM.BASES[base](df))
        if m:
            on = pd.DatetimeIndex(df.index).month.to_numpy() == m
            s["long"], s["short"] = np.asarray(s["long"], bool) & on, np.asarray(s["short"], bool) & on
        return s
    return f


def _swing_break(c, h, l, w=3):
    """True where the close is under the last known swing low while the last known swing high is lower than the one before."""
    n = len(c)
    hi, lo = pd.Series(h).rolling(2 * w + 1).max().to_numpy(), pd.Series(l).rolling(2 * w + 1).min().to_numpy()
    out, low, h1, h2 = np.zeros(n, bool), np.nan, np.nan, np.nan
    for i in range(2 * w, n):
        p = i - w  # the pivot bar, known only now
        if h[p] == hi[i]:
            h1, h2 = h[p], h1
        if l[p] == lo[i]:
            low = l[p]
        out[i] = c[i] < low and h1 < h2
    return out


def _struct(base, kind):
    def f(df):
        s = dict(DM.BASES[base](df))
        h, l, c = (df[x].to_numpy(float) for x in ("High", "Low", "Close"))
        if kind == "none":
            xl = xs = np.zeros(len(c), bool)
        elif kind == "swing":
            xl, xs = _swing_break(c, h, l), _swing_break(-c, -l, -h)
        else:
            n = int(kind[3:])
            xl = c < pd.Series(l).shift(1).rolling(n).min().to_numpy()
            xs = c > pd.Series(h).shift(1).rolling(n).max().to_numpy()
        s["exit_long"], s["exit_short"] = xl, xs
        return s
    return f


def _vwma(lk, z):
    want = {"hold": lk, "lk": lk, "z": CX.kf(z)}

    def f(df):
        for _f, _v, p, s, _h, xl, xs in CX.vwma_cells(df["Close"].to_numpy(float), df["Volume"].to_numpy(float), "1d"):
            if p == want:
                return {"long": s > 0, "short": s < 0, "exit_long": xl, "exit_short": xs}
        raise KeyError(want)
    return f


_KAL = {}


def _kalman(ve, z):
    def f(df):  # chan_ext_research.kalman_cells, the filter run once per stock (tests hold the two equal)
        if (id(df), ve) not in _KAL:
            _KAL[(id(df), ve)] = (df, *(x.astype("float32") for x in CX.kalman_band(np.log(df["Close"].to_numpy(float)), 1e-4, ve)))
        _df, err, sq = _KAL[(id(df), ve)]
        return {"long": err < -z * sq, "short": err > z * sq, "exit_long": err >= 0, "exit_short": err <= 0}
    return f


_SIG = {}


def _botrule(entry, rr, k):
    """Entry bars from the real main.py function; rr > 0 keeps those whose 60-bar extreme is still rr x k ATR away."""
    def f(df):
        import main as bot
        import swing_min_rr_research as SM
        key = (entry, id(df))
        if key not in _SIG:
            # no short twin in main.py for order_block / volume_profile: signal_bars runs the buy function on the mirrored candles
            _SIG[key] = (df, SM.signal_bars(df, entry, "long", bot), SM.signal_bars(df, entry, "short", bot))
        _df, lo, sh = _SIG[key]
        if rr:
            h, l, c = (df[x] for x in ("High", "Low", "Close"))
            need = rr * k * U.atr14(h.to_numpy(float), l.to_numpy(float), c.to_numpy(float))
            lo = lo & (h.shift(1).rolling(60).max() - c >= need).to_numpy()
            sh = sh & (c - l.shift(1).rolling(60).min() >= need).to_numpy()
        return {"long": lo, "short": sh}
    return f


def rules(tf):
    """(family, variant, params, hold, fn(df) -> signal dict)."""
    if tf in ("5m", "15m"):
        for ve in (1e-3, 1e-4):
            for z in (1.0, 2.0):
                yield "chan_kalman", "band", {"ve": CX.kf(ve * 1e4) + "e4", "z": z}, 40, _kalman(ve, z)
        return
    for kind in ("asc", "sym"):
        for vol in (0, 1):
            yield "consol", f"tri_{kind}", {"vol": vol}, 30, EP.both(lambda d, a=kind, b=vol: triangle(d, a, b))
    for zone in (0.25, 0.5):
        yield "trendline", "channel", {"zone": zone}, 30, EP.both(lambda d, z=zone: channel(d, 30, z))
    for var, p, fn, _m in EP.variant_specs("bars"):
        if var == "quiet_wild":
            yield "bars", var, p, 30, fn
    for var, p, fn, _m in MG.variant_specs("gaps"):
        yield "gaps", var, p, 30, fn
    for lo, hi in ((20, 80), (30, 70)):
        yield "osc", "reversal", {"osc": "rsi", "lo": lo, "hi": hi}, 30, lambda d, a=lo, b=hi: B3.v_reversal(d, "rsi", a, b)
    for lb in (20, 60, 120) if tf == "1d" else (50, 150, 300):
        for hold in (5, 25):
            yield "chan_tsm", "lookback_sign", {"lb": lb}, hold, lambda d, n=lb: _sign(CR.sig_tsm(d["Close"].to_numpy(float), n))
    for lk in (20, 50):
        for z in (1.5, 2.5):
            yield "chan_vwma", "band", {"lk": lk, "z": z}, lk, _vwma(lk, z)
    for rr in (2, 3, 4):
        for k in (1.5, 3):
            yield "brk20", "roomgate", {"rr": rr, "rk": k}, 30, lambda d, a=rr, b=k: roomgate(d, a, b)
    for base in ("dip", "brk20"):
        for m in range(13):
            yield f"{base}_month", "m", {"m": m}, 30, _month(base, m)


    if tf == "1h":
        for z in (1.0, 2.0):
            yield "chan_kalman", "band", {"ve": "10d0e4", "z": z}, 40, _kalman(1e-3, z)
    if tf in ("1d", "1h"):  # 1h: the swingminrr research had cells above 1 there too (B-1534)
        for entry in ("minervini_vcp", "order_block", "volume_profile"):
            for rr, k in ((0, 0), (3, 3), (4, 3), (3, 1.5), (4, 1.5)):
                yield f"{entry}_port", "gate" if rr else "base", {"rr": rr, "rk": k}, 30, _botrule(entry, rr, k)
    for base in ("dip", "brk20"):
        for kind in ("none", "low5", "low10", "swing"):
            yield f"{base}_struct", kind, {}, 30, _struct(base, kind)


def precompute(df, fn, tf="1d"):
    sig, xl, xs = _pack(fn(df), df)
    n = len(df)
    eod = np.zeros(n, bool)
    if tf in ("5m", "15m"):  # closed at the end of the bar that ends 15:15 IST or later, and on a day's last bar
        day = pd.DatetimeIndex(df.index)
        day = day if day.tz is None else day.tz_convert("Asia/Kolkata")
        last = np.r_[day.normalize()[1:] != day.normalize()[:-1], True]
        eod = np.asarray(last | (day.hour * 60 + day.minute + int(tf[:-1]) >= 15 * 60 + 15))
    return {"sig": sig, "xl": xl, "xs": xs, "eod": eod,
            "atr": U.atr14(*(df[x].to_numpy(float) for x in ("High", "Low", "Close")))}


def tag(fam, var, d, tf, p, hold, k, ex):
    q = {**{a: str(b).replace(".", "d") for a, b in p.items()}, "atr": book789.kf(float(k)), "exit": ex, "hold": hold}
    return f"{fam}__{var}_mr__{d}__{tf}__" + "_".join(f"{a}{q[a]}" for a in sorted(q)) + "__v1"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", choices=("1d", "4h", "1h", "15m", "5m"), default="1d")
    ap.add_argument("--families", default="")
    ap.add_argument("--limit", default="0")
    ap.add_argument("--universe", choices=("full", "live"), default="full", help="live = the stocks the bot scans")
    ap.add_argument("--grid", choices=("ext", "base"), default="ext", help="base = 3 stops x 3 exits, for a quick look")
    ap.add_argument("--cost", default="", help="round trip %%, default the bot's 0.8")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    import main as bot
    want = set(filter(None, a.families.split(",")))
    base = ["--set", "unwired", "--fast", "--tf", a.tf, "--oos-from", SPLIT[a.tf], "--limit", a.limit, "--universe", a.universe, "--raw", "--out", a.out]
    if a.cost:
        base += ["--cost", a.cost]
    if a.tf != "1d":
        base += ["--start", "2024-01-01"]
    real_frames, cache = SR.frames, []
    out = {"meta": None, "acc": {}}
    for fam, var, p, hold, fn in rules(a.tf):
        if want and fam not in want:
            continue

        def specs(_main, _set, tf, _families, _grid, r=(fam, var, p, hold, fn)):
            yield (lambda d, k, ex: tag(r[0], r[1], d, tf, r[2], r[3], k, ex), lambda df, ref: precompute(df, r[4], tf), r[3])

        def frames(*args):
            if not cache:
                for s, df, bad in real_frames(*args):
                    if a.tf == "15m":
                        df = to_15m(df)
                        bad = SR.bad_bars(df)
                    cache.append((s, df, bad))
                    yield cache[-1]
            else:
                yield from cache
        SR.specs, SR.frames = specs, frames
        part = SR.main_cli(base + ["--grid", "base" if fam.endswith("_month") else a.grid])
        out["acc"].update(part["acc"])
        out["meta"] = part["meta"]
    rows = SR.summary(out["acc"], a.tf)
    meta = dict(out["meta"], cost=float(a.cost or bot.ROUND_TRIP_COST_PCT), script="scripts/b1599_port_replay.py")
    json.dump({"meta": meta, "rows": rows}, open(a.out, "w"))
    groups = {}
    for r in rows:
        f = r["tag"].split("__")
        par = "_".join(x for x in f[4].split("_") if not x.startswith(("atr", "exit")))
        groups.setdefault((f[0], f[1], f[2], par), []).append(r)
    for g, rs in sorted(groups.items()):
        big = [r for r in rs if r["metrics"]["n"] >= 50] or rs
        b = max(big, key=lambda r: r["metrics"]["pfnet"] or 0)
        m = b["metrics"]
        print("|".join(g), "cells", len(rs), ">1:", sum((r["metrics"]["pfnet"] or 0) > 1 and r["metrics"]["n"] >= 50 for r in rs),
              "both halves >1:", sum((r["metrics"]["is"]["pfnet"] or 0) > 1 and (r["metrics"]["oos"]["pfnet"] or 0) > 1 for r in rs),
              "best", b["tag"].split("__")[4], "PFnet", m["pfnet"], "n", m["n"], "later", m["oos"]["pfnet"], "fit", m["fit"]["n"], m["fit"]["pfnet"],
              "Rs1-10cr", m["t_mid"]["pfnet"], ">10cr", m["t_high"]["pfnet"], "%/day", m["ret_per_day_pct"], flush=True)


if __name__ == "__main__":
    main()
