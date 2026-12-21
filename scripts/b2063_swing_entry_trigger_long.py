"""B-2063 long-history re-run (user 2026-12-19 "re run on longer duration" / "Yes").

Same passing daily O'Neil signals as scripts/b2063_swing_entry_trigger.py (oneil_research.entry_signals, 1d,
full NSE universe for the RS rank), over longer history:

Part A (daily, 5y): entry day e = t+1.
  open      : buy at o[e] (baseline)
  pdhstop   : buy-stop at the signal day's high (PDH): fill at o[e] if it gaps above, else at PDH if h[e] >= PDH,
              else no trade (skipped)
  pdhstop_g2: as pdhstop but skip a gap open more than 2% above PDH
  stops     : atr3 = entry - 3 x ATR14(t); pdl = signal day's low (open: atr3 only)
  Entry-day stop for a stop-entry is checked against the whole day's low (worst case: intraday order unknown).
Part B (Yahoo 60m, 730d = the longest intraday history Yahoo serves; first-hour candle stands in for the 15m):
  open / fh (close above first-hour high) / pdh (close above PDH) / both (above max of the two)
  windows by bar CLOSE time: c1115 (10:15 bar), c1215 (by 11:15 bar), c1530 (any bar)
  stops atr3 / fhl (first-hour low). Entry at the trigger bar close; rest of that day on 60m lows, then daily.
Holds 20/40/60 daily bars, timeout at close; trades whose hold runs past the data are dropped.
0.8% round trip (main.ROUND_TRIP_COST_PCT). Long only. Rows per year and 'all'.
Output docs/b2063_long.json + printed summary. Research only: no orders, no Render, no Kotak.
"""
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
HWINS = (("c1115", "10:15"), ("c1215", "11:15"), ("c1530", "15:15"))


def fam_name(key):
    return f"{key[0]}__{key[1]}__rs{key[4]}" + (f"_chase{int(key[3] * 100)}" if key[3] else "")


def daily_exit(ent, stop, e, h, l, c, o, hold, cost, day_low=None):
    """Stop checked on the entry day against day_low (None = skip), then daily bars e+1..e+hold-1."""
    last = e + hold - 1
    if last >= len(c):
        return None
    if day_low is not None and day_low <= stop:
        return (stop / ent - 1) - cost
    for j in range(e + 1, last + 1):
        if l[j] <= stop:
            return (min(stop, o[j]) / ent - 1) - cost
    return (c[last] / ent - 1) - cost


def add(res, key, year, r):
    if r is None:
        return
    res.setdefault(key + ("all",), []).append(r)
    res.setdefault(key + (year,), []).append(r)


def download(syms, period, interval, batch=100):
    import yfinance as yf
    out = {}
    for b0 in range(0, len(syms), batch):
        bs = syms[b0:b0 + batch]
        try:
            d = yf.download(bs, period=period, interval=interval, group_by="ticker", auto_adjust=False,
                            progress=False, threads=True)
        except Exception as ex:  # noqa: BLE001
            print("batch fail", interval, b0, ex, flush=True)
            continue
        for s in bs:
            try:
                df = d[s] if len(bs) > 1 else d
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
            except Exception:  # noqa: BLE001
                continue
            if len(df):
                out[s] = df
        print("downloaded", interval, b0, "kept", len(out), flush=True)
    return out


def hourly_days(df):
    """{date: DataFrame(t, h, l, c)} from a Yahoo 60m frame, IST labels."""
    idx = df.index
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("Asia/Kolkata")
    x = pd.DataFrame({"d": [str(i)[:10] for i in idx], "t": idx.strftime("%H:%M"),
                      "h": df["High"].to_numpy(float), "l": df["Low"].to_numpy(float),
                      "c": df["Close"].to_numpy(float)})
    return {d: g.reset_index(drop=True) for d, g in x.groupby("d")}


def main():
    import main as app
    cost = app.ROUND_TRIP_COST_PCT / 100.0
    cfg = orr.CFG["1d"]
    uni = app._load_nse_universe_from_file()
    raw = download(uni, "5y", "1d")
    data = {}
    for s, df in raw.items():
        df = orr.clean_bars(df)
        if len(df) >= cfg["min_bars"]:
            data[s] = df
    print("daily symbols", len(data), flush=True)
    rs_all = orr.rs_rank_matrix(pd.DataFrame({s: df["Close"] for s, df in data.items()}), cfg["rs_lb"])
    res, skipped, badpx, sigs_by_sym = {}, {}, {}, {}
    last_day = max(str(df.index[-1])[:10] for df in data.values())
    h_start = str((pd.Timestamp(last_day) - pd.Timedelta(days=725)).date())
    for s, df in data.items():
        o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
        v = df["Volume"].to_numpy(float)
        dstr = [str(x)[:10] for x in df.index]
        atr = orr.atr_arr(h, l, c)
        sigs = orr.entry_signals(o, h, l, c, v, rs_all[s].reindex(df.index).to_numpy(float), cfg)
        for key in FAMS:
            sg = sigs.get(key)
            if sg is None:
                continue
            fam = fam_name(key)
            for t in np.flatnonzero(sg):
                e = t + 1
                if e >= len(c) or np.isnan(atr[t]) or atr[t] <= 0:
                    continue
                yr = dstr[e][:4]
                if dstr[e] >= h_start:
                    sigs_by_sym.setdefault(s, []).append((fam, t))
                pdh, pdl = h[t], l[t]
                for hold in HOLDS:
                    ent = o[e]
                    add(res, ("A", fam, "open", "-", "atr3", hold), yr,
                        daily_exit(ent, ent - 3 * atr[t], e, h, l, c, o, hold, cost, l[e]))
                    for kind in ("pdhstop", "pdhstop_g2"):
                        if o[e] >= pdh:
                            if kind == "pdhstop_g2" and o[e] > pdh * 1.02:
                                skipped[("A", fam, kind, "-")] = skipped.get(("A", fam, kind, "-"), 0) + 1 / 3
                                continue
                            ent2 = o[e]
                        elif h[e] >= pdh:
                            ent2 = pdh
                        else:
                            skipped[("A", fam, kind, "-")] = skipped.get(("A", fam, kind, "-"), 0) + 1 / 3
                            continue
                        for sk, stop in (("atr3", ent2 - 3 * atr[t]), ("pdl", pdl)):
                            if stop < ent2:
                                add(res, ("A", fam, kind, "-", sk, hold), yr,
                                    daily_exit(ent2, stop, e, h, l, c, o, hold, cost, l[e]))
    print("part A done; hourly symbols", len(sigs_by_sym), "from", h_start, flush=True)
    hraw = download(sorted(sigs_by_sym), "730d", "60m", batch=50)
    for s, lst in sigs_by_sym.items():
        if s not in hraw:
            continue
        hd = hourly_days(hraw[s])
        df = data[s]
        o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
        dstr = [str(x)[:10] for x in df.index]
        atr = orr.atr_arr(h, l, c)
        for fam, t in lst:
            e = t + 1
            bars = hd.get(dstr[e])
            if bars is None or bars.empty or bars.t.iloc[0] != "09:15":
                continue
            yr = dstr[e][:4]
            fhh, fhl, pdh = bars.h.iloc[0], bars.l.iloc[0], h[t]
            for hold in HOLDS:
                ent = o[e]
                add(res, ("B", fam, "open", "-", "atr3", hold), yr,
                    daily_exit(ent, ent - 3 * atr[t], e, h, l, c, o, hold, cost, l[e]))
                for kind, lvl in (("fh", fhh), ("pdh", pdh), ("both", max(fhh, pdh))):
                    for wn, we in HWINS:
                        cand = bars[(bars.t > "09:15") & (bars.t <= we) & (bars.c > lvl)]
                        if cand.empty:
                            skipped[("B", fam, kind, wn)] = skipped.get(("B", fam, kind, wn), 0) + 1 / 3
                            continue
                        i = cand.index[0]
                        ent2 = float(bars.c.iloc[i])
                        # B-2063 fix (2026-12-20): a 60m close outside the day's daily low-high range means the
                        # hourly and daily series disagree (scale/bad bar); skip it and count it.
                        if not (l[e] * 0.995 <= ent2 <= h[e] * 1.005):
                            badpx[("B", fam, kind, wn)] = badpx.get(("B", fam, kind, wn), 0) + 1 / 3
                            continue
                        after = bars.iloc[i + 1:]
                        day_low = float(after.l.min()) if len(after) else None
                        for sk, stop in (("atr3", ent2 - 3 * atr[t]), ("fhl", fhl)):
                            if stop < ent2:
                                add(res, ("B", fam, kind, wn, sk, hold), yr,
                                    daily_exit(ent2, stop, e, h, l, c, o, hold, cost, day_low))
    rows = []
    for (part, fam, kind, wn, sk, hold, yr), v in res.items():
        v = np.array(v)
        w, lo = v[v > 0].sum(), -v[v < 0].sum()
        rows.append(dict(part=part, family=fam, entry=kind, window=wn, stop=sk, hold=hold, year=yr, n=len(v),
                         pfnet=round(w / lo, 3) if lo else 99.0, avg_net_pct=round(v.mean() * 100, 3),
                         win_pct=round((v > 0).mean() * 100, 1), ret_per_day_pct=round(v.mean() * 100 / hold, 4),
                         skipped=int(round(skipped.get((part, fam, kind, wn), 0))),
                         bad_price=int(round(badpx.get((part, fam, kind, wn), 0)))))
    rows.sort(key=lambda r: (r["part"], r["family"], r["hold"], r["stop"], r["entry"], r["window"], r["year"]))
    json.dump({"ref": "B-2063 long run 3 (2026-12-20, hourly price check)", "hourly_from": h_start, "rows": rows},
              open(os.path.join(ROOT, "docs", "b2063_long.json"), "w"), indent=0)
    print("part | family | entry | window | stop | hold | year | n | PFnet | avg net % | win % | ret/day % | skipped | bad_price")
    for r in rows:
        if r["year"] == "all":
            print("ROW", " | ".join(str(r[k]) for k in ("part", "family", "entry", "window", "stop", "hold", "year",
                                                        "n", "pfnet", "avg_net_pct", "win_pct", "ret_per_day_pct",
                                                        "skipped", "bad_price")))
    for r in rows:
        if r["year"] != "all":
            print("YR", " | ".join(str(r[k]) for k in ("part", "family", "entry", "window", "stop", "hold", "year",
                                                       "n", "pfnet", "avg_net_pct")))


if __name__ == "__main__":
    main()
