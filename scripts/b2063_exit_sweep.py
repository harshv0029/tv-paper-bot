"""B-2063 exit sweep (user 2026-12-21 "Yes": exit sweep before the wiring plan; B-1907 / B-1908 stop-exit rule).

Same passing daily O'Neil signals and entry triggers as scripts/b2063_swing_entry_trigger_long.py (run 3), for the
setups that passed pooled PFnet > 1.00:
  A  oneil_newhigh__first__rs80   pdhstop_g2 (daily buy-stop at PDH, skip a gap > 2% above PDH)
  B  oneil_pivot__breakout__rs80_chase10  both c1115  (60m close above max(first-hour high, PDH) by the 10:15 bar)
  B  oneil_pivot__breakout__rs80_chase10  pdh  c1215  (60m close above PDH by the 11:15 bar)
  B  oneil_newhigh__first__rs80   both c1215
Sweep: initial stop k x ATR14(signal day), k in 0.5/1/1.5/2.5/4; exits = book789.EXIT_SPEC (fixed, R targets
1/1.5/2/3, breakeven at 0.5R/1R, ATR trail (k x ATR from the best close) from entry and armed at 1R, 2% and 5% of the
best close); max hold 20 and 60 daily bars (timeout at close). Entry day: stop checked against the rest of the day's
low first (worst case), then the target against the rest of the day's high; the trail/breakeven ratchet from the
entry-day close and applies from the next bar (no look-ahead). Gaps fill at the open. 0.8% round trip. Long only.
Output docs/b2063_exit_sweep.json + ROW/YR lines. Research only: no orders, no Render, no Kotak.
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
import b2063_swing_entry_trigger_long as L  # noqa: E402
from book789 import EXIT_SPEC  # noqa: E402

KS = (0.5, 1.0, 1.5, 2.5, 4.0)
HOLDS = (20, 60)
SETUPS = (("A", ("oneil_newhigh", "first", "long", None, "80"), "pdhstop_g2", "-"),
          ("B", ("oneil_pivot", "breakout", "long", 0.10, "80"), "both", "c1115"),
          ("B", ("oneil_pivot", "breakout", "long", 0.10, "80"), "pdh", "c1215"),
          ("B", ("oneil_newhigh", "first", "long", None, "80"), "both", "c1215"))
# B-2063 run 5 (user 2026-12-21 "Wire everything that crosses pfnet >1"): RS_UNIVERSE=n200 ranks RS inside
# main.SWING_WATCHLIST (the live swing scan's population, B-1468/B-1483 pattern) and trades only those symbols;
# SETUPS_ALL=1 sweeps every family x entry trigger x window of run 3, not only the four that passed.
RS_UNIVERSE = os.environ.get("RS_UNIVERSE", "full")
if os.environ.get("SETUPS_ALL") == "1":
    SETUPS = tuple(("A", k, kind, "-") for k in sorted(L.FAMS, key=str) for kind in ("pdhstop", "pdhstop_g2")) + \
        tuple(("B", k, kind, wn) for k in sorted(L.FAMS, key=str) for kind in ("fh", "pdh", "both")
              for wn, _we in L.HWINS)
WIN_END = dict(L.HWINS)


def sim(ent, risk, k_atr, e, o, h, l, c, hold, mode, cost, day_low, day_high, day_close):
    """(net return, daily bars held incl. the entry bar) of one long trade, or None when the hold runs past the data."""
    last = e + hold - 1
    if last >= len(c):
        return None
    tm, be, trails, arm = EXIT_SPEC[mode]
    stop, best = ent - risk, ent
    tgt = ent + tm * risk if tm is not None else None
    # entry day (rest of the day after the fill)
    if day_low is not None and day_low <= stop:
        return (stop / ent - 1) - cost, 1
    if tgt is not None and day_high is not None and day_high >= tgt:
        return (tgt / ent - 1) - cost, 1
    if hold == 1:
        return (day_close / ent - 1) - cost, 1

    def ratchet(stop, best, hi, cl):
        if be is not None and hi - ent >= be * risk:
            stop = max(stop, ent)
        if trails:
            best = max(best, cl)
            if arm <= 0 or best - ent >= arm * risk:
                dist = best * trails if isinstance(trails, float) else k_atr
                stop = max(stop, best - dist)
        return stop, best

    stop, best = ratchet(stop, best, day_high if day_high is not None else ent, day_close)
    for j in range(e + 1, last + 1):
        if l[j] <= stop:
            return (min(o[j], stop) / ent - 1) - cost, j - e + 1
        if tgt is not None and h[j] >= tgt:
            return (max(o[j], tgt) / ent - 1) - cost, j - e + 1
        if j == last:
            return (c[j] / ent - 1) - cost, j - e + 1
        stop, best = ratchet(stop, best, h[j], c[j])
    return (c[last] / ent - 1) - cost, hold


def run_trade(res, label, yr, ent, atr_t, e, o, h, l, c, cost, day_low, day_high, day_close):
    for k in KS:
        risk = k * atr_t
        if risk <= 0 or risk >= ent:
            continue
        for mode in EXIT_SPEC:
            for hold in HOLDS:
                L.add(res, label + (f"atr{k:g}", mode, hold), yr,
                      sim(ent, risk, risk, e, o, h, l, c, hold, mode, cost, day_low, day_high, day_close))


def main():
    import main as app
    cost = app.ROUND_TRIP_COST_PCT / 100.0
    cfg = orr.CFG["1d"]
    uni = sorted(app.SWING_WATCHLIST) if RS_UNIVERSE == "n200" else app._load_nse_universe_from_file()
    print("RS_UNIVERSE", RS_UNIVERSE, "symbols requested", len(uni), "setups", len(SETUPS), flush=True)
    raw = L.download(uni, "5y", "1d")
    data = {}
    for s, df in raw.items():
        df = orr.clean_bars(df)
        if len(df) >= cfg["min_bars"]:
            data[s] = df
    print("daily symbols", len(data), flush=True)
    rs_all = orr.rs_rank_matrix(pd.DataFrame({s: df["Close"] for s, df in data.items()}), cfg["rs_lb"])
    keys = {s[1] for s in SETUPS}
    res, sigs_by_sym, badpx = {}, {}, {}
    last_day = max(str(df.index[-1])[:10] for df in data.values())
    h_start = str((pd.Timestamp(last_day) - pd.Timedelta(days=725)).date())
    arrs = {}
    for s, df in data.items():
        o, h, l, c = (df[x].to_numpy(float) for x in ("Open", "High", "Low", "Close"))
        v = df["Volume"].to_numpy(float)
        dstr = [str(x)[:10] for x in df.index]
        atr = orr.atr_arr(h, l, c)
        arrs[s] = (o, h, l, c, dstr, atr)
        sigs = orr.entry_signals(o, h, l, c, v, rs_all[s].reindex(df.index).to_numpy(float), cfg)
        for key in keys:
            sg = sigs.get(key)
            if sg is None:
                continue
            for t in np.flatnonzero(sg):
                e = t + 1
                if e >= len(c) or np.isnan(atr[t]) or atr[t] <= 0:
                    continue
                yr = dstr[e][:4]
                if dstr[e] >= h_start:
                    sigs_by_sym.setdefault(s, []).append((key, t))
                for part, k2, kind, wn in SETUPS:
                    if part != "A" or k2 != key:
                        continue
                    pdh = h[t]
                    if o[e] >= pdh:
                        if kind == "pdhstop_g2" and o[e] > pdh * 1.02:
                            continue
                        ent = o[e]
                    elif h[e] >= pdh:
                        ent = pdh
                    else:
                        continue
                    # daily stop-entry: the rest of the entry day is the whole day's range (worst case)
                    run_trade(res, ("A", L.fam_name(key), kind, wn), yr, ent, atr[t], e, o, h, l, c, cost,
                              l[e], None, c[e])
    print("part A done; hourly symbols", len(sigs_by_sym), "from", h_start, flush=True)
    hraw = L.download(sorted(sigs_by_sym), "730d", "60m", batch=50)
    for s, lst in sigs_by_sym.items():
        if s not in hraw:
            continue
        hd = L.hourly_days(hraw[s])
        o, h, l, c, dstr, atr = arrs[s]
        for key, t in lst:
            e = t + 1
            bars = hd.get(dstr[e])
            if bars is None or bars.empty or bars.t.iloc[0] != "09:15":
                continue
            yr = dstr[e][:4]
            fhh, pdh = bars.h.iloc[0], h[t]
            for part, k2, kind, wn in SETUPS:
                if part != "B" or k2 != key:
                    continue
                lvl = {"fh": fhh, "pdh": pdh, "both": max(fhh, pdh)}[kind]
                cand = bars[(bars.t > "09:15") & (bars.t <= WIN_END[wn]) & (bars.c > lvl)]
                if cand.empty:
                    continue
                i = cand.index[0]
                ent = float(bars.c.iloc[i])
                if not (l[e] * 0.995 <= ent <= h[e] * 1.005):  # same hourly price check as run 3
                    badpx[(L.fam_name(key), kind, wn)] = badpx.get((L.fam_name(key), kind, wn), 0) + 1
                    continue
                after = bars.iloc[i + 1:]
                dl = float(after.l.min()) if len(after) else None
                dh = float(after.h.max()) if len(after) else None
                run_trade(res, ("B", L.fam_name(key), kind, wn), yr, ent, atr[t], e, o, h, l, c, cost, dl, dh, c[e])
    rows = []
    for (part, fam, kind, wn, sk, mode, hold, yr), v in res.items():
        hd = np.array([x[1] for x in v], float)
        v = np.array([x[0] for x in v], float)
        w, lo = v[v > 0].sum(), -v[v < 0].sum()
        rows.append(dict(part=part, family=fam, entry=kind, window=wn, stop=sk, exit=mode, hold=hold, year=yr,
                         n=len(v), pfnet=round(w / lo, 3) if lo else 99.0, avg_net_pct=round(v.mean() * 100, 3),
                         win_pct=round((v > 0).mean() * 100, 1), ret_per_day_pct=round(v.mean() * 100 / hold, 4),
                         avg_hold_days=round(hd.mean(), 2), ret_per_held_day_pct=round(v.mean() * 100 / hd.mean(), 4)))
    rows.sort(key=lambda r: (r["part"], r["family"], r["entry"], r["window"], r["hold"], r["stop"], r["exit"],
                             r["year"]))
    json.dump({"ref": f"B-2063 exit sweep (2026-12-21, rs_universe={RS_UNIVERSE})", "hourly_from": h_start, "bad_price": {
        " ".join(k): n for k, n in badpx.items()}, "rows": rows},
        open(os.path.join(ROOT, "docs", "b2063_exit_sweep.json"), "w"), indent=0)
    print("rs_universe", RS_UNIVERSE, "bad_price", {" ".join(k): n for k, n in badpx.items()})
    print("part | family | entry | window | stop | exit | hold | year | n | PFnet | avg net % | win % | ret/day % | avg hold days | ret/held day %")
    f = ("part", "family", "entry", "window", "stop", "exit", "hold", "year", "n", "pfnet", "avg_net_pct",
         "win_pct", "ret_per_day_pct", "avg_hold_days", "ret_per_held_day_pct")
    for r in rows:
        if r["year"] == "all":
            print("ROW", " | ".join(str(r[x]) for x in f))
    for r in rows:
        if r["year"] != "all":
            print("YR", " | ".join(str(r[x]) for x in f))


if __name__ == "__main__":
    main()
