"""B-2123: makes the open-interest washout list for the newest day in the market-data-v1 store and (with --publish) uploads it as the
release asset oi_washout_signals.json, which oi_washout.py reads the next morning. No commit, so no restart of the live bot.
Refuses to publish when under 80% of the F&O stocks can be judged, so a half-filled store never passes for "no signal"."""
import argparse
import datetime as dt
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import market_history as mh  # noqa: E402
import book_rules as BR  # noqa: E402
import book_rules2 as BR2  # noqa: E402
import fut_combos as FC  # noqa: E402
import oi_washout as W  # noqa: E402

MIN_JUDGED = 0.80


def fill_from_exchange(f, cash):
    """Yahoo often lacks some stocks' newest daily bar. A (stock, day) it lacks is filled from the exchange file: close = the
    share price in it (`und`), high / low = the nearest future's, scaled by share price / future close."""
    x = f.sort_values("exp").drop_duplicates(["sym", "date"])
    x = x[(x["und"] > 0) & (x["c"] > 0) & (x["h"] > 0) & (x["l"] > 0)]
    have = set(zip(cash["sym"], cash["ts"]))
    x = x[pd.Series([k not in have for k in zip(x["sym"], x["date"])], index=x.index, dtype=bool)]
    k = x["und"] / x["c"]
    add = pd.DataFrame({"sym": x["sym"], "ts": x["date"], "o": x["o"] * k, "h": x["h"] * k, "l": x["l"] * k, "c": x["und"],
                        "adj": x["und"]})
    return pd.concat([cash[[k for k in ("sym", "ts", "o", "h", "l", "c", "adj", "v") if k in cash]], add], ignore_index=True), len(add)


def build(fno, cash, day=None, cash_long=None):
    """fno: fno_nse rows (stock futures used), cash: 1d rows with .NS names, cash_long: the same reaching back 250 sessions (B-2265)."""
    f = fno[fno["typ"] == "STF"]
    day = pd.Timestamp(day) if day else f["date"].max()
    oi = f[f["date"] <= day].groupby(["sym", "date"], as_index=False)["oi"].sum()
    cash = cash.assign(sym=cash["sym"].str.replace(".NS", "", regex=False))
    cash, filled = fill_from_exchange(f[f["date"] <= day], cash)
    r = W.compute(cash, oi, day)
    try:  # B-2265: a failure here never holds back the older lists
        far = cash if cash_long is None else pd.concat([cash_long.assign(sym=cash_long["sym"].str.replace(".NS", "", regex=False)), cash])
        wide = W.breadth_lists(r["rows"], far, oi, day)
    except Exception as e:  # noqa: BLE001
        wide = {"wash_long": [], "thrust_long": [], "breadth": {"error": f"{type(e).__name__}: {str(e)[:150]}"}}
    front = f[f["date"] <= day].groupby("date")["exp"].agg(lambda x: x.min())
    cal = sorted(front.index)
    exps = [d for d in cal if front[d] == d]  # an expiry day is its own nearest expiry
    since = sum(d > exps[-1] for d in cal) if exps else None
    sig, brk = ([dict(r[k][s], since_expiry=since) for s in sorted(r[k])] for k in ("signals", "breakdowns"))
    roll = W.roll_returns(f, day)
    top = [s for s in roll][:W.ROLL_TOP]
    rolls = [dict(r["rows"][s], roll_pct=round(100 * roll[s], 2), rank=i, since_expiry=since) for i, s in enumerate(top, 1) if s in r["rows"]]
    return {"schema": 1, "tag": W.TAG, "signal_date": f"{day:%Y-%m-%d}", "judged": r["judged"], "missing": r["missing"], "bars_filled": filled, "all_rows": [dict(x, since_expiry=since) for x in r["rows"].values()],
            "made_utc": f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}", "signals": sig, "breakdowns": brk, "rolls": rolls,
            "judged_brk": r["judged_brk"], "breadth": wide.pop("breadth"), **{k: [dict(x, since_expiry=since) for x in v] for k, v in wide.items()},
            **{k: [dict(x, since_expiry=since) for x in v] for k, v in {**W.expiry_lists(r["rows"], day, front[day]), **W.month_lists(r["rows"], day)}.items()}}  # B-2218, B-2240


def combos(fno, idx, day=None):
    """B-2194: the wired combinations that fire on the list's day. Empty with a reason when NIFTY or VIX has no close for that day."""
    f = fno[fno["typ"].isin(["STF", "IDF"])]
    day = pd.Timestamp(day) if day else f.loc[f["typ"] == "STF", "date"].max()
    n, v = (idx[idx["sym"] == s].set_index("ts")["c"].sort_index() for s in ("^NSEI", "^INDIAVIX"))
    if n.index.max() < day or v.index.max() < day:
        return {}, f"NIFTY to {n.index.max():%d-%b}, VIX to {v.index.max():%d-%b}, list day {day:%d-%b}"
    f = f[f["date"] <= day]
    ser = FC.series(f[(f["typ"] == "STF") | f["sym"].isin(["NIFTY", "BANKNIFTY"])], min_days=62)
    idx_s = {s: ser.pop(s) for s in ("NIFTY", "BANKNIFTY") if s in ser}
    return FC.todays(ser, idx_s, n[n.index <= day], v[v.index <= day], day), None


def index_row(fno, sym, day):
    """{sym, close, atr} of an index's near future on `day`, or None (B-2344)."""
    f = fno[(fno["typ"] == "IDF") & (fno["sym"] == sym) & (fno["date"] <= pd.Timestamp(day))]
    for x in FC.book(FC.series(f, min_days=62)):
        if pd.Timestamp(x.g.date.iloc[-1]) == pd.Timestamp(day) and not x.g.bad.iloc[-1] and x.atr[-1] > 0:
            raw = float(x.g.raw.iloc[-1])
            return {"sym": sym, "close": round(raw, 4), "atr": round(float(x.atr[-1]) * raw / x.c[-1], 4)}
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--out", default=W.ASSET)
    a = ap.parse_args(argv)
    end = dt.date.fromisoformat(a.day) if a.day else dt.date.today()
    start = f"{end - dt.timedelta(days=120)}"
    fno_long = mh.load("fno_nse", None, f"{end - dt.timedelta(days=500)}", f"{end}")
    fno = fno_long[fno_long["date"] >= pd.Timestamp(start)]
    names = sorted(fno.loc[fno["typ"] == "STF", "sym"].unique())
    cash = mh.load("1d", [s + ".NS" for s in names], start, f"{end}")
    cash_long = mh.load("1d", [s + ".NS" for s in names], f"{end - dt.timedelta(days=400)}", f"{end}")
    p = build(fno, cash, a.day, cash_long)
    print(f"breadth {p['breadth']}: {len(p['wash_long'])} buys after two broad falls, {len(p['thrust_long'])} after a broad rise")
    try:  # B-2194: a failure here never holds back the three older lists
        p["combos"], p["combos_note"] = combos(fno_long, mh.load("idx1d", ["^NSEI", "^INDIAVIX"], f"{end - dt.timedelta(days=500)}", f"{end}"), a.day)
    except Exception as e:  # noqa: BLE001
        p["combos"], p["combos_note"] = {}, f"{type(e).__name__}: {str(e)[:150]}"
    by_sym = {r["sym"]: r for r in p["all_rows"]}
    try:  # B-2343 / B-2344: a failure here never holds back the other lists
        n = mh.load("idx1d", ["^NSEI"], f"{end - dt.timedelta(days=400)}", f"{end}").set_index("ts")["c"].sort_index()
        far = pd.concat([cash_long.assign(sym=cash_long["sym"].str.replace(".NS", "", regex=False)),
                         fill_from_exchange(fno[fno["typ"] == "STF"], cash.assign(sym=cash["sym"].str.replace(".NS", "", regex=False)))[0]])
        p.update(W.shock_lists(by_sym, far, n, p["signal_date"], index_row(fno, "BANKNIFTY", p["signal_date"])))
    except Exception as e:  # noqa: BLE001
        p["shock_note"] = f"{type(e).__name__}: {str(e)[:150]}"
    try:  # B-2353 / B-2354; B-2361 to B-2364
        bars = fill_from_exchange(fno[fno["typ"] == "STF"], cash.assign(sym=cash["sym"].str.replace(".NS", "", regex=False)))[0]
        p.update(W.bar_lists(by_sym, bars, p["signal_date"]))
        p.update(W.setup_lists(by_sym, bars, p["signal_date"]))
    except Exception as e:  # noqa: BLE001
        p["bar_note"] = f"{type(e).__name__}: {str(e)[:150]}"
    try:  # B-2375: books 26 to 68, on the long frame (a 250-day high and a 200-day mean)
        long_ = fill_from_exchange(fno_long[fno_long["typ"] == "STF"], cash_long.assign(sym=cash_long["sym"].str.replace(".NS", "", regex=False)))[0]
        p.update(BR.lists(by_sym, long_, p["signal_date"], {x[0] for x in BR.FUT.values()}))
    except Exception as e:  # noqa: BLE001
        p["book_note"] = f"{type(e).__name__}: {str(e)[:150]}"
    try:  # B-2386: the second pass, with weekly candles (a 5-year high) and 4-hour ones
        want = [x[0] for x in BR2.FUT.values()]
        past = mh.load("1d", [s + ".NS" for s in names], f"{end - dt.timedelta(days=2200)}", f"{end}")
        past = fill_from_exchange(fno_long[fno_long["typ"] == "STF"], past.assign(sym=past["sym"].str.replace(".NS", "", regex=False)))[0]
        hours = mh.load("1h", [s + ".NS" for s in names], f"{end - dt.timedelta(days=300)}", f"{end}")
        got = BR2.lists(by_sym, past, p["signal_date"], want, hours.assign(sym=hours["sym"].str.replace(".NS", "", regex=False)))
        p.update(got)
        print(f"books, second pass: {({k: [s['sym'] for s in v] for k, v in got.items() if v})} of {len(want)} lists; 1h candles {len(hours)}")
    except Exception as e:  # noqa: BLE001
        p["book2_note"] = f"{type(e).__name__}: {str(e)[:150]}"
        print(f"::warning::books, second pass: {p['book2_note']}")
    print(f"books 26 to 68: {({k: [s['sym'] for s in p.get(k) or []] for k in (x[0] for x in BR.FUT.values())})} {p.get('book_note') or ''}")
    print(f"candle rules: short {[s['sym'] for s in p.get('spike_short') or []]}, buy {[s['sym'] for s in p.get('twobar_long') or []]} {p.get('bar_note') or ''}")
    print(f"book 24 setups: {({v[0]: [s['sym'] for s in p.get(v[0]) or []] for v in W.SETUP_RULES.values()})}")
    print(f"sector shock: {[s['sym'] for s in p.get('shock_long') or []]} {p.get('shock_note') or ''}")
    try:  # B-2314: a failure here never holds back the other lists
        ix = mh.load("idx1d", ["^NSEI", "^INDIAVIX"], start, f"{end}")
        n, v = (ix[ix["sym"] == s].set_index("ts")["c"].sort_index() for s in ("^NSEI", "^INDIAVIX"))
        p.update(W.sector_lists({r["sym"]: r for r in p.pop("all_rows")}, n, v, p["signal_date"]))
    except Exception as e:  # noqa: BLE001
        p.pop("all_rows", None)
        p["sector_note"] = f"{type(e).__name__}: {str(e)[:150]}"
    print(f"sector rules: {({x[0]: len(p.get(x[0]) or []) for x in W.SECTOR_RULES.values()})} {p.get('sector_note') or ''}")
    print(f"combinations: {({k: len(v) for k, v in p['combos'].items()})} {p['combos_note'] or ''}")
    total = p["judged"] + len(p["missing"])
    print(f"{p['signal_date']}: {len(p['signals'])} signals {[s['sym'] for s in p['signals']]}; {len(p['breakdowns'])} breakdowns "
          f"{[s['sym'] for s in p['breakdowns']]} ({p['judged_brk']} stocks with 55 days of prices); "
          f"{len(p['rolls'])} roll-return buys {[s['sym'] for s in p['rolls']]} (first session of a month only); "
          f"{len(p['expiry_long'])} expiry buys, {len(p['expiry_short'])} expiry shorts; {len(p['month_long'])} month-turn buys, {len(p['month_short'])} mid-month shorts; judged {p['judged']} of {total}; "
          f"missing {p['missing'][:15]}; "
          f"{p['bars_filled']} price bars filled from the exchange file")
    if not total or p["judged"] < MIN_JUDGED * total:
        print("::error::too few stocks have both prices and open interest for this day: list not published")
        return 1
    with open(a.out, "w") as f:
        json.dump(p, f)
    if a.publish:
        from scripts.market_history_collect import ReleaseStore
        ReleaseStore().put(os.path.abspath(a.out), W.ASSET)
        print("published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
