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
5% in 5 days. Long on the next trading day, stop 1.5 x ATR, breakeven at 0.5R, out near the close of the 3rd trading day.

B-2151: third variant, same engine, own open trades. On the first session of a month the 10 stock futures with the highest roll return
(near contract dear against the next one, per year) are bought on the next trading day. Stop 4 x ATR, no breakeven step, out near the
close of the 20th trading day (docs/research/roll_return_stops_20261223.py: PFnet 1.26 at 0.35% cost on 604 trades 2021-2026, 0.98 for
buying every stock future that day).

B-2218 (B-2022 daily discovery, 24-Dec-2026): fourth and fifth variant, the drift around the monthly expiry. Of the stock futures that lost
more than 0.5 ATR14 x sqrt(20) in 20 days, the 20 weakest are (a) bought the day after the monthly expiry, (b) sold short four trading days
before the expiry day. Both: stop 4 x ATR, breakeven at 0.5R, out near the close of the 5th trading day (docs/research/
expiry_drift_20261224.py: PFnet 2.76 on 1,120 trades and 1.76 on 1,127 at 0.10% cost).

B-2240 (B-2022 daily discovery, 28-Dec-2026): sixth and seventh variant, the turn of the month. The 20 stock futures whose last 63 sessions
gained most overnight (open against the close before) compared with inside the day (close against open) are (a) bought on the first
trading day of a month, out near the close of the 3rd day, (b) sold short when 9 trading days of the month are left after that day, out near
the close of the 5th day. Both: stop 4 x ATR, no breakeven step (docs/research/month_turn_20261228.py: PFnet 1.90 on 1,396 trades and 1.52
on 1,399 at 0.10% cost; every stock on the same days 1.53 and 1.15).

B-2265 (B-2022 daily discovery, 30-Dec-2026): eighth and ninth variant, after a day on which nearly every F&O stock moved the same way.
(a) 70% or more of them fell on two sessions in a row: the 20 with the lowest night63 (B-2240) are bought at the next open, out near the close
of the 3rd day. (b) 90% or more rose in one session: the 20 closest to their 250-day high are bought, out near the close of the 10th day.
Neither fires when it was already true on one of the 5 sessions before. Both: stop 4 x ATR, no breakeven step
(docs/research/breadth_washout_20261230.py: PFnet 1.79 on 1,039 trades and 2.98 on 539 at 0.10% cost; every stock then 1.31 and 2.24).

B-2314 (B-2022 daily discovery, 31-Dec-2026, for 18, 23, 29 and 31-Dec): seven sector rules, SECTOR_RULES. After S&P 500 falls 1.5% in a session: buy
autos and banks. After copper falls 4% in 5 sessions: sell metals short for one day. After India VIX falls 8%: buy IT and drug makers. After NIFTY
rises 3 (4) sessions running: buy fuel, paint, tyre and airline names (banks). None fires when it was already true on one of the 5 sessions before.
The S&P 500 and copper closes come after the list is made, so the bot reads them itself in the morning (world_move()). All: stop 4 x ATR, no breakeven
(docs/research/event_days_20261231.py: PFnet 1.64 to 3.38 at 0.10% cost).

B-2343 / B-2344 (B-2022 daily discovery, 1-Jan-2027): a sector falls 2.5 standard deviations or more against NIFTY in one session (SHOCK_SECTORS, equal weight,
the 120 sessions before; not within 5 sessions of its last such fall): its F&O stocks are bought for 10 sessions (View 8), and BANKNIFTY with an
at-the-money put (View 9). Stop 4 x ATR (docs/research/sector_shock_20270101.py: PFnet 2.25 on 1,054 trades and 2.18 on 87).

B-2353 / B-2354 (user 2027-01-01, book 14: Price Action Trading): a failed spike at the 5-day high is sold short (stop 0.5 x ATR, target 3 times the
stop, out on the 10th day) and a two-bar reversal at the 5-day low is bought (stop 4 x ATR, out on the 20th day), bar_lists()
(docs/research/books_13_16: PFnet 1.30 on 1,696 trades at 0.10% cost and 1.56 on 1,205, 2021-2026).

B-2361 to B-2364 (book 24: Kennedy, price bars and chart patterns): rejection day bought and, in a falling share, sold; a failed new low bought and a
popgun sold, both in a falling share, setup_lists() (docs/research/books_17_25: PFnet 1.58, 1.52, 1.55 and 1.13 at 0.10% cost)."""
from __future__ import annotations

import datetime as dt
import json
import math
import time

import book_rules
import book_rules2
import fut_combos

ENGINE = "oi_washout"
TAG = "oi_washout_fut__w5_t10__long__1d__atr4d0_be0d5_h10__v1"
TAG_BRK = "fno_oi_brk__brk55dnoidn5_stk__long__1d__atr1d5_be0d5_h3__v1"
TAG_ROLL = "rollreturn__highest_mr__long__1d__atr4d0_exitfixed_f1day_hold20_n10_c0d35__v1"
TAG_EXP_L = "expiry_fut__exp0_weak20__long__1d__atr4d0_be0d5_h5__v1"
TAG_EXP_S = "expiry_fut__expm5_weak20__short__1d__atr4d0_be0d5_h5__v1"
TAG_MON_L = "month_fut__last_night63__long__1d__atr4d0_exitfixed_h3__v1"
TAG_MON_S = "month_fut__left10_night63__short__1d__atr4d0_exitfixed_h5__v1"
TAG_WASH = "breadth_fut__down70x2_night63lo__long__1d__atr4d0_exitfixed_h3__v1"
TAG_THRUST = "breadth_fut__up90_hi250__long__1d__atr4d0_exitfixed_h10__v1"
SECTORS = {
    "auto": "APOLLOTYRE ASHOKLEY BAJAJ-AUTO BHARATFORG BOSCHLTD EICHERMOT HEROMOTOCO M&M MARUTI MOTHERSON TVSMOTOR",
    "bank": "AUBANK AXISBANK BANDHANBNK BANKBARODA CANBK FEDERALBNK HDFCBANK ICICIBANK IDFCFIRSTB INDIANB INDUSINDBK KOTAKBANK PNB SBIN UNIONBANK",
    "metal": "APLAPOLLO HINDALCO HINDCOPPER HINDZINC JINDALSTEL JSWSTEEL NATIONALUM NMDC SAIL TATASTEEL VEDL",
    "it": "COFORGE HCLTECH INFY KPITTECH LTTS MPHASIS OFSS PERSISTENT TATAELXSI TCS TECHM WIPRO",
    "pharma": "ALKEM AUROPHARMA BIOCON CIPLA DIVISLAB DRREDDY GLENMARK LAURUSLABS LUPIN MANKIND SUNPHARMA TORNTPHARM ZYDUSLIFE",
    "fuel": "APOLLOTYRE ASIANPAINT BALKRISIND BERGEPAINT BPCL HINDPETRO INDIGO IOC MRF PIDILITIND"}
SECTOR_RULES = {   # tag -> list key, sector, side, sessions held, what must be true; world = (Yahoo symbol, sessions, fall)
    "event_fut__us15dn_auto__long__1d__atr4d0_exitfixed_h10__v1": ("us15_auto", "auto", 1, 10, {"world": ("^GSPC", 1, 0.015), "say": "S&P 500 fell 1.5% or more"}),
    "event_fut__us15dn_bank__long__1d__atr4d0_exitfixed_h10__v1": ("us15_bank", "bank", 1, 10, {"world": ("^GSPC", 1, 0.015), "say": "S&P 500 fell 1.5% or more"}),
    "event_fut__copper4dn5_metal__short__1d__atr4d0_exitfixed_h1__v1": ("copper4_metal", "metal", -1, 1, {"world": ("HG=F", 5, 0.04), "say": "copper fell 4% or more in 5 sessions"}),
    "event_fut__vix8dn_it__long__1d__atr4d0_exitfixed_h5__v1": ("vix8_it", "it", 1, 5, {"vix": 0.08, "say": "India VIX fell 8% or more"}),
    "event_fut__vix8dn_pharma__long__1d__atr4d0_exitfixed_h10__v1": ("vix8_pharma", "pharma", 1, 10, {"vix": 0.08, "say": "India VIX fell 8% or more"}),
    "event_fut__nifty3up_fuel__long__1d__atr4d0_exitfixed_h5__v1": ("up3_fuel", "fuel", 1, 5, {"up": 3, "say": "NIFTY rose 3 sessions running"}),
    "event_fut__nifty4up_bank__long__1d__atr4d0_exitfixed_h5__v1": ("up4_bank", "bank", 1, 5, {"up": 4, "say": "NIFTY rose 4 sessions running"})}
EVENT_FRESH = 5
SHOCK_SECTORS = {
    "IT": SECTORS["it"], "metals": SECTORS["metal"], "banks": SECTORS["bank"], "drug makers": SECTORS["pharma"],
    "fuel, paint and tyres": "BPCL HINDPETRO IOC ASIANPAINT BERGEPAINT PIDILITIND INDIGO MRF APOLLOTYRE BALKRISIND",
    "oil, gas and coal": "ONGC OIL GAIL PETRONET COALINDIA RELIANCE",
    "autos": "MARUTI M&M BAJAJ-AUTO HEROMOTOCO EICHERMOT TVSMOTOR ASHOKLEY BHARATFORG MOTHERSON BOSCHLTD",
    "gold": "TITAN MUTHOOTFIN MANAPPURAM KALYANKJIL", "realty": "DLF GODREJPROP OBEROIRLTY PRESTIGE LODHA PHOENIXLTD",
    "consumer goods": "HINDUNILVR ITC NESTLEIND BRITANNIA DABUR MARICO COLPAL TATACONSUM GODREJCP"}
SHOCK_Z, SHOCK_WINDOW, SHOCK_MIN = 2.5, 120, 80
TAG_SHOCK = "sector_shock_fut__z2d5_members__long__1d__atr4d0_exitfixed_h10__v1"
TAG_SHOCK_IDX = "sector_shock_fut__banknifty_atmput__long__1d__atr4d0_exitfixed_h10__v1"
TAG_SPIKE = "book14_fut__failedspike_hi5__short__1d__atr0d5_tp3R_h10__v1"
TAG_TWOBAR = "book14_fut__twobar_lo5__long__1d__atr4d0_exitfixed_h20__v1"
SETUP_RULES = {   # B-2361 to B-2364: tag -> (list, stop x ATR, sessions, target x stop, side)
    "book24_fut__rejectionday__long__1d__atr4d0_exitfixed_h20__v1": ("rejection_long", 4.0, 20, None, 1),
    "book24_fut__rejectionday_downtrend__short__1d__atr0d5_tp3R_h5__v1": ("rejection_short", 0.5, 5, 3, -1),
    "book24_fut__failednewlow_downtrend__long__1d__atr4d0_tp1d5R_h20__v1": ("newlow_long", 4.0, 20, 1.5, 1),
    "book24_fut__popgun_downtrend__short__1d__atr0d5_tp3R_h20__v1": ("popgun_short", 0.5, 20, 3, -1)}
BOOK_FUT = {**book_rules.FUT, **book_rules2.FUT}   # B-2375, B-2386
VARIANTS = tuple({"view": 8, "tag": t, "hedge": None} for t in (TAG, TAG_BRK, TAG_ROLL, TAG_EXP_L, TAG_EXP_S, TAG_MON_L, TAG_MON_S, TAG_WASH, TAG_THRUST, *SECTOR_RULES, TAG_SHOCK, TAG_SPIKE, TAG_TWOBAR, *SETUP_RULES, *BOOK_FUT)) + (
    {"view": 9, "tag": TAG_SHOCK_IDX, "hedge": 0.0},) + tuple(
    {"view": r["view"], "tag": t, "hedge": r["hedge"]} for t, r in fut_combos.RULES.items())  # B-2194: Views 8 and 9
BOOK_TAGS = (TAG_SPIKE, TAG_TWOBAR, *SETUP_RULES, *BOOK_FUT)   # B-2369, B-2375, B-2386: real through fo_bookfut_real.py
WINDOW, OI_DROP, PX_ATR = 5, 0.10, 0.5
BRK_DAYS, BRK_OI_DROP = 55, 0.05
ROLL_TOP, ROLL_MIN_LEFT, ROLL_MAX = 10, 3, 1.0  # stocks bought; days the near contract must have left (more than); yearly return seen as a bad print
ATR_K, BE_R, HOLD_DAYS = 4.0, 0.5, 10
WEAK_DAYS, WEAK_ATR, WEAK_TOP, PRE_EXPIRY = 20, 0.5, 20, 5  # B-2218
NIGHT_DAYS, NIGHT_TOP, NIGHT_MAX, NIGHT_MIN_STOCKS, MONTH_LEFT = 63, 20, 0.35, 60, 10  # B-2240
BREADTH_DOWN, BREADTH_UP, BREADTH_FRESH, BREADTH_TOP, HIGH_DAYS, HIGH_MIN = 0.70, 0.90, 5, 20, 250, 200  # B-2265
# tag -> key of its signals in the list, stop in ATR, trading days held, name of the source strategy, R at which the stop moves to entry
RULES = {TAG: {"key": "signals", "atr_k": ATR_K, "hold": HOLD_DAYS, "src": "oi_washout_w5_t10", "be": BE_R},
         TAG_BRK: {"key": "breakdowns", "atr_k": 1.5, "hold": 3, "src": "brk55_dn_oidn5", "be": BE_R},
         TAG_ROLL: {"key": "rolls", "atr_k": 4.0, "hold": 20, "src": "roll_return_top10", "be": None},
         TAG_EXP_L: {"key": "expiry_long", "atr_k": 4.0, "hold": 5, "src": "expiry_weak20_long", "be": BE_R},
         TAG_EXP_S: {"key": "expiry_short", "atr_k": 4.0, "hold": 5, "src": "expiry_weak20_short", "be": BE_R, "side": -1, "days_to_exp": PRE_EXPIRY},
         TAG_MON_L: {"key": "month_long", "atr_k": 4.0, "hold": 3, "src": "month_turn_night63_long", "be": None, "month_left": 0},
         TAG_MON_S: {"key": "month_short", "atr_k": 4.0, "hold": 5, "src": "month_mid_night63_short", "be": None, "side": -1, "month_left": MONTH_LEFT},
         TAG_WASH: {"key": "wash_long", "atr_k": 4.0, "hold": 3, "src": "breadth_down70x2_night63lo", "be": None},
         TAG_THRUST: {"key": "thrust_long", "atr_k": 4.0, "hold": 10, "src": "breadth_up90_hi250", "be": None},
         TAG_SHOCK: {"key": "shock_long", "atr_k": 4.0, "hold": 10, "src": "sector_shock", "be": None},
         TAG_SPIKE: {"key": "spike_short", "atr_k": 0.5, "hold": 10, "src": "book14_failed_spike", "be": None, "side": -1, "target_r": 3},
         TAG_TWOBAR: {"key": "twobar_long", "atr_k": 4.0, "hold": 20, "src": "book14_two_bar", "be": None},
         **{t: {"key": k, "atr_k": a, "hold": h, "src": "book24_" + k, "be": None, "side": sd, "target_r": tr} for t, (k, a, h, tr, sd) in SETUP_RULES.items()},
         **{t: {"key": k, "atr_k": a, "hold": h, "src": "book_" + k, "be": None, "side": sd, "target_r": tr, "week_end": k.startswith("w_")} for t, (k, a, h, tr, sd) in BOOK_FUT.items()},
         TAG_SHOCK_IDX: {"key": "shock_index", "atr_k": 4.0, "hold": 10, "src": "sector_shock_banknifty", "be": None, "view": 9, "hedge": 0.0},
         **{t: {"key": k, "atr_k": 4.0, "hold": h, "src": k, "be": None, "side": sd, "world": w.get("world")} for t, (k, _s, sd, h, w) in SECTOR_RULES.items()},
         **fut_combos.RULES}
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
    day, fired, brk, judged, judged_brk, missing, rows = pd.Timestamp(day), {}, {}, 0, 0, [], {}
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
        if len(x) > WEAK_DAYS:  # B-2218
            row["move20_atr"] = round(float((c.iloc[-1] / c.iloc[-1 - WEAK_DAYS] - 1) / (atr / c.iloc[-1] * math.sqrt(WEAK_DAYS))), 3)
        if len(x) > NIGHT_DAYS:  # B-2240: what the stock gained overnight less what it gained inside the day
            op = (x["o"] * r).iloc[-NIGHT_DAYS:]
            night, intra = op / c.shift().iloc[-NIGHT_DAYS:] - 1, c.iloc[-NIGHT_DAYS:] / op - 1
            if (night.abs() < NIGHT_MAX).all() and intra.notna().all():
                row["night63"] = round(float((night.sum() - intra.sum()) * 100), 4)
        rows[s] = row
        if abs(doi) < 1.5 and doi < -OI_DROP and move < -PX_ATR:
            fired[s] = row
        low = lo.rolling(BRK_DAYS).min().shift()  # B-2165: lowest low of the 55 days before each bar
        if len(x) > BRK_DAYS + 1 and low.iloc[-2:].notna().all():
            judged_brk += 1
            if abs(doi) < 1.5 and doi < -BRK_OI_DROP and c.iloc[-1] < low.iloc[-1] and c.iloc[-2] >= low.iloc[-2]:
                brk[s] = dict(row, low55=round(float(low.iloc[-1] * k), 4))
    return {"signals": fired, "breakdowns": brk, "judged": judged, "judged_brk": judged_brk, "missing": sorted(missing), "rows": rows}


def roll_returns(fut, day):
    """{sym: yearly roll return} on `day`, best first: ln(near / next settlement) x 365 / days between the two expiries. Empty unless
    `day` is the first session of its month in `fut` (sym, date, exp, settle of the stock futures)."""
    import pandas as pd
    day = pd.Timestamp(day)
    before = fut.loc[fut["date"] < day, "date"].max()
    if pd.isna(before) or (before.year, before.month) == (day.year, day.month):
        return {}
    x = fut[(fut["date"] == day) & ((fut["exp"] - day).dt.days > ROLL_MIN_LEFT) & (fut["settle"] > 0)].sort_values("exp")
    out = {}
    for s, g in x.groupby("sym"):
        if len(g) >= 2:
            v = math.log(g["settle"].iloc[0] / g["settle"].iloc[1]) * 365 / (g["exp"].iloc[1] - g["exp"].iloc[0]).days
            if abs(v) < ROLL_MAX:
                out[s] = v
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def expiry_lists(rows, day, front) -> dict:
    """B-2218: {"expiry_long": [...], "expiry_short": [...]} for `day`, weakest stock first. front = the nearest monthly expiry on `day`.
    The short list is made 5 to 7 weekdays before the expiry (a holiday may lie between); the live side, which knows the exchange
    calendar, trades it only when exactly 5 trading days are left."""
    import numpy as np
    day, front = f"{day:%Y-%m-%d}", f"{front:%Y-%m-%d}"
    key = ("expiry_long" if day == front else
           "expiry_short" if PRE_EXPIRY <= np.busday_count(day, front) <= PRE_EXPIRY + 2 else None)
    weak = sorted((r for r in rows.values() if r.get("move20_atr") is not None and r["move20_atr"] < -WEAK_ATR), key=lambda r: r["move20_atr"])
    out = {"expiry_long": [], "expiry_short": []}
    if key:
        out[key] = [dict(r, front_exp=front, why=f"{r['move20_atr']} ATR in 20 days, weak rank {i}, monthly expiry {front}")
                    for i, r in enumerate(weak[:WEAK_TOP], 1)]
    return out


def month_lists(rows, day) -> dict:
    """B-2240: {"month_long": [...], "month_short": [...]} for `day`, highest night63 first. Weekdays only are known here, so a list is made on
    each day that could be the right one; the live side, which knows the exchange calendar, trades it only when the month has exactly
    0 (long) or MONTH_LEFT (short) trading days after `day`."""
    import numpy as np
    first = np.datetime64(f"{day:%Y-%m-%d}") + 1
    left = np.busday_count(first, (np.datetime64(f"{day:%Y-%m}") + 1).astype("datetime64[D]"))
    key = "month_long" if left <= 3 else "month_short" if MONTH_LEFT <= left <= MONTH_LEFT + 4 else None
    out = {"month_long": [], "month_short": []}
    top = sorted((r for r in rows.values() if r.get("night63") is not None), key=lambda r: -r["night63"])
    if key and len(top) >= NIGHT_MIN_STOCKS:
        out[key] = [dict(r, why=f"63 days: overnight less daytime gain {r['night63']:.1f}%, rank {i}; {'last trading day of the month' if key == 'month_long' else f'{MONTH_LEFT} trading days left in the month'}")
                    for i, r in enumerate(top[:NIGHT_TOP], 1)]
    return out


# ---------------------------------------------------------------- live side
def breadth_lists(rows, cash, oi, day) -> dict:
    """B-2265: {"wash_long": [...], "thrust_long": [...], "breadth": {...}} for `day`. rows: compute()'s; cash: daily bars reaching back
    HIGH_DAYS sessions; oi: sym, date (the days a stock had futures). Shares are of the stocks with futures on each day, as in the research."""
    import pandas as pd
    day, names = pd.Timestamp(day), set(oi["sym"])
    days = pd.DatetimeIndex(sorted(oi.loc[oi["date"] <= day, "date"].unique()))
    x = cash[cash["sym"].isin(names) & (cash["ts"] <= day)].drop_duplicates(["sym", "ts"])
    f = (x["adj"] / x["c"]).where(x["adj"].notna().groupby(x["sym"]).transform("all"), 1.0)
    x = x.assign(ac=x["c"] * f, ah=x["h"] * f)
    c, h = (x.pivot(index="ts", columns="sym", values=k) for k in ("ac", "ah"))
    c = c.reindex(c.index.union(days))
    has = oi.assign(v=1).pivot_table(index="date", columns="sym", values="v").reindex(index=days, columns=c.columns).notna()
    move = c.pct_change(fill_method=None).reindex(days)
    move = move.where((move.abs() < NIGHT_MAX) & has)
    n = has.sum(axis=1)
    down, up = (move < 0).sum(axis=1) / n.clip(lower=1), (move > 0).sum(axis=1) / n.clip(lower=1)
    big = n >= NIGHT_MIN_STOCKS
    hit = {"wash_long": (down >= BREADTH_DOWN) & (down.shift() >= BREADTH_DOWN) & big, "thrust_long": (up >= BREADTH_UP) & big}
    out = {"wash_long": [], "thrust_long": [], "breadth": {"down_pct": round(100 * float(down.iloc[-1]), 1), "up_pct": round(100 * float(up.iloc[-1]), 1),
                                                          "stocks": int(n.iloc[-1])}}
    near = (c.iloc[-1] / h.tail(HIGH_DAYS).max()).where(h.tail(HIGH_DAYS).notna().sum() >= HIGH_MIN)
    for key, w in hit.items():
        if days[-1] != day or len(w) < BREADTH_FRESH + 2 or not w.iloc[-1] or w.iloc[-1 - BREADTH_FRESH:-1].any():
            continue
        score = {s: r.get("night63") for s, r in rows.items()} if key == "wash_long" else {s: -near.get(s, float("nan")) for s in rows}
        rank = sorted((s for s, v in score.items() if v is not None and v == v), key=lambda s: score[s])
        if len(rank) >= NIGHT_MIN_STOCKS:
            say = (lambda s: f"{100 * down.iloc[-2]:.0f}% and {100 * down.iloc[-1]:.0f}% of the F&O stocks fell on two days in a row; 63 days: "
                             f"overnight less daytime gain {score[s]:.1f}%") if key == "wash_long" else (
                lambda s: f"{100 * up.iloc[-1]:.0f}% of the F&O stocks rose; {100 * -score[s]:.1f}% of its 250-day high")
            out[key] = [dict(rows[s], why=f"{say(s)}, rank {i}") for i, s in enumerate(rank[:BREADTH_TOP], 1)]
    return out


def first_now(hit) -> bool:
    """True on the last session and on none of the EVENT_FRESH before it (needs that many)."""
    hit = [bool(x) for x in hit]
    return len(hit) > EVENT_FRESH and hit[-1] and not any(hit[-1 - EVENT_FRESH:-1])


def sector_lists(rows, nifty, vix, day) -> dict:
    """B-2314: {list key: [stock rows]} for `day`. nifty, vix: daily closes (index = date). The `world` rules are listed every day; the live side
    trades them only when world_move() says so."""
    import pandas as pd
    day, out = pd.Timestamp(day), {}
    n, v = nifty[nifty.index <= day].dropna(), vix[vix.index <= day].dropna()
    up, dv = n.diff() > 0, v.pct_change()
    for _t, (key, sector, _side, _h, w) in SECTOR_RULES.items():
        if "vix" in w:
            on = v.index[-1] == day and first_now(dv <= -w["vix"])
        elif "up" in w:
            on = n.index[-1] == day and first_now(up.astype(int).rolling(w["up"]).sum() == w["up"])
        else:
            on = True
        out[key] = [dict(rows[s], why=w["say"]) for s in SECTORS[sector].split() if s in rows] if on else []
    return out


def shock_lists(rows, cash, nifty, day, index_row=None) -> dict:
    """B-2343 / B-2344: {"shock_long": stocks of the sectors that fell, "shock_index": [BANKNIFTY]} for `day`. cash: daily bars (sym without .NS)
    and nifty: daily closes, both reaching back SHOCK_WINDOW + EVENT_FRESH sessions or more."""
    import pandas as pd
    day, out, n = pd.Timestamp(day), {"shock_long": [], "shock_index": []}, nifty[nifty.index <= day].dropna()
    names = {s for v in SHOCK_SECTORS.values() for s in v.split()}
    x = cash[cash["sym"].isin(names) & (cash["ts"] <= day)].drop_duplicates(["sym", "ts"])
    f = (x["adj"] / x["c"]).where(x["adj"].notna().groupby(x["sym"]).transform("all"), 1.0)
    c = x.assign(ac=x["c"] * f).pivot(index="ts", columns="sym", values="ac").reindex(n.index)
    if not len(n) or n.index[-1] != day:
        return out
    move = c.pct_change(fill_method=None)
    move = move.where(move.abs() < NIGHT_MAX)
    hit = []
    for name, syms in SHOCK_SECTORS.items():
        m = move[[s for s in syms.split() if s in move]]
        if m.shape[1] < 3 or m.iloc[-1].notna().sum() < 3:
            continue
        rel = m.mean(axis=1) - n.pct_change()
        z = rel / rel.shift().rolling(SHOCK_WINDOW, min_periods=SHOCK_MIN).std()
        if first_now(z <= -SHOCK_Z):
            hit.append(name)
            why = f"{name} fell {100 * -m.mean(axis=1).iloc[-1]:.1f}% in a day, {-z.iloc[-1]:.1f} standard deviations under NIFTY"
            out["shock_long"] += [dict(rows[s], why=why) for s in syms.split() if s in rows]
    if hit and index_row:
        out["shock_index"] = [dict(index_row, why=f"sector shock: {', '.join(hit)}")]
    return out


def bar_lists(rows, cash, day) -> dict:
    """B-2353 / B-2354, book 14's two patterns on daily candles. Failed spike: the upper wick is over 60% of a day wider than 1.1 x the 20-day mean
    range, short. Two-bar reversal: a strong fall on a wide day, then a strong rise that closes near the first day's open, long. Both only
    where the 3-day extreme reached the 5-day high (low) that ended 3 sessions ago and the day closed back inside it."""
    import pandas as pd
    day, out = pd.Timestamp(day), {"spike_short": [], "twobar_long": []}
    for s, x in cash[cash["sym"].isin(rows) & (cash["ts"] <= day)].groupby("sym"):
        x = x.sort_values("ts").drop_duplicates("ts").tail(20)
        if len(x) < 20 or x["ts"].iloc[-1] != day:
            continue
        r = x["adj"] / x["c"] if x["adj"].notna().all() else 1.0
        o, h, lo, c = (list(x[k] * r) for k in "ohlc")
        rng = [a - b for a, b in zip(h, lo)]
        mean = sum(rng[-20:]) / 20
        if not (mean > 0 and rng[-1] > 0 and rng[-2] > 0):
            continue
        top, low = max(h[-8:-3]), min(lo[-8:-3])
        if h[-1] - max(o[-1], c[-1]) > .6 * rng[-1] and rng[-1] > 1.1 * mean and max(h[-3:]) >= .997 * top and c[-1] < top:
            out["spike_short"].append(dict(rows[s], why=f"failed spike at the 5-day high {top * x['c'].iloc[-1] / c[-1]:.2f}"))
        if (o[-2] - c[-2] > .55 * rng[-2] and rng[-2] > 1.1 * mean and c[-1] - o[-1] > .55 * rng[-1]
                and c[-1] > o[-2] - .25 * rng[-2] and min(lo[-3:]) <= 1.003 * low and c[-1] > low):
            out["twobar_long"].append(dict(rows[s], why=f"two-bar reversal at the 5-day low {low * x['c'].iloc[-1] / c[-1]:.2f}"))
    return out


def setup_lists(rows, cash, day) -> dict:
    """B-2361 to B-2364, book 24's setups on daily candles. Falling share: close below its 50-day mean, which is lower than 10 days ago."""
    import pandas as pd
    day, out = pd.Timestamp(day), {v[0]: [] for v in SETUP_RULES.values()}
    for s, x in cash[cash["sym"].isin(rows) & (cash["ts"] <= day)].groupby("sym"):
        x = x.sort_values("ts").drop_duplicates("ts").tail(60)
        if len(x) < 60 or x["ts"].iloc[-1] != day:
            continue
        r = x["adj"] / x["c"] if x["adj"].notna().all() else 1.0
        o, h, lo, c = (list(x[k] * r) for k in "ohlc")
        raw = x["c"].iloc[-1] / c[-1]                                    # prices in the text as they traded that day
        rng, m50 = h[-1] - lo[-1], sum(c[-50:]) / 50
        wide, down = rng > sum(a - b for a, b in zip(h[-20:], lo[-20:])) / 20, c[-1] < m50 < sum(c[-60:-10]) / 50
        if wide and min(o[-1], c[-1]) - lo[-1] > .8 * rng:
            out["rejection_long"].append(dict(rows[s], why=f"wide day, opened and closed in its top fifth, low {lo[-1] * raw:.2f}"))
        if not down:
            continue
        if wide and h[-1] - max(o[-1], c[-1]) > .8 * rng:
            out["rejection_short"].append(dict(rows[s], why=f"wide day, opened and closed in its bottom fifth, high {h[-1] * raw:.2f}"))
        old, new = min(lo[-25:-5]), min(lo[-6:])                         # the 20 days that ended 5 days ago, and since
        band = next(h[i] - lo[i] for i in range(-25, -5) if lo[i] == old)
        top = next(h[i] for i in range(-1, -7, -1) if lo[i] == new)      # the high of the new low's day
        if old - band <= new < old and c[-2] <= top < c[-1]:
            out["newlow_long"].append(dict(rows[s], why=f"new low {new * raw:.2f} under {old * raw:.2f} failed"))
        for j in range(1, 6):                                            # bar b: outside day after an inside day, j days ago
            b = -1 - j
            inside, outside = h[b - 1] <= h[b - 2] and lo[b - 1] >= lo[b - 2], h[b] > h[b - 1] and lo[b] < lo[b - 1]
            if inside and outside and c[-1] < lo[b] and h[b] > max(h[b + 1:]) - 1e-9 and all(v >= lo[b] for v in c[b + 1:-1]):
                out["popgun_short"].append(dict(rows[s], why=f"popgun: closed below the outside day's low {lo[b] * raw:.2f}"))
                break
    return out


def shock_today(m, now, now_ts):
    """B-2345 / B-2346: did a sector shock come out of the last session? None = list not here yet."""
    p = payload(m, now, now_ts)
    return None if p is None else bool(p.get("shock_long"))


def world_move(m, rule, signal_date: str) -> bool:
    """Did the world price fall enough by the last session dated on or before `signal_date` (its close comes before NSE's next open), for the
    first time in 5 sessions? Raises when that session's candle is missing."""
    sym, n, fall = rule["world"]
    d = m.fetch_ohlc(sym, "3mo", "1d")
    c = d.assign(day=d["Date"].astype(str).str[:10]).dropna(subset=["Close"]).drop_duplicates("day", keep="last").set_index("day")["Close"]
    c = c[c.index <= signal_date]
    if len(c) < n + EVENT_FRESH + 2 or (dt.date.fromisoformat(signal_date) - dt.date.fromisoformat(c.index[-1])).days > 3:
        raise ValueError(f"{sym}: last daily candle {c.index[-1] if len(c) else 'none'}, wanted {signal_date}")
    return first_now(c.pct_change(n) <= -fall)


def world_ok(m, rule, signal_date, now_ts, mins):
    """None = not known yet (asked again after 5 minutes), else whether the rule may trade today."""
    w = _ST.setdefault("world", {}).setdefault(rule["world"], {"ok": None, "at": 0.0})
    if w["ok"] is None and now_ts >= w["at"]:
        w["at"] = now_ts + RETRY_S
        try:
            w["ok"] = world_move(m, rule, signal_date)
        except Exception as e:  # noqa: BLE001
            w["why"] = f"{type(e).__name__}: {str(e)[:120]}"
    if w["ok"] is None and mins > OPEN_TO_MIN and not w.get("noted"):
        w["noted"] = True
        _note(m, now_ts, rule["world"][0], "skipped_world_price_missing", w.get("why", ""))
    return w["ok"]


def month_days_left(m, day: str) -> int:
    """Trading days of the month after `day`."""
    d, n = dt.date.fromisoformat(day), 0
    mon = d.month
    while True:
        d += dt.timedelta(days=1)
        if d.month != mon:
            return n
        n += bool(m._nse_regular_trading_day(d))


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
        _ST.update(day=today, payload=None, retry_at=0.0, error=None, done=set(), noted=False, world={})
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
            "breakdowns": len(p.get("breakdowns") or []), "rolls": len(p.get("rolls") or []),
            "expiry_long": len(p.get("expiry_long") or []), "expiry_short": len(p.get("expiry_short") or []),
            "month_long": len(p.get("month_long") or []), "month_short": len(p.get("month_short") or []),
            "wash_long": len(p.get("wash_long") or []), "thrust_long": len(p.get("thrust_long") or []), "breadth": p.get("breadth"), "judged": p.get("judged"), "judged_brk": p.get("judged_brk"), "last_error": None if p else _ST["error"]}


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
    lists = {**p, **(p.get("combos") or {})}
    for tag, rule, s in [(t, r, s) for t, r in RULES.items() for s in lists.get(r["key"]) or []]:
        u, done = s["sym"], (tag, s["sym"])  # each variant decides for itself, so both can hold the same stock
        if done in _ST["done"]:
            continue
        if rule.get("week_end") and not book_rules2.week_end(p["signal_date"], f"{now:%Y-%m-%d}"):  # B-2386: listed every evening, a weekly candle ends once
            continue
        if rule.get("world") and not world_ok(m, rule, p["signal_date"], now_ts, mins):  # B-2314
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
        if rule.get("days_to_exp") and held_days(m, p["signal_date"], dt.date.fromisoformat(s["front_exp"])) - 1 != rule["days_to_exp"]:
            _note(m, now_ts, u, "skipped_not_the_entry_day", f"{tag}: expiry {s['front_exp']}")  # B-2218: a holiday week, listed on more than one day
            continue
        if "month_left" in rule and month_days_left(m, p["signal_date"]) != rule["month_left"]:
            _note(m, now_ts, u, "skipped_not_the_entry_day", f"{tag}: listed on {p['signal_date']}")  # B-2240: listed on more than one day
            continue
        exp = str(fut.get("expiry"))[:10]
        if mins > OPEN_TO_MIN:
            _note(m, now_ts, u, "skipped_too_late_for_open_entry")
        elif (dt.date.fromisoformat(exp) - now.date()).days < m._ffh.MIN_DTE_TO_OPEN:
            _note(m, now_ts, u, "skipped_near_expiry", f"{fut.get('kotak_trading_symbol')} {exp}")
        elif abs(px / float(s["close"]) - 1) > MAX_JUMP:
            _note(m, now_ts, u, "skipped_price_jump", f"future {px}, signal close {s['close']}: bonus / split?")
        else:
            side, opt, opx = rule.get("side", 1), None, None
            if rule.get("hedge") is not None:
                opt, opx = _hedge_leg(m, u, side, rule, px, now, now_ts)
                if not opt:
                    _note(m, now_ts, u, "skipped_no_hedge_leg", f"{tag}: no bought option near {rule['hedge']:.0%} out of the money with a price and {rule['hold']} days left")
                    continue
            st = {"risk": round(rule["atr_k"] * float(s["atr"]), 4), "since_expiry": s.get("since_expiry"), "roll_cost": 0.0}
            row = {"view": rule.get("view", 8), "tag": tag, "day": f"{now:%Y-%m-%d}", "status": "open", "src_engine": ENGINE,
                   "src_strategy": rule["src"], "symbol": u, "direction": "long" if side == 1 else "short", "src_entry_ts": src,
                   "src_entry_price": s["close"], "opened_ts": now_ts, "lot_size": lot,
                   "fut_symbol": fut.get("kotak_trading_symbol"), "fut_token": str(fut["token"]), "fut_expiry": exp,
                   "fut_entry": px, "fut_last": px, "last_ts": now_ts, "state": json.dumps(st),
                   **({"opt_symbol": opt.get("kotak_trading_symbol"), "opt_token": opt["token"], "opt_right": opt["right"], "opt_strike": opt["strike"],
                       "opt_entry": opx, "opt_last": opx} if opt else {}),
                   "open_reason": f"{s['why']} on {p['signal_date']}; stop {px - side * st['risk']:.2f}" if "why" in s else
                                  (f"roll return {s['roll_pct']}% a year, rank {s['rank']} on {p['signal_date']}; " if "roll_pct" in s else
                                   f"futures OI {s['oi_chg_pct']}% and price {s['move_atr']} ATR in 5 days to {p['signal_date']}; ")
                                  + (f"first close under the 55-day low {s['low55']}; " if "low55" in s else "") +
                                  f"stop {px - st['risk']:.2f}, {s.get('since_expiry')} trading days after expiry"}
            if opt:
                st["opt_exp"] = str(opt["expiry"])[:10]
                row["state"] = json.dumps(st)
            cur = conn.execute(f"INSERT OR IGNORE INTO {m._FNO_FUT_TABLE} ({','.join(row)}) VALUES "
                               f"({','.join('?' * len(row))})", tuple(row.values()))
            n += cur.rowcount or 0
    return n


def _hedge_leg(m, u, side, rule, px, now, now_ts):
    """(bought option, its price) for a View 9 combination: a put for a long, a call for a short, the feed strike nearest to the wanted
    distance (at most 1% off it), nearest expiry that outlives the hold by half. (None, None) = no trade without its hedge."""
    import kotak_fo_candle_feed as kfc
    right, want = ("put" if side == 1 else "call"), px * (1 - side * rule["hedge"])
    legs = [dict(d, token=str(tok)) for (_s, tok), d in kfc.get_cached_fo_universe().items()
            if d.get("underlying") == u and d.get("kind") == "option" and d.get("right") == right and d.get("strike") and d.get("expiry")
            and (dt.date.fromisoformat(str(d["expiry"])[:10]) - now.date()).days >= 1.5 * rule["hold"] and abs(float(d["strike"]) / want - 1) <= 0.01]
    for d in sorted(legs, key=lambda d: (str(d["expiry"])[:10], abs(float(d["strike"]) - want))):
        p = m._fno_fut_price(d["token"], now_ts)
        if p:
            return d, p
    return None, None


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
    side = -1 if row["direction"] == "short" else 1
    stop = entry if st.get("be_day") and st["be_day"] < today else entry - side * risk
    if (fpx - stop) * side <= 0:
        return "breakeven_stop" if stop == entry else f"stop_{rule['atr_k']:g}atr"
    if rule.get("target_r") and (fpx - entry) * side >= rule["target_r"] * risk:  # B-2353
        return f"target_{rule['target_r']:g}r"
    if held > hold:
        return f"time_{hold}d_late"
    if st.get("opt_exp") and (st["opt_exp"] < today or (st["opt_exp"] == today and mins >= EXPIRY_MIN)):
        return "hedge_expiry"
    if mins >= DAY_END_MIN:
        if held >= hold:
            return f"time_{hold}d"
        if rule["be"] and not st.get("be_day") and (fpx - entry) * side >= rule["be"] * risk:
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
