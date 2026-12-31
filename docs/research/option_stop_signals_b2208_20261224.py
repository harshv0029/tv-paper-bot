"""B-2208: how wide should the stop of a bought option be? Tested on entries our own rules made, not on entries at any time. RESEARCH ONLY.

Entries
  view6  : the entries the View 6 paper rules made (docs/tables/fno_momo_paper_trades.json), one per contract and minute
  view6 on candles : the core of the same rules on days before their record starts: every 5 minutes the call (index up on the day) or put (index
           down) with the biggest rise of the last 5 minutes among the 10 strikes on either side of the price; NIFTY, BANKNIFTY and SENSEX. Volume,
           open interest and volatility checks are not in it (not stored)
  index  : the index rules of index_intraday.py on NIFTY and SENSEX (5m to 4h rules enter at the next candle's open; daily rules at 09:25 the
           next day, the first moment with 10 minutes of option prices), at-the-money call or put, nearest expiry
  stock  : the wired 5m / 15m stock rules (chan_kalman cells of main.py) on F&O stocks: a buy signal buys the call, a short signal the put
Prices: 5-minute option candles (fo_option_candles) and the minute tape (docs/fno_tape). Candles the bot saved outside 09:15 to 15:30 are left out.
Stops, all as a distance in rupees of premium, checked low before high inside a candle, sold 15:10 IST at the latest:
  now    : 3% below entry, then 1% below the peak once 1% up (the rule in use)
  1/4..3/4 : first stop and trail moved that share of the way from `now` to `range`
  range  : trail as wide as the option's own last 10 minutes (high minus low, at least 3%, at most 50%); 1.5x, 2x, 3x of it as a check
A path ends at the first hole of more than 10 minutes, for every stop alike; entries with less than 30 minutes ahead are left out.
Costs: broker and exchange charges of one lot, plus a spread of 0.3% (index) or 1% (stock) of the premium.
usage: python3 docs/research/option_stop_signals_b2208_20261224.py DATA_DIR LEDGER.json OUT.json   (DATA_DIR: the .json.gz files)"""
import bisect
import collections
import datetime as dt
import glob
import gzip
import json
import os
import re
import statistics as st
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDEX = {"^NSEI": "NIFTY", "^BSESN": "SENSEX"}
IDX = ("NIFTY", "SENSEX", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50")
RULES = {"now": 0.0, "1/4": .25, "1/2": .5, "3/4": .75, "range": 1.0, "1.5x": 1.5, "2x": 2.0, "3x": 3.0}
hm = lambda t: dt.datetime.fromtimestamp(t, IST).strftime("%H:%M")  # noqa: E731
day_of = lambda t: dt.datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d")  # noqa: E731
at = lambda d, h: dt.datetime.fromisoformat(f"{d}T{h}:00+05:30").timestamp()  # noqa: E731


def load_prices(folder):
    """{(day, source): {(underlying, right, expiry, strike): [(ts, o, h, l, c)]}}"""
    P = {}
    for f in sorted(glob.glob(os.path.join(folder, "*.json.gz"))):
        d = json.load(gzip.open(f, "rt"))
        day = os.path.basename(f)[:10]
        B = P.setdefault((day, "tape" if "tape" in d else "5m"), collections.defaultdict(list))
        if "tape" in d:
            for m in d["tape"]:
                t = at(day, m["minute"][-5:]) if isinstance(m["minute"], str) else float(m["minute"]) * (60 if m["minute"] < 1e8 else 1)
                for u, rows in m["rows"].items():
                    for r in rows:
                        k = r[0].split()
                        if r[1]:
                            B[u, k[2], f"{dt.datetime.strptime(k[3], '%d-%b-%Y'):%Y-%m-%d}", float(k[1])].append((t, *[float(r[1])] * 4))
        else:
            for x in d["rows"]:
                if x.get("kind") == "option" and x["close"] and "09:15" <= hm(x["bucket_start_ts"]) < "15:30":
                    B[x["underlying"], "CE" if x["right"] == "call" else "PE", x["expiry"][:10], float(x["strike"])].append(
                        (float(x["bucket_start_ts"]), *(float(x[c]) for c in ("open", "high", "low", "close"))))
    for B in P.values():
        for v in B.values():
            v.sort()
    return P


def simulate(path, step, i, en, first_inside, cost, extra=()):
    """path[i:] is walked after an entry at price en. first_inside: candle i starts at the entry. extra = prices seen before candle i."""
    t0 = path[i][0]
    back = [x for x in path[:i] if x[0] >= t0 - 600 - (step if not first_inside else 0)]
    if len(back) < (2 if step == 300 else 5) or not en > 0:
        return None
    rng = max(x[2] for x in back) - min(x[3] for x in back)
    wide = min(max(rng, .03 * en), .5 * en)
    end, walk, last = at(day_of(t0), "15:10"), [(p, p, p, p) for p in extra], t0
    for x in path[i:]:
        if x[0] >= end or x[0] - last > 600:
            break
        walk.append(x[1:])
        last = x[0]
    if last - t0 < 1800:
        return None
    out = {}
    for name, f in RULES.items():
        g = min(f, 1.0)
        first = (1 - g) * .03 * en + g * wide if f <= 1 else min(f * wide, .95 * en)
        trail, arm = ((1 - g) * .01 * en + g * wide, (1 - g) * .01 * en) if f <= 1 else (first, 0.0)
        stop, peak, ex = en - first, en, None
        for o, h, l, c in walk:
            if l <= stop:
                ex = min(stop, o)
                break
            peak = max(peak, h)
            if peak - en >= arm:
                stop = max(stop, peak - trail)
        gain = (walk[-1][3] if ex is None else ex) - en - cost
        out[name] = (100 * gain / en, gain / first, first)
    return out, rng / cost


def fired_index(days):
    """(underlying, right, entry time, tf) of the index rules."""
    import index_intraday as X
    import main as m
    import market_history as mh
    specs, sw, out, bad = X.family_specs(m), X.sweep(), collections.Counter(), collections.Counter()
    D = {}
    for tf, ds, since in (("1d", "idx1d", "2022-01-01"), ("1h", "1h", "2026-05-01"), ("15m", "15m", "2026-09-01"), ("5m", "5m", "2026-09-01")):
        q = mh.load(ds, list(INDEX), since, max(days))
        for s, g in q.groupby("sym"):
            d = g.rename(columns=dict(o="Open", h="High", l="Low", c="Close", v="Volume")).set_index("ts").sort_index()[["Open", "High", "Low", "Close", "Volume"]]
            D[s, tf] = sw.prep_daily(d) if tf == "1d" else sw.session_filter(d)   # as the engine's own fetch
    for s in INDEX:
        D[s, "4h"] = sw.resample_4h(D[s, "1h"])
    for s, tf in D:
        df = D[s, tf]
        ds = np.array(df.index.strftime("%Y-%m-%d"))
        cells = {(c["family"], c["variant"], c["dir"]): c for c in X.load_cells() if c["symbol"] == s and c["tf"] == tf}
        for day in days:
            if tf == "1d":
                spots = [int(np.searchsorted(ds, day)) - 1] if day in {d for d in np.array(D[s, "5m"].index.strftime("%Y-%m-%d"))} else []
            else:
                spots = [i for i in np.flatnonzero(ds == day) if i + 1 < len(df) and ds[i + 1] == day]
            for i in spots:
                win = df.iloc[max(0, i - 400):i + 1]
                for c in cells.values():
                    try:
                        hit = X.evaluate(specs, c, win)[0]
                    except Exception as e:  # noqa: BLE001
                        bad[f"{type(e).__name__}: {str(e)[:50]}"] += 1
                        continue
                    if hit:
                        t = at(day, "09:25") if tf == "1d" else df.index[i + 1].tz_localize(IST).timestamp()
                        out[INDEX[s], "CE" if c["dir"] == "long" else "PE", t, tf] += 1
        print(s, tf, len(cells), "rules,", sum(k[3] == tf and k[0] == INDEX[s] for k in out), "entries so far", flush=True)
    print("rules that raised:", bad.most_common(5))
    return out


def fired_stock(days, names):
    import chan_kalman_main_replay_job as K
    import main as m
    import market_history as mh
    tags = {v for v in m._STRATEGY_TAG_TO_REGISTRY_NAME.values() if re.match(r"chan_kalman__band\w*__(long|short)__(5m|15m)__", v)}
    cells = {(q[3], q[2], *re.search(r"_ve([\dd]+)e4_z([\dd]+)", q[4]).groups()) for q in (t.split("__") for t in tags)}
    num, out = (lambda x: float(x.replace("d", "."))), collections.Counter()
    print(len(tags), "stock rules,", len(cells), "different entries")
    for tf in ("15m", "5m"):
        q = mh.load(tf, [f"{n}.NS" for n in names], "2026-09-21", max(days))
        for s, g in q.groupby("sym"):
            df = g.rename(columns=dict(o="Open", h="High", l="Low", c="Close", v="Volume")).set_index("ts").sort_index()[["Open", "High", "Low", "Close", "Volume"]]
            ds = np.array(df.index.strftime("%Y-%m-%d"))
            for tf2, side, ve, z in cells:
                if tf2 != tf or len(df) < 160:
                    continue
                pre = m.chan_kalman_band_v1_precompute(df, tf, num(z), num(ve) / 1e4)
                for i in np.flatnonzero(np.asarray(pre["sig"]) == (1 if side == "long" else -1)):
                    if i + 1 < len(df) and ds[i] in days and ds[i + 1] == ds[i]:
                        out[s[:-3], "CE" if side == "long" else "PE", df.index[i + 1].timestamp(), tf] += 1
    assert K
    return out


def main_cli(folder, ledger, dest):
    import market_history as mh
    import fno_futhedge as fh
    P = load_prices(folder)
    days = sorted({d for d, s in P if s == "5m"})
    names = {k[0] for (_d, s), B in P.items() if s == "5m" for k in B} - set(IDX)
    lots = {}
    q = mh.load("fno_nse", None, "2026-11-16", "2026-11-17")
    for s, x in q[q.typ == "STF"].groupby("sym")["lot"]:
        lots[s] = int(x.iloc[0])
    lots.update(NIFTY=65, SENSEX=20, BANKNIFTY=30, FINNIFTY=60, MIDCPNIFTY=120, NIFTYNXT50=25)
    out, seen, lost = [], set(), collections.Counter()

    def one(kind, day, src, key, t, en=None, extra=(), inside=True):
        path, step = P[day, src].get(key), 60 if src == "tape" else 300
        i = bisect.bisect_left([x[0] for x in path or ()], t)
        if not path or i >= len(path) or path[i][0] - t > step or key[0] not in lots:
            lost[kind, "no price"] += 1
            return
        en, lot = en or path[i][1], lots[key[0]]
        if en < 3:
            lost[kind, "premium under 3"] += 1
            return
        cost = fh.round_trip_cost("opt", en * lot, en * lot) / lot + max(.05, (.003 if key[0] in IDX else .01) * en)
        r = simulate(path, step, i, en, inside, cost, extra)
        if r is None:
            lost[kind, "under 30 minutes ahead or 10 minutes behind"] += 1
            return
        out.append({"kind": kind, "day": day, "src": src, "und": key[0], "right": key[1], "key": key, "t": t, "en": en, "lot": lot, "moved": r[1], "res": r[0]})

    for x in json.load(open(ledger))["rows"]:
        k = x["contract"].split()
        key = (k[0], k[2], f"{dt.datetime.strptime(k[3], '%d-%b-%Y'):%Y-%m-%d}", float(k[1]))
        t = float(x["opened_ts"])
        if (key, int(t // 60)) in seen:
            continue
        seen.add((key, int(t // 60)))
        for src in ("tape", "5m"):
            if (x["day"], src) in P and P[x["day"], src].get(key):
                step = 60 if src == "tape" else 300
                nxt = (t // step + 1) * step
                pts = [p for ts, p in json.loads(x.get("price_path") or "[]") if t < ts < nxt]
                one("view6", x["day"], src, key, nxt, float(x["entry_price"]), pts, inside=False)
                break
        else:
            lost["view6", "day without stored prices"] += (x["day"], "5m") not in P and (x["day"], "tape") not in P
    ATM = {}
    for ds, B in P.items():
        near, both = {}, collections.defaultdict(lambda: collections.defaultdict(dict))
        for u, _r, e, _k in B:
            near[u] = min(near.get(u, "9"), e)
        for (u, r, e, k), v in B.items():
            if e == near[u]:
                for x in v:
                    both[u, x[0]][k][r] = x[1]
        for (u, t), ks in both.items():
            c = [(abs(v["CE"] - v["PE"]), k) for k, v in ks.items() if len(v) == 2]
            if c:
                ATM[ds, u, t] = (near[u], min(c)[1])
    tape_days = {d for d, s in P if s == "tape"}
    cache = dest + ".signals.json"
    if os.path.exists(cache):
        sig = [[tuple(k), n] for k, n in json.load(open(cache))]
    else:
        idx = fired_index(sorted({d for d in days if d < "2026-12-24"} | {d for d in tape_days if d < "2026-12-24"}))
        sig = [(("index", *k), n) for k, n in idx.items()] + [(("stock", *k), n) for k, n in fired_stock([d for d in days if d < "2026-12-24"], names).items()]
        json.dump(sig, open(cache, "w"))
    for (kind, u, r, t, tf), _n in sorted(sig):
        day = day_of(t)
        src = "tape" if day in tape_days else "5m"
        a = ATM.get(((day, src), u, t))
        if a is None:
            lost[kind, "no price at the entry"] += 1
            continue
        one(f"{kind} daily" if tf == "1d" else kind, day, src, (u, r, a[0], a[1]), t)
    q = mh.load("idx1d", ["^NSEI", "^NSEBANK", "^BSESN"], "2026-09-01", max(days))
    prev = {s: g.set_index(g["ts"].dt.strftime("%Y-%m-%d"))["c"] for s, g in q.groupby("sym")}
    q = mh.load("5m", ["^NSEI", "^NSEBANK", "^BSESN"], "2026-10-01", max(days))
    for s, u in (("^NSEI", "NIFTY"), ("^NSEBANK", "BANKNIFTY"), ("^BSESN", "SENSEX")):
        px = {t.timestamp(): c for t, c in zip(q[q.sym == s]["ts"], q[q.sym == s]["c"])}
        for (day, src), B in P.items():
            if src != "5m" or day >= "2026-12-23":
                continue
            old = prev[s][prev[s].index < day].iloc[-1]
            for t in range(int(at(day, "09:30")), int(at(day, "14:45")), 300):
                a = ATM.get(((day, src), u, t))
                if a is None or t - 300 not in px:
                    continue
                right = "CE" if px[t - 300] > old else "PE"
                strikes = sorted(k[3] for k in B if k[0] == u and k[1] == right and k[2] == a[0])
                n = strikes.index(a[1])
                best = []
                for k in strikes[max(0, n - 10):n + 11]:
                    v = {x[0]: x[4] for x in B[u, right, a[0], k]}
                    if v.get(t - 600) and v.get(t - 300, 0) > v[t - 600]:
                        best.append((v[t - 300] / v[t - 600], k))
                if best:
                    one("view6 on candles", day, src, (u, right, a[0], max(best)[1]), t)
    print("left out:", dict(lost))
    json.dump(out, open(dest, "w"))
    report(out)


def line(b, rule):
    z = [x["res"][rule] for x in b]
    win, loss = sum(v[0] for v in z if v[0] > 0), -sum(v[0] for v in z if v[0] < 0)
    risk = st.median(v[2] * x["lot"] for v, x in zip(z, b))
    return f"{rule:6} n {len(b):5} win {100 * sum(v[0] > 0 for v in z) / len(z):3.0f}% avg {st.mean(v[0] for v in z):+6.2f}% PF {win / loss if loss else 99:5.2f} per rupee risked {st.mean(v[1] for v in z):+.3f} risk of 1 lot Rs {risk:6.0f} result of 1 lot Rs {st.mean(v[0] * x['en'] * x['lot'] / 100 for v, x in zip(z, b)):+6.0f}"


def report(out):
    for kind in sorted({x["kind"] for x in out}):
        b = [x for x in out if x["kind"] == kind]
        print(f"\n== {kind}: {len(b)} entries, {len({(x['day'], tuple(x['key'])) for x in b})} contracts, days {dict(sorted(collections.Counter(x['day'] for x in b).items()))}")
        for r in RULES:
            days = collections.defaultdict(list)
            for x in b:
                days[x["day"]].append(x["res"][r][1])
            print(line(b, r), "| by day", " ".join(f"{d[5:]} {st.mean(v):+.2f}" for d, v in sorted(days.items())))


if __name__ == "__main__":
    main_cli(*sys.argv[1:4])
