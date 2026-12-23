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
    return pd.concat([cash[["sym", "ts", "o", "h", "l", "c", "adj"]], add], ignore_index=True), len(add)


def build(fno, cash, day=None):
    """fno: fno_nse rows (stock futures used), cash: 1d rows with .NS names."""
    f = fno[fno["typ"] == "STF"]
    day = pd.Timestamp(day) if day else f["date"].max()
    oi = f[f["date"] <= day].groupby(["sym", "date"], as_index=False)["oi"].sum()
    cash = cash.assign(sym=cash["sym"].str.replace(".NS", "", regex=False))
    cash, filled = fill_from_exchange(f[f["date"] <= day], cash)
    r = W.compute(cash, oi, day)
    front = f[f["date"] <= day].groupby("date")["exp"].agg(lambda x: x.min())
    cal = sorted(front.index)
    exps = [d for d in cal if front[d] == d]  # an expiry day is its own nearest expiry
    since = sum(d > exps[-1] for d in cal) if exps else None
    sig, brk = ([dict(r[k][s], since_expiry=since) for s in sorted(r[k])] for k in ("signals", "breakdowns"))
    return {"schema": 1, "tag": W.TAG, "signal_date": f"{day:%Y-%m-%d}", "judged": r["judged"], "missing": r["missing"], "bars_filled": filled,
            "made_utc": f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}", "signals": sig, "breakdowns": brk,
            "judged_brk": r["judged_brk"]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--out", default=W.ASSET)
    a = ap.parse_args(argv)
    end = dt.date.fromisoformat(a.day) if a.day else dt.date.today()
    start = f"{end - dt.timedelta(days=120)}"
    fno = mh.load("fno_nse", None, start, f"{end}")
    names = sorted(fno.loc[fno["typ"] == "STF", "sym"].unique())
    cash = mh.load("1d", [s + ".NS" for s in names], start, f"{end}")
    p = build(fno, cash, a.day)
    total = p["judged"] + len(p["missing"])
    print(f"{p['signal_date']}: {len(p['signals'])} signals {[s['sym'] for s in p['signals']]}; {len(p['breakdowns'])} breakdowns "
          f"{[s['sym'] for s in p['breakdowns']]} ({p['judged_brk']} stocks with 55 days of prices); judged {p['judged']} of {total}; "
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
