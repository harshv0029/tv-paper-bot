"""B-2123 (user 2026-12-22 "Okay proceed"): open-interest washout, View 8 stock futures, PAPER ONLY. No Kotak order call here
(tests/test_b2123_oi_washout.py asserts it). `m` is the main module.

Signal (research docs/research/fno_oi_20261222.py): total stock-futures OI over all expiries down 10% or more in 5 trading days AND
the stock down more than 0.5 x ATR14 x sqrt(5) over the same 5 days. The list is made after the close by
scripts/oi_washout_signals.py (market-history.yml) and published as a release asset, never as a commit, so it cannot restart the
bot. Entry: 1 lot of the near-month future on the next trading day. Stop 4 x ATR; stop moves to the entry once a day closes 0.5R
up; out near the close of the 10th trading day. One open trade per stock (tested: PFnet 1.76 against 1.75 for every signal).

A trade that meets its contract's expiry is rolled: marked at 15:15 IST on expiry day and carried into the next contract the next
morning. The next contract is not in the feed on expiry day, so its 15:15 price is taken as the old price x (next future / share
price) seen in the morning: the overnight move counts, the higher price of the later contract does not count as profit.

B-2165 (user 2026-12-22 "Yes"): second variant, same engine, own open trades. Signal (docs/research/
fno_oi_b2165_expiry_20261222.py): FIRST close under the lowest low of the previous 55 days AND total stock-futures OI down more than
5% in 5 days. Long on the next trading day, stop 1.5 x ATR, breakeven at 0.5R, out near the close of the 3rd trading day."""
from __future__ import annotations

import datetime as dt
import json
import math
import time

ENGINE = "oi_washout"
TAG = "oi_washout_fut__w5_t10__long__1d__atr4d0_be0d5_h10__v1"
TAG_BRK = "fno_oi_brk__brk55dnoidn5_stk__long__1d__atr1d5_be0d5_h3__v1"
VARIANTS = ({"view": 8, "tag": TAG, "hedge": None}, {"view": 8, "tag": TAG_BRK, "hedge": None})
WINDOW, OI_DROP, PX_ATR = 5, 0.10, 0.5
BRK_DAYS, BRK_OI_DROP = 55, 0.05
ATR_K, BE_R, HOLD_DAYS = 4.0, 0.5, 10
# tag -> key of its signals in the list, stop in ATR, trading days held, name of the source strategy
RULES = {TAG: {"key": "signals", "atr_k": ATR_K, "hold": HOLD_DAYS, "src": "oi_washout_w5_t10"},
         TAG_BRK: {"key": "breakdowns", "atr_k": 1.5, "hold": 3, "src": "brk55_dn_oidn5"}}
OPEN_FROM_MIN, OPEN_TO_MIN = 9 * 60 + 16, 10 * 60 + 30
DAY_END_MIN, EXPIRY_MIN = 15 * 60 + 20, 15 * 60 + 15
ROLL_NO_SPOT_S, ROLL_GIVE_UP_MIN = 600, 11 * 60
RETRY_S, MAX_JUMP = 300, 0.25
ASSET = "oi_washout_signals.json"
URL = "https://github.com/{repo}/releases/download/market-data-v1/" + ASSET

_ST: dict = {"day": None, "payload": None, "retry_at": 0.0, "error": None, "done": set(), "noted": False}


def compute(cash, oi, day) -> dict:
    """{sym: {...}} of the stocks that fire on `day`, per variant. cash: sym, ts, o, h, l, c, adj daily bars; oi: sym, date, oi (all expiries
    summed). Same arithmetic as the research. Also returns how many stocks could be judged."""
    import pandas as pd
    day, fired, brk, judged, judged_brk, missing = pd.Timestamp(day), {}, {}, 0, 0, []
    groups = {s: x for s, x in cash.groupby("sym")}
    for s, f in oi.groupby("sym"):
        if not (f["date"] == day).any():
            continue
        x = groups.get(s)
        if x is None or not (x["ts"] == day).any():
            missing.append(s)
            continue
        x = x[x["ts"] <= day].sort_values("ts").drop_duplicates("ts")
        x = x.merge(f[["date", "oi"]], left_on="ts", right_on="date", how="left").reset_index(drop=True)
        r = x["adj"] / x["c"] if x["adj"].notna().all() else 1.0
        hi, lo, c = x["h"] * r, x["l"] * r, x["c"] * r
        pc = c.shift()
        tr = pd.concat([hi - lo, (hi - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1, skipna=False)
        atr = tr.rolling(14).mean().iloc[-1]
        if len(x) < 21 or not atr > 0:
            missing.append(s)
            continue
        judged += 1
        doi = x["oi"].iloc[-1] / x["oi"].iloc[-1 - WINDOW] - 1
        move = (c.iloc[-1] / c.iloc[-1 - WINDOW] - 1) / (atr / c.iloc[-1] * math.sqrt(WINDOW))
        k = x["c"].iloc[-1] / c.iloc[-1]
        row = {"sym": s, "close": round(float(x["c"].iloc[-1]), 4), "atr": round(float(atr * k), 4),
               "oi_chg_pct": round(float(doi * 100), 2), "move_atr": round(float(move), 3)}
        if abs(doi) < 1.5 and doi < -OI_DROP and move < -PX_ATR:
            fired[s] = row
        low = lo.rolling(BRK_DAYS).min().shift()  # B-2165: lowest low of the 55 days before each bar
        if len(x) > BRK_DAYS + 1 and low.iloc[-2:].notna().all():
            judged_brk += 1
            if abs(doi) < 1.5 and doi < -BRK_OI_DROP and c.iloc[-1] < low.iloc[-1] and c.iloc[-2] >= low.iloc[-2]:
                brk[s] = dict(row, low55=round(float(low.iloc[-1] * k), 4))
    return {"signals": fired, "breakdowns": brk, "judged": judged, "judged_brk": judged_brk, "missing": sorted(missing)}


# ---------------------------------------------------------------- live side
def _note(m, now_ts, sym, why, detail=""):
    m._FNO_FUT_SKIPS.append({"ts": now_ts, "engine": ENGINE, "symbol": sym, "src_entry_ts": None, "reason": why,
                             "detail": str(detail)[:160]})
    del m._FNO_FUT_SKIPS[:-300]


def _prev_day(m, d: dt.date) -> dt.date:
    d -= dt.timedelta(days=1)
    while not m._nse_regular_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def _fetch(m) -> dict:
    import os
    r = m.requests.get(URL.format(repo=os.environ.get("GITHUB_SYNC_REPO", "harshv0029/tv-paper-bot")), timeout=6)
    r.raise_for_status()
    return r.json()


def payload(m, now, now_ts):
    """Last trading day's list, or None. Asked again every 5 min until it arrives; an older list is never used."""
    today = f"{now:%Y-%m-%d}"
    if _ST["day"] != today:
        _ST.update(day=today, payload=None, retry_at=0.0, error=None, done=set(), noted=False)
    if _ST["payload"] is None and now_ts >= _ST["retry_at"]:
        _ST["retry_at"] = now_ts + RETRY_S
        try:
            p, want = _fetch(m), f"{_prev_day(m, now.date()):%Y-%m-%d}"
            if p.get("signal_date") == want:
                _ST["payload"] = p
            else:
                _ST["error"] = f"list is for {p.get('signal_date')}, need {want}"
        except Exception as e:  # noqa: BLE001
            _ST["error"] = str(e)[:140]
    return _ST["payload"]


def status() -> dict:
    p = _ST["payload"] or {}
    return {"asked_day": _ST["day"], "signal_date": p.get("signal_date"), "signals": len(p.get("signals") or []),
            "breakdowns": len(p.get("breakdowns") or []), "judged": p.get("judged"), "judged_brk": p.get("judged_brk"), "last_error": None if p else _ST["error"]}


def _epoch(day: str) -> int:  # 15:30 IST of the signal day
    return int((dt.datetime.fromisoformat(day) + dt.timedelta(hours=10)).replace(tzinfo=dt.timezone.utc).timestamp())


def _state(row) -> dict:
    try:
        return json.loads(row["state"] or "{}")
    except (ValueError, TypeError, IndexError, KeyError):
        return {}


def roll_cost(row) -> float:
    """Extra brokerage and taxes of the rolls so far, added to the closing cost."""
    return float(_state(row).get("roll_cost") or 0.0)


def enter(m, conn, now=None, now_ts=None) -> int:
    now, now_ts = now or m.ist_now(), now_ts or time.time()
    mins = now.hour * 60 + now.minute
    if not OPEN_FROM_MIN <= mins <= OPEN_TO_MIN + 5:
        return 0
    try:
        return _enter(m, conn, now, now_ts, mins)
    except Exception as e:  # noqa: BLE001
        m._FNO_FUT_HEALTH["last_error"] = f"oi washout: {str(e)[:180]}"
        print(f"[OI_WASHOUT] entries failed (non-fatal): {str(e)[:200]}")
        return 0


def _enter(m, conn, now, now_ts, mins) -> int:
    p = payload(m, now, now_ts)
    if p is None:
        if mins > OPEN_TO_MIN and not _ST["noted"]:
            _ST["noted"] = True
            _note(m, now_ts, "ALL", "skipped_no_signal_list", _ST["error"] or "")
        return 0
    legs, n, src = None, 0, _epoch(p["signal_date"])
    for tag, rule, s in [(t, r, s) for t, r in RULES.items() for s in p.get(r["key"]) or []]:
        u, done = s["sym"], (tag, s["sym"])  # each variant decides for itself, so both can hold the same stock
        if done in _ST["done"]:
            continue
        if conn.execute(f"SELECT 1 FROM {m._FNO_FUT_TABLE} WHERE tag = ? AND symbol = ? AND (status = 'open' OR "
                        "CAST(src_entry_ts AS INTEGER) = ?) LIMIT 1", (tag, u, src)).fetchone():
            _ST["done"].add(done)
            continue
        legs = m._fno_fut_legs() if legs is None else legs
        fut = (legs.get(u) or {}).get("future")
        px = m._fno_fut_price(fut["token"], now_ts) if fut else None
        lot = float((fut or {}).get("lot_size") or 0)
        if not px or lot <= 0:  # asked again every pass until the window ends
            if mins > OPEN_TO_MIN:
                _ST["done"].add(done)
                _note(m, now_ts, u, "skipped_future_not_in_feed" if not fut or lot <= 0 else "skipped_future_no_price")
            continue
        _ST["done"].add(done)
        exp = str(fut.get("expiry"))[:10]
        if mins > OPEN_TO_MIN:
            _note(m, now_ts, u, "skipped_too_late_for_open_entry")
        elif (dt.date.fromisoformat(exp) - now.date()).days < m._ffh.MIN_DTE_TO_OPEN:
            _note(m, now_ts, u, "skipped_near_expiry", f"{fut.get('kotak_trading_symbol')} {exp}")
        elif abs(px / float(s["close"]) - 1) > MAX_JUMP:
            _note(m, now_ts, u, "skipped_price_jump", f"future {px}, signal close {s['close']}: bonus / split?")
        else:
            st = {"risk": round(rule["atr_k"] * float(s["atr"]), 4), "since_expiry": s.get("since_expiry"), "roll_cost": 0.0}
            row = {"view": 8, "tag": tag, "day": f"{now:%Y-%m-%d}", "status": "open", "src_engine": ENGINE,
                   "src_strategy": rule["src"], "symbol": u, "direction": "long", "src_entry_ts": src,
                   "src_entry_price": s["close"], "opened_ts": now_ts, "lot_size": lot,
                   "fut_symbol": fut.get("kotak_trading_symbol"), "fut_token": str(fut["token"]), "fut_expiry": exp,
                   "fut_entry": px, "fut_last": px, "last_ts": now_ts, "state": json.dumps(st),
                   "open_reason": f"futures OI {s['oi_chg_pct']}% and price {s['move_atr']} ATR in 5 days to {p['signal_date']}; "
                                  + (f"first close under the 55-day low {s['low55']}; " if "low55" in s else "") +
                                  f"stop {px - st['risk']:.2f}, {s.get('since_expiry')} trading days after expiry"}
            cur = conn.execute(f"INSERT OR IGNORE INTO {m._FNO_FUT_TABLE} ({','.join(row)}) VALUES "
                               f"({','.join('?' * len(row))})", tuple(row.values()))
            n += cur.rowcount or 0
    return n


def held_days(m, first: str, today: dt.date) -> int:
    """Trading days from the entry day to today, both included (research: exit at the close of day 10)."""
    d, n = dt.date.fromisoformat(first), 0
    while d <= today:
        n += bool(m._nse_regular_trading_day(d))
        d += dt.timedelta(days=1)
    return n


def exit_reason(m, conn, row, fpx, now, now_ts):
    try:
        return _exit(m, conn, row, fpx, now, now_ts)
    except Exception as e:  # noqa: BLE001
        m._FNO_FUT_HEALTH["last_error"] = f"oi washout exit {row['symbol']}: {str(e)[:150]}"
        print(f"[OI_WASHOUT] exit check failed (non-fatal): {str(e)[:200]}")
        return None


def _save(m, conn, row, st, **cols):
    cols["state"] = json.dumps(st)
    conn.execute(f"UPDATE {m._FNO_FUT_TABLE} SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?",
                 (*cols.values(), row["id"]))


def _exit(m, conn, row, fpx, now, now_ts):
    st, today, mins = _state(row), f"{now:%Y-%m-%d}", now.hour * 60 + now.minute
    entry, risk, held = float(row["fut_entry"]), float(st.get("risk") or 0), held_days(m, row["day"], now.date())
    rule = RULES.get(row["tag"]) or RULES[TAG]
    hold = rule["hold"]
    if risk <= 0:
        return "state_lost_close"  # no stop can be computed: never carried unprotected, even on paper
    if row["fut_expiry"] < today:
        return _roll(m, conn, row, st, now, now_ts, mins)
    if not fpx:
        return f"time_{hold}d_late" if held > hold else None
    if abs(fpx / float(row["fut_last"] or entry) - 1) > MAX_JUMP:
        fut = (m._fno_fut_legs().get(row["symbol"]) or {}).get("future") or {}
        lot, new_lot = float(row["lot_size"]), float(fut.get("lot_size") or 0)
        _note(m, now_ts, row["symbol"], "warning_price_jump", f"{row['fut_last']} -> {fpx}, lot {lot:g} -> {new_lot:g}")
        if new_lot > 0 and new_lot != lot:  # bonus / split: the exchange rescales the contract, its value is unchanged
            f = lot / new_lot
            _save(m, conn, row, dict(st, risk=round(risk * f, 4)), lot_size=new_lot, fut_entry=round(entry * f, 4))
            return None
    stop = entry if st.get("be_day") and st["be_day"] < today else entry - risk
    if fpx <= stop:
        return "breakeven_stop" if stop == entry else f"stop_{rule['atr_k']:g}atr"
    if held > hold:
        return f"time_{hold}d_late"
    if mins >= DAY_END_MIN:
        if held >= hold:
            return f"time_{hold}d"
        if not st.get("be_day") and fpx >= entry + BE_R * risk:
            _save(m, conn, row, dict(st, be_day=today))  # works from the next day, as in the research
    return None


def _roll(m, conn, row, st, now, now_ts, mins):
    """First passes after the contract expired. Until the next contract has a price the trade waits at its last mark."""
    hold = (RULES.get(row["tag"]) or RULES[TAG])["hold"]
    if held_days(m, row["day"], now.date()) > hold:
        return f"time_{hold}d_late"
    fut = (m._fno_fut_legs().get(row["symbol"]) or {}).get("future")
    new = m._fno_fut_price(fut["token"], now_ts) if fut and str(fut.get("expiry"))[:10] > row["fut_expiry"] else None
    if not new:
        return "roll_failed" if mins >= ROLL_GIVE_UP_MIN else None
    spot = m._news_live_ltp(row["symbol"] + ".NS", now_ts)
    if not spot:
        first = st.setdefault("roll_wait_ts", now_ts)
        if now_ts - first < ROLL_NO_SPOT_S:
            _save(m, conn, row, st)
            return None
    old = float(row["fut_last"])
    at = old * new / spot if spot else new  # no share price: the overnight move is left out
    lot = float(row["lot_size"])
    cost = m._ffh.round_trip_cost("fut", at * lot, old * lot)
    st.pop("roll_wait_ts", None)
    st.update(roll_cost=round(float(st.get("roll_cost") or 0) + cost, 2))
    st.setdefault("rolls", []).append({"day": f"{now:%Y-%m-%d}", "from": row["fut_symbol"], "old": old, "new": round(at, 2)})
    entry = float(row["fut_entry"]) + at - old  # keeps the profit so far; the stop distance is unchanged
    _save(m, conn, row, st, fut_symbol=fut.get("kotak_trading_symbol"), fut_token=str(fut["token"]),
          fut_expiry=str(fut["expiry"])[:10], fut_entry=round(entry, 4), fut_last=new, last_ts=now_ts,
          open_reason=f"{row['open_reason'] or ''}; rolled {row['fut_symbol']} {old} -> {fut.get('kotak_trading_symbol')} {at:.2f}"
                      + ("" if spot else " (overnight move not counted)"))
    return None
