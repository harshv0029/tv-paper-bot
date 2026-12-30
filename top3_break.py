"""B-2256 (user 2026-12-29: "whenever the pfnet is greater than 1 ... build it, wire it for real money"): the top 3 stocks of the
morning's buying and selling, traded the same day.

The user's commentary: take the top 3 of the stocks big players buy and sell, wait for their candle, enter when the price moves past
it. Their ranking is not public, so it is rebuilt from price and volume (docs/STRATEGY_LEARNINGS.md 2026-12-29):
  09:45 IST  score = (traded value 09:20-09:45 / the same 25 minutes' average of the last 10 days) x (move since the open);
             the 3 highest scores above 0 are bought, the 3 lowest below 0 are sold short.
  entry      the first 5-minute candle that closes beyond the day's biggest-volume candle so far (the one before it had not), up to
             14:40; a break is taken on the candle after it or the next one, never later.
  exit       1% stop from the entry, fixed; longs 15:10, shorts 14:50 (the bot's own flatten times).
The 09:15 candle's volume is left out everywhere: Yahoo gives it as 0 on most stock-days.
Rules only, on plain arrays; main.py's same-day buy and short engines read the candles, size, place and protect. The replay
(scripts/top3_break_replay.py) calls the same functions."""
from __future__ import annotations

import math
import threading
import time

TAG_LONG = "top3_flow__volmove0945_bigvolbreak__long__5m__sl1d0_eod__v1"
TAG_SHORT = "top3_flow__volmove0945_bigvolbreak__short__5m__sl1d0_eod__v1"
TAGS = {"long": TAG_LONG, "short": TAG_SHORT}
TOP_N, RANK_BARS, HIST_DAYS, MIN_HIST_DAYS = 3, 6, 10, 3
STOP_PCT = 1.0
MIN_STOCKS = 100              # fewer ranked stocks than this: no list today
MIN_COVERAGE = 0.9            # of the stocks asked, how many must show the 09:40 candle before the list is final
MAX_LATE_BARS = 1             # a break may be this many candles old when the scan reaches the stock
RETRY_S, MAX_TRIES = 60, 8     # a list that is not complete is built again after a minute; after 8 tries there is none today
RANK_MIN, ENTRY_LAST_MIN = 9 * 60 + 45, 14 * 60 + 40
OPEN_MIN = 9 * 60 + 15


# ------------------------------------------------------------------------------------------------------------------- rules
def early_value(day: dict):
    """Traded value of one day's candles 2 to 6. `day` = {bar number from 09:15: (o, h, l, c, v)}."""
    if any(b not in day for b in range(RANK_BARS)):
        return None
    return sum(day[b][4] * (day[b][1] + day[b][2] + day[b][3]) / 3.0 for b in range(1, RANK_BARS))


def score(day: dict, hist: list):
    """The stock's place on the list: above 0 buying, below 0 selling. None = not ranked."""
    v = early_value(day)
    h = [x for x in hist[-HIST_DAYS:] if x is not None]
    if v is None or len(h) < MIN_HIST_DAYS or not sum(h) > 0 or not day[0][0] > 0:
        return None
    return v / (sum(h) / len(h)) * (day[RANK_BARS - 1][3] / day[0][0] - 1.0)


def select(scores: dict) -> dict:
    """{symbol: "long" | "short"} for the day."""
    s = sorted(((v, k) for k, v in scores.items() if v is not None and math.isfinite(v)))
    if len(s) < MIN_STOCKS:
        return {}
    return {**{k: "short" for v, k in s[:TOP_N] if v < 0}, **{k: "long" for v, k in s[::-1][:TOP_N] if v > 0}}


def first_break(day: dict, side: str, last_bar: int):
    """(bar number, high, low of the big candle) of the first break up to `last_bar`, or None."""
    g = 1 if side == "long" else -1
    for k in range(RANK_BARS - 1, last_bar + 1):
        if k not in day or k - 1 not in day:
            continue
        q = max((b for b in day if 1 <= b < k and day[b][4] > 0), key=lambda b: (day[b][4], -b), default=None)
        if q is None:
            continue
        edge = day[q][1] if g > 0 else day[q][2]
        if (day[k][3] - edge) * g > 0 and (day[k - 1][3] - edge) * g <= 0:
            return k, day[q][1], day[q][2]
    return None


def signal(day: dict, side: str, now_min: int):
    """The entry due now, or None: the day's first break, on one of the last candles completed by `now_min`."""
    last = (now_min - OPEN_MIN) // 5 - 1
    if now_min < RANK_MIN or now_min >= ENTRY_LAST_MIN:
        return None
    b = first_break(day, side, last)
    if b is None or last - b[0] > MAX_LATE_BARS:
        return None
    return {"bar": b[0], "block_high": b[1], "block_low": b[2]}


def stop_price(entry: float, side: str) -> float:
    return entry * (1 - STOP_PCT / 100.0 if side == "long" else 1 + STOP_PCT / 100.0)


# ----------------------------------------------------------------------------------------------------------- candles -> days
def days_of(df, ist) -> dict:
    """{"YYYY-MM-DD": {bar number: (o, h, l, c, v)}} from a 5-minute frame; `ist` = its candle times in IST."""
    out = {}
    for t, o, h, lo, c, v in zip(ist, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"]):
        m = t.hour * 60 + t.minute - OPEN_MIN
        if 0 <= m < 375 and m % 5 == 0:
            v = float(v)
            out.setdefault(t.strftime("%Y-%m-%d"), {})[m // 5] = (float(o), float(h), float(lo), float(c), v if v == v else 0.0)
    return out


# ------------------------------------------------------------------------------------------------------------ the day's list
STATE = {"day": None, "hist": {}, "hist_done": False, "ready": False, "busy": False, "selected": {}, "ranked": 0, "note": "", "tries": 0, "next": 0.0}
_LOCK = threading.Lock()


def _roll(today):
    if STATE["day"] != today:
        STATE.update(day=today, hist={}, hist_done=False, ready=False, busy=False, selected={}, ranked=0, note="", tries=0, next=0.0)


def ensure(today: str, now_min: int, symbols, load, thread=True) -> bool:
    """True once today's list is final. load(symbol, period) -> days_of() of that stock. Before 09:45 it collects the 10-day averages,
    after it the list, each in one background thread; the scan never waits. A restart later in the day rebuilds the same list."""
    with _LOCK:
        _roll(today)
        if STATE["ready"]:
            return True
        if STATE["busy"] or (STATE["hist_done"] and now_min < RANK_MIN) or time.time() < STATE["next"] or STATE["tries"] >= MAX_TRIES:
            return False
        STATE["busy"] = True
    if thread:
        threading.Thread(target=_work, args=(today, list(symbols), load), daemon=True, name="top3-list").start()
        return False
    _work(today, list(symbols), load)
    return STATE["ready"]


def _work(today, symbols, load):
    try:
        if not STATE["hist_done"]:
            hist = {}
            for s in symbols:
                try:
                    d = load(s, "1mo")
                    hist[s] = [early_value(d[k]) for k in sorted(d) if k < today][-HIST_DAYS:]
                except Exception:  # noqa: BLE001 - that stock is not ranked
                    continue
            with _LOCK:
                if STATE["day"] == today:
                    ok = len(hist) >= MIN_STOCKS
                    STATE.update(hist=hist, hist_done=ok, tries=0 if ok else STATE["tries"] + 1, next=0.0 if ok else time.time() + RETRY_S)
            return
        sc, seen = {}, 0
        for s in STATE["hist"]:
            try:
                day = load(s, "5d").get(today) or {}
                if RANK_BARS - 1 in day:
                    seen += 1
                    sc[s] = score(day, STATE["hist"][s])
            except Exception:  # noqa: BLE001
                continue
        done = seen >= MIN_COVERAGE * max(len(STATE["hist"]), 1) and seen > 0
        with _LOCK:
            if STATE["day"] == today:
                STATE.update(ranked=seen, tries=STATE["tries"] + (not done), next=time.time() + RETRY_S)
                if done:
                    STATE.update(selected=select(sc), ready=True, note=f"{seen} stocks ranked {time.strftime('%H:%M', time.gmtime(time.time() + 19800))} IST")
        if not done and STATE["tries"] >= MAX_TRIES:
            print(f"[TOP3] {today}: no list, only {seen} of {len(STATE['hist'])} stocks had candles")
        if done:
            print(f"[TOP3] {today}: {STATE['selected']} from {seen} stocks")
    except Exception as e:  # noqa: BLE001 - no list, no trade
        STATE.update(tries=STATE["tries"] + 1, next=time.time() + RETRY_S)
        print(f"[TOP3] list failed (non-fatal): {type(e).__name__}: {e}")
    finally:
        STATE["busy"] = False
