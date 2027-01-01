"""View 11 (user 2026-12-31: "create view 11 using that indicator, where I can see candle of a drop down menued symbol and buy sell signals along the
candles wherever applicable"). READ ONLY: 15-minute candles of one symbol with the signals of indicator15.py, whose own series(), sell(), buy() and
sell_mcx() decide. Places nothing, changes nothing. A Sell also needs the market (NIFTY down, 65% of the stocks falling) at that candle: from
indicator15_market (saved by the bot once a candle) or, for older days, docs/indicator15_market.json (from the stored candles). Where neither has it,
the mark says so instead of guessing. `m` = main."""
from __future__ import annotations

import json
import os
import time

import numpy as np

import indicator15 as I

SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "indicator15_market.json")
INDEXES = {"^NSEI": "NIFTY", "^NSEBANK": "BANKNIFTY"}
MCX = {"GC=F": "Gold", "SI=F": "Silver", "CL=F": "Crude oil", "NG=F": "Natural gas"}
PERIOD = "1mo"
IST_S = 19800
INDEX_STOP = 0.0045
_SEED: dict = {}


def symbols(m) -> dict:
    return {"indexes": [{"s": k, "n": v} for k, v in INDEXES.items()], "commodities": [{"s": k, "n": v} for k, v in MCX.items()],
            "shares": [{"s": s, "n": s[:-3]} for s in sorted(m._breadth_symbols())]}


def allowed(m, symbol) -> bool:
    return symbol in INDEXES or symbol in MCX or symbol in m._breadth_symbols()


def market_rows(conn) -> dict:
    """{(day, candle start minute): (NIFTY's move since its open, stocks down less up)}; what the bot saved live wins."""
    if not _SEED:
        try:
            with open(SEED) as f:
                _SEED.update({(d, int(mi)): (n, x) for d, mi, n, x in json.load(f)["rows"]})
        except (OSError, ValueError, KeyError):
            pass
    out = dict(_SEED)
    out.update({(r["day"], r["min"]): (r["nifty"], r["down"]) for r in conn.execute(f"SELECT * FROM {I.MARKET_TABLE}").fetchall()})
    return out


def _kind(symbol):
    return "index" if symbol in INDEXES else "commodity" if symbol in MCX else "share"


def signals(symbol, x, market) -> list:
    """[(candle, 'SELL' | 'BUY' | 'SELL?')]; SELL? = the stock's own conditions are met and the market of that candle was not saved."""
    out, kind = [], _kind(symbol)
    for t, r in x[(x["votes"] <= -4) | (x["z"] < -2)].iterrows():
        if kind == "commodity":
            if I.sell_mcx(r):
                out.append((t, "SELL"))
            continue
        mk = market.get((f"{t:%Y-%m-%d}", int(r["min"])))
        if mk is None and I.sell(r, -1.0, 1.0):
            out.append((t, "SELL?"))
        elif mk is not None and I.sell(r, *mk):
            out.append((t, "SELL"))
        elif kind == "share" and I.buy(r):
            out.append((t, "BUY"))
    return out


def _dist(kind, side, close, atr, entry):
    """Entry to stop, as the engines set it."""
    return min(INDEX_STOP * close if kind == "index" else I.STOP_ATR[I.T_BUY if side == "BUY" else I.T_MCX if kind == "commodity" else I.T_SELL] * atr, .05 * entry)


def _last(kind, side) -> int:
    """Start minute of the candle at whose close a trade is out at the latest."""
    return {"index": 900, "commodity": 1365}.get(kind, 885 if side == "BUY" else 870)


def levels(kind, side, entry, dist, m0) -> dict:
    """B-2348 (user 2027-01-01 "I want SL and target both and max hold time to be mentioned below each buy or sell signal"): what is written
    under a signal whose candle started at minute m0. An index and a commodity rule have no target of their own: theirs is a guide at the same
    distance as the stop, marked as such, and neither the bot nor the results below use it."""
    g, out = 1 if side == "BUY" else -1, _last(kind, side) + 15
    return {"entry": entry, "stop": entry - g * dist, "target": entry + g * dist if kind == "share" else None, "goal": entry + g * dist,
            "guide": kind != "share", "out_by": _hm(out), "hold_min": out - (m0 + 15)}


def trades(symbol, d, x, sig, now) -> list:
    """What each signal did: in at the next candle's open, the stop checked before the target in every candle, out the same day (as the backtest).
    A signal while the one before is still open is a repeat; an index and a commodity trade the first signal of a day only."""
    kind = _kind(symbol)
    O, H, L, C = (d[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    day, mins, pos = d.index.strftime("%Y-%m-%d"), (d.index.hour * 60 + d.index.minute).to_numpy(), {t: i for i, t in enumerate(d.index)}
    out, free, used = [], -1, set()
    for t, side in sig:
        i, a = pos[t] + 1, {"t": pos[t], "side": side, "repeat": False}
        out.append(a)
        if side == "SELL?":
            continue
        if pos[t] < free or (kind != "share" and day[i - 1] in used):
            a["repeat"] = True
            continue
        used.add(day[i - 1])
        if i >= len(d) or day[i] != day[i - 1]:
            a["result"] = "waiting" if i >= len(d) else "no next candle"
            if i >= len(d):
                e = float(C[i - 1])
                lv = levels(kind, side, e, _dist(kind, side, e, float(x["atr"].iloc[i - 1]), e), int(mins[i - 1]))
                a.update({k: lv[k] for k in ("stop", "goal", "guide", "out_by", "hold_min")}, about=e)
            continue
        g, last = 1 if side == "BUY" else -1, _last(kind, side)
        e, atr = float(O[i]), float(x["atr"].iloc[i - 1])
        dist = _dist(kind, side, float(C[i - 1]), atr, e)
        lv = levels(kind, side, e, dist, int(mins[i - 1]))
        st, tg, px, why = lv["stop"], lv["target"], None, None
        k = i
        for k in range(i, len(d)):
            if day[k] != day[i]:
                k -= 1
                px, why = C[k], "day end"
                break
            if (L[k] <= st) if g > 0 else (H[k] >= st):
                px, why = ((min if g > 0 else max)(O[k], st) if k > i else st), "stop"
                break
            if tg is not None and ((H[k] >= tg) if g > 0 else (L[k] <= tg)):
                px, why = tg, "target"
                break
            if mins[k] >= last and (now - d.index[k]).total_seconds() >= 900:
                px, why = C[k], "day end"
                break
        a.update(lv, end=k, result=why or "open", exit=float(px if px is not None else C[k]))
        a["pct"] = round(100 * g * (a["exit"] / e - 1), 2)
        free = k if why else len(d)
    return out


def _r(v, n=2):
    return None if v is None or not np.isfinite(v) else round(float(v), n)


def _hm(mins):
    return f"{int(mins) // 60:02d}:{int(mins) % 60:02d}"


def verdict(symbol, d, x, rows, market, now) -> dict:
    """B-2310: what the indicator says NOW (user 2026-12-31: "does not show buy or sell or hold for live market"), from the last closed candle.
    SELL / BUY only while the bot itself would still take it (LATE_MIN after the close); an earlier signal still running, or none, is HOLD;
    CANNOT JUDGE when a price or the market check is missing. `rows` = trades() with positions in d; `x` = series(). Display only."""
    kind, today, mins = _kind(symbol), f"{now:%Y-%m-%d}", now.hour * 60 + now.minute
    a, b = (540, 1410) if kind == "commodity" else (555, 930)
    if now.weekday() > 4 or not a <= mins < b:
        return {"say": "CLOSED", "why": f"The market trades {_hm(a)} to {_hm(b)} IST on trading days."}
    at = [i for i in range(len(d)) if f"{d.index[i]:%Y-%m-%d}" == today]
    if not at and mins >= a + 30:
        return {"say": "CANNOT JUDGE", "why": "No candles for today: a holiday, or the prices are late."}
    done = [i for i in at if (now - d.index[i]).total_seconds() >= 900]
    if not done:
        return {"say": "HOLD", "why": f"The first candle of the day closes at {_hm(a + 15)}."}
    j, r = done[-1], x.iloc[done[-1]]
    m0 = int(r["min"])
    out = {"candle": f"{_hm(m0)} to {_hm(m0 + 15)}", "price": _r(d["Close"].iloc[-1])}
    age = mins - (m0 + 15)
    if age > 25:
        return {**out, "say": "CANNOT JUDGE", "why": f"The last closed candle is from {_hm(m0 + 15)}: the prices are {age} minutes late."}
    last = next((q for q in rows if q["t"] == j), None)
    run = next((q for q in reversed(rows) if q["t"] in at and not q["repeat"] and q.get("result") in ("open", "waiting")), None)
    if run and run["t"] == j and age <= I.LATE_MIN:
        e = run.get("entry") or float(d["Close"].iloc[-1])
        dist = _dist(kind, run["side"], float(d["Close"].iloc[j]), float(r["atr"]), e)
        lv = levels(kind, run["side"], e, dist, m0)
        return {**out, "say": run["side"], **{k: _r(lv[k]) for k in ("entry", "stop", "target", "goal")}, **{k: lv[k] for k in ("guide", "out_by", "hold_min")},
                "why": f"New signal at the {_hm(m0 + 15)} close. The bot takes it until {_hm(m0 + 15 + I.LATE_MIN)}, not later."}
    if run:
        side, since = run["side"].capitalize(), _hm(int(x["min"].iloc[run["t"]]) + 15)
        tg = f", target {run['target']:,.2f}" if run.get("target") else ""
        lv = f" from {run['entry']:,.2f}: stop {run['stop']:,.2f}{tg}, out by {run['out_by']}" if run.get("entry") else ""
        return {**out, "say": "HOLD", "running": run["side"], "why": f"The {since} {side} is still running{lv}. Too late for a new entry."}
    if last and last["side"] == "SELL?":
        return {**out, "say": "CANNOT JUDGE", "why": "This symbol meets its own Sell conditions, but the market check (NIFTY, falling stocks) of this candle is not saved."}
    sf, st, bf, bt = I.SELL_FROM, I.SELL_TO, I.BUY_FROM, I.BUY_TO
    if last and last["repeat"]:
        why = "The signal repeats, but this symbol already had its trade of the day."
    elif sf <= m0 <= st:
        weak, mk = (0 if not np.isfinite(r["votes"]) else int(round((4 - r["votes"]) / 2))), market.get((today, m0))
        no = [f"only {weak} of 4 price signs are weak"] if weak < 4 else []
        no += [] if r["quiet"] else ["the volume is not below normal"]
        if kind == "commodity":
            no += ["the price is not below the day's open"] if r["move"] >= 0 else []
        elif mk:
            no += ["NIFTY is above its open"] if mk[0] >= 0 else []
            no += [f"falling less rising stocks is {100 * mk[1]:.0f}%, a Sell needs over {100 * I.DOWN_NET:.0f}%"] if mk[1] <= I.DOWN_NET else []
        why = "No Sell: " + "; ".join(no or ["the conditions are not all met"]) + "."
    elif kind == "share" and bf <= m0 <= bt:
        no = [f"the price is {r['z']:+.1f} deviations from its 20-candle average, a Buy needs under -2"] if not r["z"] < -2 else []
        no += [] if r["quiet"] else ["the volume is not below normal"]
        why = "No Buy: " + "; ".join(no or ["the conditions are not all met"]) + "."
    else:
        why = "No signal is possible on this candle."
    if m0 < sf:
        why += f" The next Sell check is at the {_hm(sf + 15)} close."
    elif kind == "share" and m0 < bf and m0 >= st:
        why += f" The next check (Buy) is at the {_hm(bf + 15)} close."
    elif m0 >= (bt if kind == "share" else st):
        why += " No more signals today."
    return {**out, "say": "HOLD", "why": why}


def chart(m, conn, symbol, now=None) -> dict:
    now, kind = (now or m.ist_now()).replace(tzinfo=None), _kind(symbol)
    om, em = (540, 1410) if kind == "commodity" else (555, 930)
    raw = m.fetch_ohlc(symbol, PERIOD, "15m")
    d = I._frame(raw, om, em)
    x = I.series(raw, om, em, use_volume=kind != "index")
    days = d.index.normalize().unique()
    if len(days) > 5:                                                 # the bot reads five sessions of candles: the newest day is judged on the same five
        y = I.series(d[d.index >= days[-5]].rename_axis("Date").reset_index().assign(Date=lambda q: q["Date"].dt.tz_localize("Asia/Kolkata")), om, em, use_volume=kind != "index")
        y = y[y.index >= days[-1]]
        x.loc[y.index] = y
    done = (now - d.index).total_seconds() >= 900                     # a candle still forming gives no signal
    mkt = {} if kind == "commodity" else market_rows(conn)
    rows = trades(symbol, d, x, signals(symbol, x[done], mkt), now)
    say = verdict(symbol, d, x, rows, mkt, now)
    c, dy = d["Close"], d.index.normalize()
    v = d["Volume"].where(d["Volume"] > 0, 0.0) if kind != "index" else c * 0 + 1
    vwap = ((d["High"] + d["Low"] + c) / 3 * v).groupby(dy).cumsum() / v.groupby(dy).cumsum().replace(0, np.nan)
    e9, e21 = (c.ewm(span=n, adjust=False).mean() for n in (9, 21))
    mean, sd = c.rolling(20).mean(), c.rolling(20).std()
    ts = [int(t.timestamp()) - IST_S for t in d.index]                # the index is IST without a zone
    for a in rows:
        a["t"] = ts[a["t"]]
        if "end" in a:
            a["end"] = ts[a["end"]]
        for k in ("entry", "stop", "target", "goal", "about", "exit"):
            if k in a:
                a[k] = _r(a[k])
    today = f"{now:%Y-%m-%d}"
    mk = conn.execute(f"SELECT min, nifty, down FROM {I.MARKET_TABLE} WHERE day = ? ORDER BY min DESC LIMIT 1", (today,)).fetchone()
    return {"symbol": symbol, "kind": kind, "name": INDEXES.get(symbol) or MCX.get(symbol) or symbol[:-3], "forming": bool(len(done) and not done[-1]),
            "bars": [[t, _r(o), _r(h), _r(lo), _r(cl), _r(a), _r(b), _r(w), _r(z)] for t, o, h, lo, cl, a, b, w, z in
                     zip(ts, d["Open"], d["High"], d["Low"], c, e9, e21, vwap, mean - 2 * sd)],
            "signals": rows, "now": say, "buy_used": kind == "share", "market": dict(mk) if mk else None, "need_down": I.DOWN_NET, "made": int(time.time())}


def today_signals() -> list:
    """The Buy / Sell signals the live bot itself raised today."""
    if I.STATE.get("day") is None:
        return []
    return [{"s": k, "n": INDEXES.get(k) or k.replace(".NS", ""), "side": v["side"], "ist": v["ist"]} for k, v in dict(I.STATE.get("signals") or {}).items()]
