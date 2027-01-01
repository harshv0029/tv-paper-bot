"""B-2267 / B-2268 / B-2269 (user 2026-12-30: short and long rules for freefall days, for days NIFTY makes a higher high, and for NIFTY with
India VIX; "if pfnet greater than 1 then wire it for real money too", "irrespective of the category of trade").

Two kinds of event:
  live    judged at 10:15, 11:15, 12:15 and 13:15 IST from the live prices of the bot's real-money stocks and of NIFTY; each counts once a day,
          the first time it is true.
  daily   judged on yesterday's finished candles of NIFTY and India VIX; traded 09:20 to 10:15 the next session.
SHARES are same-day trades of the buy / short engines, SWINGS deliveries of the swing engine, INDEX one lot of an index future: a paper trade in
View 8 and a real one (fo_directional.py) when every limit holds; a same-day index short that the limits refuse as a future is offered as a put.
events_live(), events_daily() and pick() are the rules; scripts/market_day_replay.py and the live bot call the same functions. `m` = main."""
from __future__ import annotations

import datetime as dt
import json
import threading
import time

import book_index as K
import breadth_shares as B
import indicator15

HOURS = (615, 675, 735, 795)        # 10:15, 11:15, 12:15, 13:15 IST: the closes of the first four hourly candles
WINDOW_MIN = 15                     # a live event is traded in the first 15 minutes after it was judged
DAILY_FROM, DAILY_TO = 9 * 60 + 20, 10 * 60 + 15
DAY_OUT_MIN, HOLD_OUT_MIN = 15 * 60 + 15, 15 * 60 + 20
MIN_SHARE = 0.9                     # of the stocks must have a price of the last 5 minutes when a live event is judged
FRESH_S = 300
RETRY_S, SLOW_RETRY_S, FAST_TRIES, MAX_TRIES = 60, 300, 20, 60     # B-2301: asked for from 09:15, so slower after 20 tries, but not given up
ENGINE, SRC = "market_day", "mday"
INDEX_OF = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK"}

T_DOWN90 = "freefall__down90_weakest5__long__1h__atr1d5cap5_eod__v1"
T_DOWN80 = "freefall__down80_weakest5__long__1h__atr1d5cap5_eod__v1"
T_UP80 = "higherhigh__up80_weakest5__long__1h__atr1d0cap5_eod__v1"
T_NVUP = "niftyvix__bothup_strongest5__short__1d__atr1d5cap5_sameday__v1"
T_SPIKE = "niftyvix__vixup10_strongest5__short__1d__atr1d5cap5_sameday__v1"
SHARES = {   # tag -> rule; the order is the order of choice when one stock is due under two
    T_DOWN90: {"side": "long", "event": "down90", "pick": "weak", "k": 1.5},
    T_DOWN80: {"side": "long", "event": "down80", "pick": "weak", "k": 1.5},
    T_UP80: {"side": "long", "event": "up80", "pick": "weak", "k": 1.0},
    T_NVUP: {"side": "short", "event": "both_up", "pick": "strong", "k": 1.5},
    T_SPIKE: {"side": "short", "event": "vix_spike", "pick": "strong", "k": 1.5},
}
T_DROP10 = "niftyvix__vixdn8_nup1_strongest5__long__1d__atr2d5_h10__v1"
T_DROP5 = "niftyvix__vixdn8_strongest5__long__1d__atr2d5_h5__v1"
SWINGS = {
    T_DROP10: {"side": "long", "event": "vix_drop_nifty_up", "pick": "strong", "k": 2.5, "hold": 10},
    T_DROP5: {"side": "long", "event": "vix_drop", "pick": "strong", "k": 2.5, "hold": 5},
}
T_N1 = "freefall__nifty_down1pct__short__1h__sl0d45_eod__v1"
T_HHN = "higherhigh__nifty_b70__long__1h__sl0d9_h3__v1"
T_HHB = "higherhigh__banknifty_b70__long__1h__sl0d9_h3__v1"
T_V3N = "niftyvix__bothup3d_nifty__short__1d__sl2d0_sameday__v1"
T_V3B = "niftyvix__bothup3d_banknifty__short__1d__sl2d0_sameday__v1"
T_VDN = "niftyvix__vixdn8_nifty__long__1d__sl4d0_h10__v1"
T_I15N = "ind15__fivevote_nifty__short__15m__sl0d45_eod__v1"          # B-2281: indicator15.py decides, traded like T_N1
T_I15B = "ind15__fivevote_banknifty__short__15m__sl0d45_eod__v1"
IND15 = "ind15_sell"
T_HOLN = "postholiday__nifty__short__1d__sl0d45_sameday__v1"         # B-2315: the first session after a holiday; real money (user 2026-12-31 "Go ahead"), BANKNIFTY paper
T_HOLB = "postholiday__banknifty__short__1d__sl0d45_sameday__v1"
HOLIDAY = "post_holiday"
INDEX = {    # hold 0 = the same day; stop in % of the price; put = a bought put stands in when the future is refused
    T_N1: {"u": "NIFTY", "side": -1, "event": "nifty_down1", "stop": 0.45, "hold": 0, "put": True},
    T_HHN: {"u": "NIFTY", "side": 1, "event": "higher_high70", "stop": 0.9, "hold": 3},
    T_HHB: {"u": "BANKNIFTY", "side": 1, "event": "higher_high70", "stop": 0.9, "hold": 3},
    T_V3N: {"u": "NIFTY", "side": -1, "event": "both_up3", "stop": 2.0, "hold": 0, "put": True},
    T_V3B: {"u": "BANKNIFTY", "side": -1, "event": "both_up3", "stop": 2.0, "hold": 0, "put": True},
    T_VDN: {"u": "NIFTY", "side": 1, "event": "vix_drop", "stop": 4.0, "hold": 10},
    T_I15N: {"u": "NIFTY", "side": -1, "event": IND15, "stop": 0.45, "hold": 0, "put": True},
    T_I15B: {"u": "BANKNIFTY", "side": -1, "event": IND15, "stop": 0.45, "hold": 0, "put": True},
    T_HOLN: {"u": "NIFTY", "side": -1, "event": HOLIDAY, "stop": 0.45, "hold": 0},    # no put stands in: the holiday put is its own rule in View 6
    T_HOLB: {"u": "BANKNIFTY", "side": -1, "event": HOLIDAY, "stop": 0.45, "hold": 0, "paper": True},
    **K.INDEX,      # B-2374 / B-2377: books 46 to 68; stop None = atr_k x yesterday's ATR
}
LONG_TAGS = frozenset(t for t, r in SHARES.items() if r["side"] == "long")
SHORT_TAGS = frozenset(t for t, r in SHARES.items() if r["side"] == "short")
ALL_TAGS = (*SHARES, *SWINGS, *INDEX)
VARIANTS = tuple({"view": 8, "tag": t, "hedge": None} for t in INDEX)
LIVE_EVENTS = ("down90", "down80", "up80", "nifty_down1", "higher_high70")
SAY = {HOLIDAY: "first session after a market holiday", IND15: "the 15-minute indicator says Sell", "down90": "90% of the stocks are down", "down80": "80% of the stocks are down", "up80": "80% of the stocks are up",
       "nifty_down1": "NIFTY is 1% under yesterday's close", "higher_high70": "NIFTY is over yesterday's high and 70% of the stocks are up",
       "both_up": "NIFTY and India VIX both rose yesterday", "vix_spike": "India VIX rose 10% or more yesterday",
       "both_up3": "India VIX rose three days running while NIFTY rose", "vix_drop": "India VIX fell 8% or more yesterday",
       "vix_drop_nifty_up": "India VIX fell 8% or more and NIFTY rose 1% yesterday", **{r["event"]: r["say"] for r in K.INDEX.values()}}


# ------------------------------------------------------------------------------------------------------------------- rules
def events_live(moves: dict, nifty, prev_close, prev_high) -> set:
    """moves: {stock: change since yesterday's close}; NIFTY now, yesterday's close and high."""
    n, out = len(moves), set()
    if n < B.MIN_STOCKS or not (nifty and prev_close and prev_high):
        return out
    down, up = sum(v < 0 for v in moves.values()) / n, sum(v > 0 for v in moves.values()) / n
    for name, hit in (("down90", down >= .9), ("down80", down >= .8), ("up80", up >= .8), ("nifty_down1", nifty / prev_close - 1 <= -.01),
                      ("higher_high70", nifty > prev_high and up >= .7)):
        if hit:
            out.add(name)
    return out


def events_daily(nifty, vix) -> set:
    """nifty, vix: the last four daily closes (oldest first), the same days."""
    if len(nifty) < 4 or len(vix) < 4 or not all(x > 0 for x in (*nifty[-4:], *vix[-4:])):
        return set()
    rn, rv = nifty[-1] / nifty[-2] - 1, vix[-1] / vix[-2] - 1
    three = all(vix[-k] > vix[-k - 1] for k in (1, 2, 3)) and nifty[-1] > nifty[-4]
    return {name for name, hit in (("both_up", rn > .002 and rv > .02), ("vix_spike", rv > .10), ("vix_drop", rv < -.08),
                                   ("vix_drop_nifty_up", rv < -.08 and rn > .01), ("both_up3", three)) if hit}


def after_holiday(m, today) -> bool:
    """A weekday without a session lies between the last regular session and `today`."""
    d, prev = dt.date.fromisoformat(today) - dt.timedelta(days=1), dt.date.fromisoformat(m._prev_regular_session(today))
    while d > prev:
        if d.weekday() < 5:
            return True
        d -= dt.timedelta(days=1)
    return False


def pick(moves: dict, which: str, n: int = 5) -> list:
    """The n weakest / strongest stocks by `moves` (bad prints left out), the most extreme first."""
    s = sorted(((v, k) for k, v in moves.items() if v is not None and abs(v) < B.MOVE_MAX), reverse=which == "strong")
    return [k for _v, k in s[:n]]


def stop_price(rule: dict, px: float, atr: float, capped: bool = True) -> float:
    d = rule["k"] * atr / px
    d = min(d, B.FALL_STOP_CAP) if capped else d
    return px * (1 - d if rule["side"] == "long" else 1 + d)


# ----------------------------------------------------------------------------------------------------------- today's events
STATE = {"day": None}
_LOCK = threading.RLock()


def _roll(today):
    if STATE.get("day") != today:
        STATE.clear()
        STATE.update(day=today, daily=None, note="", tries=0, next=0.0, judged={}, live={}, done=set())


def load_daily(m, today, prev) -> dict:
    """{"events", "NIFTY": {"close", "high"}, ...} from the finished daily candles of `prev`; raises when one is missing."""
    fr = {}
    for k, s in (("NIFTY", "^NSEI"), ("VIX", "^INDIAVIX")):
        d = m.fetch_ohlc(s, "2y", "1d")
        day = d["Date"].astype(str).str[:10]
        d = d[day < today].assign(day=day[day < today]).dropna(subset=["Close"]).drop_duplicates("day", keep="last").set_index("day")
        if not len(d) or d.index[-1] != prev:
            raise ValueError(f"{s}: last daily candle {d.index[-1] if len(d) else 'none'}, wanted {prev}")
        fr[k] = d
    both = fr["NIFTY"].index.intersection(fr["VIX"].index)
    ev = events_daily(fr["NIFTY"]["Close"].reindex(both).tail(4).tolist(), fr["VIX"]["Close"].reindex(both).tail(4).tolist())
    return {"events": ev, "close": float(fr["NIFTY"]["Close"].iloc[-1]), "high": float(fr["NIFTY"]["High"].iloc[-1])}


def daily(m, today):
    """Yesterday's NIFTY and VIX, read once a day; None = not there yet (tried again after a minute)."""
    with _LOCK:
        _roll(today)
        if STATE["daily"] is None and time.time() >= STATE["next"] and STATE["tries"] < MAX_TRIES:
            STATE["tries"] += 1
            STATE["next"] = time.time() + (RETRY_S if STATE["tries"] < FAST_TRIES else SLOW_RETRY_S)
            try:
                STATE["daily"], STATE["note"] = load_daily(m, today, m._prev_regular_session(today)), ""
                print(f"[MARKET DAY] {today}: {sorted(STATE['daily']['events']) or 'no event'} from yesterday's NIFTY and VIX")
            except Exception as e:  # noqa: BLE001
                STATE["note"] = f"{type(e).__name__}: {e}"
                m._remark(None, "market_day", "skipped_daily_candle_missing", None, STATE["note"][:160])
        return STATE["daily"]


def book_daily(m, today):
    """B-2374 / B-2377: yesterday's candles of NIFTY and BANKNIFTY judged by book_index.py, once a day; None = not there yet (asked again after a minute).
    Kept apart from daily(): a missing BANKNIFTY candle never holds back the older rules."""
    import pandas as pd
    with _LOCK:
        _roll(today)
        b = STATE.setdefault("book", {"got": None, "tries": 0, "next": 0.0, "note": ""})
        if b["got"] is None and time.time() >= b["next"] and b["tries"] < FAST_TRIES * 3:
            b["tries"] += 1
            b["next"] = time.time() + RETRY_S
            try:
                prev, fr = m._prev_regular_session(today), {}
                for u, s in (*INDEX_OF.items(), ("US10Y", "^TNX")):
                    try:
                        d = m.fetch_ohlc(s, "2y", "1d")
                    except Exception as e:  # noqa: BLE001
                        if u != "US10Y":
                            raise
                        b["note"] = f"no US yield, that rule is not judged: {type(e).__name__}"
                        continue
                    day = d["Date"].astype(str).str[:10]
                    d = d[(day < today).to_numpy()].dropna(subset=["Close"])
                    d = pd.DataFrame({k: d[n].to_numpy(float) for k, n in zip("ohlc", ("Open", "High", "Low", "Close"))}, pd.to_datetime(d["Date"].astype(str).str[:10]))
                    d = d[~d.index.duplicated(keep="last")]
                    if u != "US10Y" and (not len(d) or f"{d.index[-1]:%Y-%m-%d}" != prev):
                        raise ValueError(f"{s}: last daily candle {d.index[-1] if len(d) else 'none'}, wanted {prev}")
                    fr[u] = d
                us = fr.pop("US10Y", None)
                b["got"] = K.today(fr, None if us is None else us["c"])
                print(f"[MARKET DAY] {today}: books {sorted(b['got']['events']) or 'no event'} {b['note']}")
            except Exception as e:  # noqa: BLE001
                b["note"] = f"{type(e).__name__}: {e}"
                m._remark(None, "market_day", "skipped_daily_candle_missing", None, f"books: {b['note']}"[:160])
        return b["got"]


def base(m, today):
    """{stock: close, atr, move of yesterday} once the list of breadth_shares.py is there (built in its own thread)."""
    if not B.ensure(today, m._prev_regular_session(today), m._breadth_symbols(), m._breadth_load):
        return None
    return B.STATE["lists"].get("base")


def prepare(m, today, mins) -> None:
    """B-2301 (31-Dec-2026: no hour judged after the 10:35 and 11:57 restarts): once a minute from 09:15 the list and yesterday's NIFTY / VIX are
    asked for, so they are ready before an hour is judged, not started by it. An hour that passed without a judgement gets its reason."""
    if not 555 <= mins <= HOURS[-1] + 2 * WINDOW_MIN:
        return
    with _LOCK:
        _roll(today)
        STATE.setdefault("from", mins)
    if mins <= HOURS[-1] + WINDOW_MIN:
        daily(m, today)
        base(m, today)
    for h in HOURS:
        if mins > h + WINDOW_MIN and h not in STATE["judged"]:
            before = STATE["from"] > h + WINDOW_MIN
            why = "not judged since the last restart (the bot started later)" if before else f"not judged: {STATE.get('wait') or 'no pass ran in its 15 minutes'}"
            STATE["judged"][h] = why
            if not before:
                m._remark(None, "market_day", "skipped_hour_not_judged", None, f"{h // 60}:{h % 60:02d} {why}"[:160])
            STATE.pop("wait", None)


def _tick_px(t, now_ts):
    try:
        ok = t and float(t["ltp"]) > 0 and now_ts - float(t.get("updated_at_utc") or 0) <= FRESH_S
        return float(t["ltp"]) if ok else None
    except (TypeError, ValueError, KeyError):
        return None


def judge(m, today, mins, now_ts=None) -> dict:
    """{event: {"hour", "moves"}} of today so far. Each hour is judged once, in the first minutes after it."""
    now_ts = now_ts or time.time()
    with _LOCK:
        _roll(today)
        hour = next((h for h in HOURS if h < mins <= h + WINDOW_MIN), None)
        if hour is None or hour in STATE["judged"]:
            return STATE["live"]
        d, b = daily(m, today), base(m, today)
        if not d or not b:
            STATE["wait"] = f"yesterday's NIFTY / VIX missing ({STATE['note']})" if not d else f"stock list not ready ({B.STATE['note'] or 'still being read'})"
            return STATE["live"]
        import kotak_live_feed
        ticks = kotak_live_feed.get_live_ticks()
        moves = {}
        for s, x in b.items():
            px = _tick_px(ticks.get(s), now_ts)
            if px and abs(px / x["close"] - 1) < B.MOVE_MAX:
                moves[s] = px / x["close"] - 1
        nifty = indicator15.index_px(m, ticks, "^NSEI", now_ts)
        if len(moves) < MIN_SHARE * len(b) or not nifty:
            if mins >= hour + WINDOW_MIN - 1:
                STATE["judged"][hour] = "too few live prices"
                m._remark(None, "market_day", "skipped_too_few_live_prices", None, f"{len(moves)} of {len(b)} stocks, NIFTY {nifty}")
            return STATE["live"]
        ev = events_live(moves, nifty, d["close"], d["high"])
        STATE["judged"][hour] = sorted(ev)
        for e in ev:
            STATE["live"].setdefault(e, {"hour": hour, "moves": moves})
        print(f"[MARKET DAY] {hour // 60}:{hour % 60:02d} NIFTY {nifty:.0f}, {sum(v < 0 for v in moves.values())} of {len(moves)} stocks down: {sorted(ev) or 'no event'}")
        return STATE["live"]


def too_late(tag, mins) -> bool:
    """For the real order: its rule's own entry window (and 15 minutes for a slow pass) is over."""
    r = SHARES.get(tag)
    if r is None:
        return False
    return not any(h < mins <= h + WINDOW_MIN + 15 for h in HOURS) if r["event"] in LIVE_EVENTS else mins >= DAILY_TO + 15


def due(m, side, symbol, today, mins, now_ts=None):
    """(tag, rule, atr) of the same-day rule that wants `symbol` now, or None."""
    in_daily, in_live = DAILY_FROM <= mins < DAILY_TO, any(h < mins <= h + WINDOW_MIN for h in HOURS)
    if not in_daily and not in_live:
        return None
    live = judge(m, today, mins, now_ts) if in_live else {}
    for tag, r in SHARES.items():
        if r["side"] != side:
            continue
        if r["event"] in LIVE_EVENTS:
            e = live.get(r["event"])
            if not e or not e["hour"] < mins <= e["hour"] + WINDOW_MIN:
                continue
            moves = e["moves"]
        else:
            d = daily(m, today) if in_daily else None
            b = base(m, today) if d and r["event"] in d["events"] else None
            if not b:
                continue
            moves = {s: x["move"] for s, x in b.items()}
        if symbol in pick(moves, r["pick"]):
            return tag, r, base(m, today)[symbol]["atr"]
    return None


# ------------------------------------------------------------------------------------------------------- one lot of the index
def enter(m, conn, now=None, now_ts=None) -> int:
    """View 8's step: opens the paper future of every index rule that is due, then its real twin."""
    now, now_ts = now or m.ist_now(), now_ts or time.time()
    mins, today = now.hour * 60 + now.minute, f"{now:%Y-%m-%d}"
    n = 0
    try:
        prepare(m, today, mins)
        in_daily, in_live = DAILY_FROM <= mins < DAILY_TO, any(h < mins <= h + WINDOW_MIN for h in HOURS)
        in_ind = indicator15._in(mins, indicator15.SELL_FROM, indicator15.SELL_TO)
        if not in_daily and not in_live and not in_ind:
            return 0
        live = judge(m, today, mins, now_ts) if in_live else {}
        d = daily(m, today) if in_daily or in_live else None
        bk = book_daily(m, today) if in_daily else None
        with _LOCK:
            _roll(today)
        for tag, r in INDEX.items():
            on = r["event"] in LIVE_EVENTS and r["event"] in live and live[r["event"]]["hour"] < mins <= live[r["event"]]["hour"] + WINDOW_MIN \
                or r["event"] not in LIVE_EVENTS and in_daily and d and r["event"] in d["events"] \
                or r["event"] == HOLIDAY and in_daily and after_holiday(m, today) \
                or "atr_k" in r and bk and r["event"] in bk["events"] \
                or r["event"] == IND15 and in_ind and tag not in STATE["done"] and indicator15.index_sell(m, INDEX_OF[r["u"]], now, now_ts)
            m._remark(tag, "view8_9", m._srm.SCANNED)
            if on and tag not in STATE["done"]:
                n += _open(m, conn, tag, r, now, now_ts, today)
    except Exception as e:  # noqa: BLE001
        m._FNO_FUT_HEALTH["last_error"] = f"market day: {str(e)[:180]}"
        print(f"[MARKET DAY] index entries failed (non-fatal): {type(e).__name__}: {str(e)[:200]}")
    return n


def _open(m, conn, tag, r, now, now_ts, today) -> int:
    def note(why, detail=""):
        m._FNO_FUT_SKIPS.append({"ts": now_ts, "engine": ENGINE, "symbol": r["u"], "src_entry_ts": None, "reason": why, "detail": f"{tag} {detail}".strip()})
        del m._FNO_FUT_SKIPS[:-300]
    if "atr_k" in r:
        bk = STATE["book"]["got"]
        r = dict(r, stop=round(r["atr_k"] * bk["atr_pct"][r["u"]], 2))
        if r["event"].startswith("gap_tuesday") and tag not in STATE["done"]:
            import kotak_live_feed
            spot = indicator15.index_px(m, kotak_live_feed.get_live_ticks(), INDEX_OF[r["u"]], now_ts)
            if not spot:
                return 0                # asked again until the window ends
            if spot <= bk["high3"][r["u"]]:
                STATE["done"].add(tag)
                note("skipped_not_over_the_3_day_high", f"{spot:.0f} against {bk['high3'][r['u']]:.0f}")
                return 0
    if conn.execute(f"SELECT 1 FROM {m._FNO_FUT_TABLE} WHERE tag = ? AND (status = 'open' OR day = ?) LIMIT 1", (tag, today)).fetchone():
        STATE["done"].add(tag)      # one position a rule, one entry a day (a restart included)
        return 0
    fut = (m._fno_fut_legs().get(r["u"]) or {}).get("future")
    px = m._fno_fut_price(fut["token"], now_ts) if fut else None
    lot = float((fut or {}).get("lot_size") or 0)
    if not px or lot <= 0:
        note("skipped_index_future_not_in_feed")       # asked again until the window ends
        return 0
    STATE["done"].add(tag)
    exp = str(fut.get("expiry"))[:10]
    if (dt.date.fromisoformat(exp) - now.date()).days < m._ffh.MIN_DTE_TO_OPEN and r["hold"]:
        note("skipped_near_expiry", exp)
        return 0
    stop = px * (1 - r["side"] * r["stop"] / 100.0)
    row = {"view": 8, "tag": tag, "day": today, "status": "open", "src_engine": ENGINE, "src_strategy": r["event"], "symbol": r["u"],
           "direction": "long" if r["side"] > 0 else "short", "src_entry_ts": int(now_ts), "src_entry_price": px, "opened_ts": now_ts, "lot_size": lot,
           "fut_symbol": fut.get("kotak_trading_symbol"), "fut_token": str(fut["token"]), "fut_expiry": exp, "fut_entry": px, "fut_last": px,
           "last_ts": now_ts, "state": json.dumps({"stop": round(stop, 2)}),
           "open_reason": f"{SAY[r['event']]}; stop {stop:.2f} ({r['stop']}%), " + (f"out after {r['hold']} sessions" if r["hold"] else "out 15:15 IST")}
    conn.execute(f"INSERT OR IGNORE INTO {m._FNO_FUT_TABLE} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    conn.commit()                    # no write lock is held through the Kotak calls
    if r.get("paper"):
        return 1
    try:
        real_open(m, conn, tag, r, now)
    except Exception as e:  # noqa: BLE001 - the paper trade stands
        print(f"[MARKET DAY] real entry of {tag} failed: {type(e).__name__}: {str(e)[:200]}")
        m._remark_error(tag, "view8_9", "real entry", e, r["u"])
    conn.commit()
    return 1


def exit_reason(m, row, fpx, now):
    """Why the paper trade ends now, or None."""
    r, today, mins = INDEX.get(row["tag"]), f"{now:%Y-%m-%d}", now.hour * 60 + now.minute
    if r is None:
        return "retired_variant_close"
    try:
        stop = float(json.loads(row["state"] or "{}")["stop"])
    except Exception:  # noqa: BLE001
        return "state_lost_close"    # never carried without a stop, even on paper
    if fpx and (float(fpx) - stop) * r["side"] <= 0:
        return f"stop_{r['stop']:g}pct" if r["stop"] else f"stop_{r['atr_k']:g}atr"
    if row["fut_expiry"] <= today and mins >= DAY_OUT_MIN:
        return "expiry_day_close"
    if not r["hold"]:
        return "stale_prev_day_close" if row["day"] < today else "same_day_1515" if mins >= DAY_OUT_MIN else None
    import oi_washout
    held = oi_washout.held_days(m, row["day"], now.date())
    if held > r["hold"] or held >= r["hold"] and mins >= HOLD_OUT_MIN:
        return f"time_{r['hold']}d" + ("_late" if held > r["hold"] else "")
    return None


def closed(m, conn, row, reason, src=None, label="B-2267") -> None:
    """The paper trade has closed: its real leg goes too (the future, or the put that stood in for it)."""
    import fo_directional as D
    try:
        D.close_for(m, conn, src or SRC, row["tag"], f"{label} paper trade closed: {reason}")
        leg = conn.execute("SELECT * FROM real_fo_positions WHERE strategy_tag = ?", (m.IDX_IP_REAL_PREFIX + row["tag"],)).fetchone()
        if leg is not None:
            m._close_real_fo_option_leg(conn, leg, f"{label} {row['tag']}: paper trade closed ({reason}), exit")
        conn.commit()
    except Exception as e:  # noqa: BLE001 - the leg keeps its stop and its own day-end exit
        print(f"[MARKET DAY] real exit of {row['tag']} failed: {type(e).__name__}: {str(e)[:200]}")


def must_close(m, r):
    """fo_directional's governance: a real leg that has outlived its rule."""
    x, now = INDEX.get(r["strategy_tag"]), m.ist_now()
    mins, today = now.hour * 60 + now.minute, f"{now:%Y-%m-%d}"
    if x is None:
        return "its rule no longer exists"
    if not x["hold"] and (r["day"] < today or mins >= DAY_OUT_MIN):
        return "same-day rule: out by 15:15 IST"
    import oi_washout
    if x["hold"]:
        held = oi_washout.held_days(m, r["day"], now.date())
        if held > x["hold"] or held >= x["hold"] and mins >= HOLD_OUT_MIN:
            return f"held {x['hold']} sessions"
    if r["expiry"] and str(r["expiry"])[:10] <= today and mins >= DAY_OUT_MIN:
        return "expiry day"
    return None


def real_open(m, conn, tag, r, now, src=None) -> str:
    """One real lot: the future when every limit holds, else (same-day shorts) a put through the index-option path and its own limits."""
    import fo_directional as D
    import nse_fo_chain
    key, side = f"DIR:MKD:{r['u']}:{'S' if r['side'] < 0 else 'B'}", "S" if r["side"] < 0 else "B"

    def skip(status, detail, sym=None, px=None):
        m._log_real_fo_attempt(conn, key, side, status, kotak_trading_symbol=sym, price_est=px, detail=f"{detail}; strategy_tag={tag}")
        conn.commit()
        return status
    if not m.is_real_fo_trading_enabled() or not m._switch_allows_entries(conn):
        return skip("skipped_switch_off", "F&O or ALL TRADING switch is off")
    ok, why = m._viability_verdict(tag)
    if not ok:
        return skip("skipped_strategy_not_viable", why)
    got, spot = "no_future", None
    c, err = nse_fo_chain.select_nse_future(r["u"])
    px = m._option_ltp(c) if c else None
    if not c or not px:
        skip("skipped_no_contract", f"index future: {err or 'no price'}")
    else:
        low = m._win_rate_lot_block(conn, tag)          # B-2262
        d = m._registry_entry(tag)
        stats = {"pfnet": d.metrics.pfnet, "trades": d.metrics.n_trades, "viable": ok, "why": why}
        stop = float(px) * (1 - r["side"] * r["stop"] / 100.0)
        v = {"choice": "none", "why": low} if low else D.decide(m, conn, "future", c, side, float(px), stop, stats)
        if v["choice"] == "future":
            got = D.open_leg(m, conn, leg_key=key, kind="future", side=side, src=src or SRC, src_key=tag, contract=c, price=float(px), stop=stop, tag=tag,
                             reason=f"{'B-2308' if src else 'B-2267'} {r.get('say') or SAY[r['event']]}; {v['why']}")
            if got != "not_sent":
                return got
        else:
            got = skip("skipped_future_limits", str(v["why"]).replace("as today (shares as today): ", "").replace("as today", "no future"), c["kotak_trading_symbol"], px)
    if not r.get("put"):
        return got
    import kotak_live_feed
    spot = indicator15.index_px(m, kotak_live_feed.get_live_ticks(), INDEX_OF[r["u"]], time.time())
    if not spot:
        return skip("skipped_no_index_spot", "put instead of the future")
    m._maybe_place_real_fo_option_entry(conn, INDEX_OF[r["u"]], spot, tag, "put", tag_col=m.IDX_IP_REAL_PREFIX + tag, pick="most_active",
                                        lots_fn=m._idx_ip_lots_fn, index_entry=spot, index_stop=spot * (1 + r["stop"] / 100.0))
    return "put_asked"


def status() -> dict:
    d = STATE.get("daily") or {}
    return {"day": STATE.get("day"), "yesterday": sorted(d.get("events") or []), "judged": {f"{h // 60}:{h % 60:02d}": v for h, v in (STATE.get("judged") or {}).items()},
            "note": STATE.get("note") or None,
            "books": {"events": sorted(((STATE.get("book") or {}).get("got") or {}).get("events") or []), "note": (STATE.get("book") or {}).get("note") or None},
            "stock_list": {"ready": bool(B.STATE["ready"] and B.STATE["day"] == STATE.get("day")), "tries": B.STATE["tries"], "note": B.STATE["note"] or None,
                           "stocks": len(B.STATE["lists"].get("base") or {})}}
