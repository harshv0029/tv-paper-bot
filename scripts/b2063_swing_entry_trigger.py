"""B-2063 research (user 2026-12-19 "Try it"): does an intraday level trigger improve the entry of PASSING
daily O'Neil swing signals?

Signals: scripts/oneil_research.entry_signals on 1d bars (Yahoo, full NSE universe for the RS rank,
main._load_nse_universe_from_file()). Only signals whose entry day (t+1) is inside the 5m archive
(docs/intraday/5m, 2026-07-16 .. 2026-12-17) are used, so every entry variant sees the SAME signal set.

Entry variants on day t+1 (5m bars; first 15m candle = 09:15-09:30):
  open   : buy at the daily open (current research/live rule, baseline)
  or15   : first 5m close above the first 15m candle high
  pdh    : first 5m close above the signal day's high (previous-day high)
  both   : first 5m close above max(first 15m high, previous-day high)
  windows: w1030 (trigger by 10:30) / w1510 (by 15:10). No trigger = no trade (counted as skipped).
Stops: atr3 = entry - 3 x ATR14(t) (as the passing tags); lvl = first 15m candle low (open baseline: n/a).
Exits: hold 20/40/60 daily bars (timeout at close), stop live intraday on the entry day (5m) and daily after.
0.8% round-trip cost (main.ROUND_TRIP_COST_PCT). Long side only (the passing O'Neil families are long).
Output: docs/b2063_swing_entry_trigger.json + a printed table. Research only: no orders, no Render, no Kotak.
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("PATTERNS", "0")
import oneil_research as orr  # noqa: E402

FAMS = {("oneil_pivot", "breakout", "long", 0.10, "none"), ("oneil_pivot", "breakout", "long", 0.10, "80"),
        ("oneil_newhigh", "first", "long", None, "none"), ("oneil_newhigh", "first", "long", None, "80"),
        ("oneil_rsscreen", "top", "long", None, "90"), ("oneil_flatbase", "breakout", "long", 0.10, "none")}
HOLDS = (20, 40, 60)
WINS = (("w1030", "10:30"), ("w1510", "15:10"))


def load_5m():
    days = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "docs", "intraday", "5m", "*.csv.gz"))):
        d = pd.read_csv(f)
        d["t"] = d.ts.str[11:16]
        days[os.path.basename(f)[:10]] = {s: g.sort_values("ts") for s, g in d.groupby("sym")}
    return days


def trigger(bars, kind, pdh, win_end):
    """(entry_px, or_low, idx) of the first 5m close beyond the level, else None."""
    orb = bars[bars.t < "09:30"]
    if orb.empty:
        return None
    orh, orl = orb.h.max(), orb.l.min()
    lvl = {"or15": orh, "pdh": pdh, "both": max(orh, pdh)}[kind]
    rest = bars[(bars.t >= "09:30") & (bars.t <= win_end)]
    hit = rest[rest.c > lvl]
    if hit.empty:
        return None
    i = bars.index.get_loc(hit.index[0])
    return float(hit.c.iloc[0]), float(orl), i


def run_trade(ent, stop, day_bars_after, e, h, l, c, o, hold, cost):
    """Entry-day remainder on 5m, then daily bars e+1 .. e+hold-1. Returns net return or None."""
    last = e + hold - 1
    if last >= len(c):
        return None
    if day_bars_after is not None and len(day_bars_after):
        lo = day_bars_after.l.values
        if (lo <= stop).any():
            return (stop / ent - 1) - cost
    for j in range(e + 1, last + 1):
        if l[j] <= stop:
            return (min(stop, o[j]) / ent - 1) - cost
    return (c[last] / ent - 1) - cost


def main():
    import yfinance as yf
    import main as app
    cost = app.ROUND_TRIP_COST_PCT / 100.0
    cfg = orr.CFG["1d"]
    days5 = load_5m()
    dates5 = sorted(days5)
    syms5 = set().union(*[set(v) for v in days5.values()])
    uni = app._load_nse_universe_from_file()
    print("universe", len(uni), "5m symbols", len(syms5), flush=True)
    data = {}
    for b0 in range(0, len(uni), 100):
        batch = uni[b0:b0 + 100]
        try:
            d = yf.download(batch, period="3y", interval="1d", group_by="ticker", auto_adjust=False,
                            progress=False, threads=True)
        except Exception as ex:  # noqa: BLE001
            print("batch fail", b0, ex, flush=True)
            continue
        for s in batch:
            try:
                df = d[s].dropna(subset=["Close"]) if len(batch) > 1 else d.dropna(subset=["Close"])
                df = orr.clean_bars(df[["Open", "High", "Low", "Close", "Volume"]].dropna())
            except Exception:  # noqa: BLE001
                continue
            if len(df) >= cfg["min_bars"]:
                data[s] = df
        print("downloaded", b0, "kept", len(data), flush=True)
    closes = pd.DataFrame({s: df["Close"] for s, df in data.items()})
    rs_all = orr.rs_rank_matrix(closes, cfg["rs_lb"])
    res, skipped, nsig = {}, {}, {}
    for s in sorted(syms5 & set(data)):
        df = data[s]
        o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
        v = df["Volume"].to_numpy(float)
        dstr = [str(x)[:10] for x in df.index]
        rs = rs_all[s].reindex(df.index).to_numpy(float)
        atr = orr.atr_arr(h, l, c)
        sigs = orr.entry_signals(o, h, l, c, v, rs, cfg)
        for key in FAMS:
            sg = sigs.get(key)
            if sg is None:
                continue
            fam = f"{key[0]}__{key[1]}__rs{key[4]}" + (f"_chase{int(key[3] * 100)}" if key[3] else "")
            for t in np.flatnonzero(sg):
                e = t + 1
                if e >= len(c) or dstr[e] not in days5 or np.isnan(atr[t]) or atr[t] <= 0:
                    continue
                bars = days5[dstr[e]].get(s)
                if bars is None or bars.empty:
                    continue
                bars = bars.reset_index(drop=True)
                nsig[fam] = nsig.get(fam, 0) + 1
                for hold in HOLDS:
                    ent = o[e]
                    r = run_trade(ent, ent - 3 * atr[t], bars, e, h, l, c, o, hold, cost)
                    if r is not None:
                        res.setdefault((fam, "open", "all", "atr3", hold), []).append(r)
                    for kind in ("or15", "pdh", "both"):
                        for wn, we in WINS:
                            tg = trigger(bars, kind, h[t], we)
                            if tg is None:
                                k = (fam, kind, wn)
                                skipped[k] = skipped.get(k, 0) + 1 / len(HOLDS)
                                continue
                            ent2, orl, i = tg
                            after = bars.iloc[i + 1:]
                            for sk, stop in (("atr3", ent2 - 3 * atr[t]), ("lvl", orl)):
                                if stop >= ent2:
                                    continue
                                r = run_trade(ent2, stop, after, e, h, l, c, o, hold, cost)
                                if r is not None:
                                    res.setdefault((fam, kind, wn, sk, hold), []).append(r)
    rows = []
    for (fam, kind, wn, sk, hold), v in res.items():
        v = np.array(v)
        w, lo = v[v > 0].sum(), -v[v < 0].sum()
        rows.append(dict(family=fam, entry=kind, window=wn, stop=sk, hold=hold, n=len(v),
                         pfnet=round(w / lo, 3) if lo else 99.0, avg_net_pct=round(v.mean() * 100, 3),
                         win_pct=round((v > 0).mean() * 100, 1),
                         ret_per_day_pct=round(v.mean() * 100 / hold, 4),
                         skipped=int(round(skipped.get((fam, kind, wn), 0)))))
    rows.sort(key=lambda r: (r["family"], r["hold"], r["stop"], r["entry"], r["window"]))
    out = os.path.join(ROOT, "docs", "b2063_swing_entry_trigger.json")
    json.dump({"ref": "B-2063 (2026-12-19)", "signals": nsig, "archive": [dates5[0], dates5[-1]], "rows": rows},
              open(out, "w"), indent=0)
    print("signals per family", nsig)
    print("family | entry | window | stop | hold | n | PFnet | avg net % | win % | ret/day % | skipped")
    for r in rows:
        print(" | ".join(str(r[k]) for k in ("family", "entry", "window", "stop", "hold", "n", "pfnet",
                                              "avg_net_pct", "win_pct", "ret_per_day_pct", "skipped")))


if __name__ == "__main__":
    main()
