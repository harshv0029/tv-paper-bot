"""B-2266 (user 2026-12-30: "yes wire them. and for real money trade too if pfnet greater than 1"): two share rules after a broad day.

Both read the finished daily candles of the bot's real-money stocks (about 250, no ETFs) and trade the next session:
  fall   70% or more of the stocks closed lower on two sessions running (and not so on the 5 sessions before): buy the 5 stocks with the
         least overnight less daytime gain over 63 days. Same day only: stop 2.5 x ATR14, never more than 5% away (the bot's own limit for a
         same-day stop), out at 15:10 IST.
  rise   90% or more closed higher in one session (first time in 6 sessions): buy the 20 stocks nearest their 250-day high, delivery.
         Stop 2.5 x ATR14 (fixed), sold after 10 sessions, the entry day being the first.
Rules only, on plain frames. main.py's same-day buy engine and swing engine size, place and protect; scripts/breadth_shares_replay.py and the
live bot both call panel() and lists_at(), so the tested list is the traded list."""
from __future__ import annotations

import threading
import time

import numpy as np
import pandas as pd

TAG_FALL = "breadth_share__down70x2_night63lo5__long__1d__atr2d5cap5_sameday__v1"
TAG_RISE = "breadth_share__up90_hi250top20__long__1d__atr2d5_h10__v1"
TAGS = {"fall": TAG_FALL, "rise": TAG_RISE}
DOWN_SHARE, UP_SHARE, FRESH, TOP = 0.70, 0.90, 5, {"fall": 5, "rise": 20}
ATR_N, ATR_K, FALL_STOP_CAP, HOLD = 14, 2.5, 0.05, 10
NIGHT_N, HIGH_N, HIGH_MIN, MOVE_MAX = 63, 250, 200, 0.35
MIN_STOCKS = 100          # fewer stocks with yesterday's candle than this: no list
MIN_COVERAGE = 0.9        # ... or fewer than this share of the stocks asked
LAST_ENTRY_MIN = 10 * 60 + 15   # the fall rule buys from 09:20 to 10:15 IST (tested at 09:15 and 10:15)
RETRY_S, SLOW_RETRY_S, FAST_TRIES, MAX_TRIES = 60, 300, 8, 60     # B-2301: a try asks only for the stocks whose candle was missing


def day_str(x) -> str:
    return str(x)[:10]


def panel(frames: dict) -> dict:
    """{o, h, l, c: DataFrame day x symbol} from daily frames (a Date column or a dated index), finished candles only."""
    out = {k: {} for k in ("Open", "High", "Low", "Close")}
    for s, d in frames.items():
        if d is None or not len(d):
            continue
        ix = [day_str(x) for x in (d["Date"] if "Date" in d.columns else d.index)]
        for k in out:
            x = pd.Series(d[k].to_numpy(float), index=ix)
            out[k][s] = x[~x.index.duplicated(keep="last")]
    p = {k[0].lower(): pd.DataFrame(v).sort_index() for k, v in out.items()}
    many = p["c"].notna().sum(axis=1) >= min(60, max(1, len(frames) // 2))   # a special session few stocks have is no session
    return {k: v[many] for k, v in p.items()}


def measures(p: dict) -> dict:
    """What the rules look at, for every day of the panel."""
    o, h, lo, c = p["o"], p["h"], p["l"], p["c"]
    pc = c.shift()
    move = (c / pc - 1)
    n = move.notna().sum(axis=1)
    night = (o / pc - 1).where(lambda x: x.abs() < MOVE_MAX)
    tr = np.fmax(h - lo, np.fmax((h - pc).abs(), (lo - pc).abs()))
    return {"down": (move < 0).sum(axis=1) / n.clip(lower=1), "up": (move > 0).sum(axis=1) / n.clip(lower=1), "n": n,
            "night": night.rolling(NIGHT_N).sum() - (c / o - 1).rolling(NIGHT_N).sum(),
            "near": c / h.rolling(HIGH_N, min_periods=HIGH_MIN).max(), "atr": tr.rolling(ATR_N).mean(), "close": c}


def _first(w: pd.Series, i: int) -> bool:
    return bool(w.iloc[i]) and not w.iloc[max(0, i - FRESH):i].any()


def lists_at(m: dict, i: int = -1) -> dict:
    """{"fall": [...], "rise": [...], ...} for the session AFTER day i; each row {symbol, atr, score}, best first."""
    i = i if i >= 0 else len(m["n"]) + i
    big = m["n"] >= MIN_STOCKS
    down, up = m["down"], m["up"]
    hit = {"fall": (down >= DOWN_SHARE) & (down.shift() >= DOWN_SHARE) & big, "rise": (up >= UP_SHARE) & big}
    out = {"fall": [], "rise": [], "day": day_str(m["n"].index[i]), "stocks": int(m["n"].iloc[i]), "down_pct": round(100 * float(down.iloc[i]), 1),
           "down_pct_before": round(100 * float(down.iloc[i - 1]), 1) if i else None, "up_pct": round(100 * float(up.iloc[i]), 1)}
    atr = m["atr"].iloc[i]
    last, before = m["close"].iloc[i], m["close"].iloc[i - 1]
    out["base"] = {s: {"close": float(last[s]), "atr": float(atr[s]), "move": float(last[s] / before[s] - 1) if before[s] > 0 else None}
                   for s in atr.index if atr[s] > 0 and last[s] > 0}   # B-2267: what market_day.py ranks and sizes from
    for side, w in hit.items():
        if i < FRESH + 1 or not _first(w, i):
            continue
        z = (m["night"] if side == "fall" else -m["near"]).iloc[i].where(atr > 0).dropna().sort_values(kind="stable")
        if len(z) >= 60:
            out[side] = [{"symbol": s, "atr": float(atr[s]), "score": round(abs(float(v)) if side == "rise" else float(v), 4)}
                         for s, v in z.head(TOP[side]).items()]
    return out


def stop_price(side: str, entry: float, atr: float) -> float:
    s = entry - ATR_K * atr
    return max(s, entry * (1 - FALL_STOP_CAP)) if side == "fall" else s


def why(side: str, li: dict) -> str:
    if side == "fall":
        return f"{li['down_pct_before']:.0f}% and {li['down_pct']:.0f}% of {li['stocks']} stocks fell on two days running"
    return f"{li['up_pct']:.0f}% of {li['stocks']} stocks rose on {li['day']}"


def rise_exit(days, lows, last_close, entry_day: str, stop: float, hold: int = HOLD):
    """Exit of the swing rule on finished daily candles: the stop (it rests at Kotak all day), or the end of session `hold`."""
    since = [k for k, d in enumerate(days) if day_str(d) >= day_str(entry_day)]
    if not since:
        return None
    if min(float(lows[k]) for k in since[1:]) <= float(stop) if len(since) > 1 else float(last_close) <= float(stop):
        return "stop_hit"
    return "max_hold_timeout" if len(since) >= hold else None


# ------------------------------------------------------------------------------------------------------ the same-day engine's list
STATE = {"day": None, "ready": False, "busy": False, "lists": {}, "note": "", "tries": 0, "next": 0.0, "frames": {}}
_LOCK = threading.Lock()


def with_session(df, df5, prev_session: str, before: str):
    """B-2302: `df` (finished daily candles) with a missing candle of `prev_session` built from that session's 5-minute candles; else `df` as it is.
    Only when nothing but that one candle is missing, the session is whole (09:15 to 15:25) and the price fits the last close (no split in between)."""
    if df is None or not len(df) or day_str(df["Date"].iloc[-1]) != before or df5 is None or not len(df5):
        return df
    t = pd.to_datetime(df5["Date"])
    t = (t if t.dt.tz is not None else t.dt.tz_localize("UTC")).dt.tz_convert("Asia/Kolkata")
    d = df5[(t.dt.strftime("%Y-%m-%d") == prev_session).to_numpy()]
    hm = t[(t.dt.strftime("%Y-%m-%d") == prev_session).to_numpy()].dt.strftime("%H:%M")
    if len(d) < 70 or hm.iloc[0] != "09:15" or hm.iloc[-1] < "15:20":
        return df
    row = {"Open": float(d["Open"].iloc[0]), "High": float(d["High"].max()), "Low": float(d["Low"].min()), "Close": float(d["Close"].iloc[-1])}
    if not all(v > 0 for v in row.values()) or abs(row["Open"] / float(df["Close"].iloc[-1]) - 1) > 0.2:
        return df
    new = df.iloc[[-1]].copy()
    new["Date"] = pd.Series([prev_session if isinstance(df["Date"].iloc[-1], str) else pd.Timestamp(prev_session, tz=getattr(df["Date"].iloc[-1], "tzinfo", None))], index=new.index)
    for k, v in row.items():
        new[k] = v
    if "Volume" in new.columns:
        new["Volume"] = float(d["Volume"].sum())
    return pd.concat([df, new], ignore_index=True)


def lists_for(frames: dict, asked: int, prev_session: str):
    """(lists, note): lists_at() of the last session, or (None, why not) when too few stocks have that session's candle."""
    have = {s: d for s, d in frames.items() if d is not None and len(d) and
            day_str((d["Date"] if "Date" in d.columns else d.index.to_series()).iloc[-1]) >= prev_session}
    if len(have) < max(MIN_STOCKS, MIN_COVERAGE * asked):
        return None, f"{len(have)} of {asked} stocks have the candle of {prev_session}"
    return lists_at(measures(panel(have))), ""


def ensure(today: str, prev_session: str, symbols, load, thread=True) -> bool:
    """True once today's lists are final. load(symbol) -> finished daily candles. Built once a day in the background; the scan never waits."""
    with _LOCK:
        if STATE["day"] != today:
            STATE.update(day=today, ready=False, busy=False, lists={}, note="", tries=0, next=0.0, frames={})
        if STATE["ready"]:
            return True
        if STATE["busy"] or time.time() < STATE["next"] or STATE["tries"] >= MAX_TRIES:
            return False
        STATE["busy"] = True
    if thread:
        threading.Thread(target=_work, args=(today, prev_session, list(symbols), load), daemon=True, name="breadth-list").start()
        return False
    _work(today, prev_session, list(symbols), load)
    return STATE["ready"]


def ready(today: str) -> bool:
    return bool(STATE["day"] == today and STATE["ready"])


def _work(today, prev_session, symbols, load):
    li, note = None, ""
    try:
        with _LOCK:
            frames = dict(STATE.get("frames") or {}) if STATE["day"] == today else {}   # good ones of an earlier try
        for s in symbols:
            if s in frames:
                continue
            try:
                frames[s] = load(s)
            except Exception:  # noqa: BLE001 - that stock is not counted
                continue
        li, note = lists_for(frames, len(symbols), prev_session)
    except Exception as e:  # noqa: BLE001
        note = f"{type(e).__name__}: {e}"
    with _LOCK:
        if STATE["day"] == today:
            STATE.update(busy=False, note=note, tries=STATE["tries"] + 1, next=time.time() + (RETRY_S if STATE["tries"] < FAST_TRIES else SLOW_RETRY_S))
            if li is not None:
                STATE.update(ready=True, lists=li, frames={})
            else:
                STATE["frames"] = {s: d for s, d in frames.items() if d is not None and len(d)
                                   and day_str((d["Date"] if "Date" in d.columns else d.index.to_series()).iloc[-1]) >= prev_session}
    print(f"[BREADTH] {today}: {note or {k: (v if not isinstance(v, list) else [r['symbol'] for r in v]) for k, v in li.items() if k != 'base'}}")
