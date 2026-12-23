"""B-1930 (user 2026-12-08): Views 8 and 9, PAPER ONLY. Stock futures that follow the bot's own equity paper trades.

Trigger (both views): a NEW paper entry in the buy, short, swing or swing-short engine whose strategy passes the View 1
viability rule (_is_strategy_viable_for_real_money), on a symbol that has BOTH stock futures and stock options
(nse_fo_chain.STOCK_FO_UNDERLYINGS, with the future and option legs live in the F&O feed). Exit: the moment that paper
trade closes (its row leaves the engine's state table), every leg is closed at the live price.

View 8: 1 lot of the near-month future, same direction as the paper trade.
View 9: the same future plus 1 lot of a protective option: a long future buys a PUT, a short future buys a CALL
(ATM, or 2 strikes out of the money).

Pure logic here (variants, strike choice, P&L, the F&O cost model); main.py `_fno_fut_*` holds the glue. No Kotak
order call anywhere: Kotak/feed prices are read only.
"""
from __future__ import annotations

# Source engines: (engine, state table, direction, extra WHERE).
SOURCES = (
    ("buy", "signal_state", "long", "status = 'long'"),
    ("short", "signal_state_short", "short", "1=1"),
    ("swing", "signal_state_swing", "long", "1=1"),
    ("swing_short", "signal_state_swing_short", "short", "1=1"),
)
INTRADAY_ENGINES = ("buy", "short")

VARIANTS = (
    {"view": 8, "tag": "eqtrig_fut__mirror__both__src__fut1lot__v1", "hedge": None},
    {"view": 9, "tag": "eqtrig_futhedge__atm__both__src__fut1lot_opt1lot__v1", "hedge": 0},
    {"view": 9, "tag": "eqtrig_futhedge__otm2__both__src__fut1lot_opt1lot__v1", "hedge": 2},
)

# F&O cost model (Kotak Neo, per side unless noted). Futures: brokerage Rs20/order, STT 0.05% sell, exchange 0.00173%,
# stamp 0.002% buy, SEBI 0.0001%, GST 18% on brokerage + exchange + SEBI. Options (premium turnover): brokerage
# Rs20/order, STT 0.15% sell, exchange 0.03503%, stamp 0.003% buy, SEBI 0.0001%, GST 18%.
_COST = {
    "fut": {"stt_sell": 0.0005, "exch": 0.0000173, "stamp_buy": 0.00002},
    "opt": {"stt_sell": 0.0015, "exch": 0.0003503, "stamp_buy": 0.00003},
}
BROKERAGE_PER_ORDER = 20.0
SEBI = 0.000001
GST = 0.18
FUT_MARGIN_PCT = 0.20  # SPAN + exposure on a stock future, approx; the return is shown on this capital
MIN_DTE_TO_OPEN = 2    # no new leg on a contract this close to expiry
PRICE_FRESH_S = 600    # a feed price older than this is not used to open
CLOSE_PRICE_GRACE_S = 3600  # a closed source with no fresh price closes at the last known mark after this


def round_trip_cost(kind: str, buy_value: float, sell_value: float) -> float:
    c = _COST[kind]
    turnover = buy_value + sell_value
    brok = 2 * BROKERAGE_PER_ORDER
    exch = c["exch"] * turnover
    sebi = SEBI * turnover
    return round(brok + c["stt_sell"] * sell_value + c["stamp_buy"] * buy_value + exch + sebi
                 + GST * (brok + exch + sebi), 2)


def hedge_right(direction: str) -> str:
    return "put" if direction == "long" else "call"


def pick_hedge_strike(strikes, price: float, direction: str, steps: int):
    """Protective strike: for a long future the highest put strike <= price (ATM), then `steps` strikes lower; for a
    short future the lowest call strike >= price, then `steps` strikes higher. None when the chain has no such strike."""
    s = sorted({float(x) for x in strikes if x})
    if not s or not price:
        return None
    if direction == "long":
        below = [x for x in s if x <= price]
        if len(below) < steps + 1:
            return None
        return below[-(steps + 1)]
    above = [x for x in s if x >= price]
    if len(above) < steps + 1:
        return None
    return above[steps]


def leg_pnl(direction: str, entry: float, exit_: float, qty: float) -> float:
    sign = 1.0 if direction == "long" else -1.0
    return round(sign * (exit_ - entry) * qty, 2)


def trade_result(direction: str, lot: float, fut_entry: float, fut_exit: float,
                 opt_entry: float | None = None, opt_exit: float | None = None, extra_cost: float = 0.0) -> dict:
    """Gross / cost / net INR and the return on capital (future margin + option premium paid)."""
    gross = leg_pnl(direction, fut_entry, fut_exit, lot)
    buy_v, sell_v = (fut_entry * lot, fut_exit * lot) if direction == "long" else (fut_exit * lot, fut_entry * lot)
    cost = round_trip_cost("fut", buy_v, sell_v) + extra_cost  # extra: contract rolls (B-2123)
    capital = FUT_MARGIN_PCT * fut_entry * lot
    if opt_entry is not None and opt_exit is not None:
        gross += leg_pnl("long", opt_entry, opt_exit, lot)  # the hedge is always a bought option
        cost += round_trip_cost("opt", opt_entry * lot, opt_exit * lot)
        capital += opt_entry * lot
    gross = round(gross, 2)
    cost = round(cost, 2)
    net = round(gross - cost, 2)
    return {"gross_inr": gross, "cost_inr": cost, "net_inr": net, "capital_inr": round(capital, 2),
            "net_pct": round(100.0 * net / capital, 3) if capital > 0 else None}


def summarize(rows) -> dict:
    """Per-tag totals from closed rows (dicts with tag, status, net_inr, net_pct)."""
    out: dict = {}
    for r in rows:
        if r.get("status") != "closed":
            continue
        t = out.setdefault(r["tag"], {"trades": 0, "wins": 0, "net_inr": 0.0, "gross_win": 0.0, "gross_loss": 0.0,
                                      "sum_pct": 0.0})
        n = float(r.get("net_inr") or 0.0)
        t["trades"] += 1
        t["wins"] += n > 0
        t["net_inr"] += n
        t["sum_pct"] += float(r.get("net_pct") or 0.0)
        if n > 0:
            t["gross_win"] += n
        else:
            t["gross_loss"] -= n
    for t in out.values():
        t["net_inr"] = round(t["net_inr"], 2)
        t["win_pct"] = round(100.0 * t["wins"] / t["trades"], 1) if t["trades"] else None
        t["pf_net"] = round(t["gross_win"] / t["gross_loss"], 2) if t["gross_loss"] > 0 else None
        t["avg_pct"] = round(t.pop("sum_pct") / t["trades"], 3) if t["trades"] else None
    return out


def daily_by_tag(closed, day_of) -> dict:
    """B-2092: tag -> {IST close day: {n, wins, net_inr, net_pct}} from closed rows; net_pct = average return per trade
    on capital. `day_of(close_ts)` gives the IST day, so a trade is stamped on its exit date only (as View 7, B-1922)."""
    out: dict = {}
    for r in closed:
        if r.get("status") != "closed" or not r.get("close_ts"):
            continue
        d = out.setdefault(r["tag"], {}).setdefault(day_of(float(r["close_ts"])),
                                                    {"n": 0, "wins": 0, "net_inr": 0.0, "net_pct": 0.0})
        net = float(r.get("net_inr") or 0.0)
        d["n"] += 1
        d["wins"] += int(net > 0)
        d["net_inr"] += net
        d["net_pct"] += float(r.get("net_pct") or 0.0)
    for days in out.values():
        for d in days.values():
            d["net_inr"], d["net_pct"] = round(d["net_inr"], 2), round(d["net_pct"] / d["n"], 3)
    return out


def open_by_tag(rows) -> dict:
    """B-2092: tag -> {open_n, open_inr}: net mark-to-market of the open trades. A trade whose legs have no mark yet
    counts in open_n only."""
    out: dict = {}
    for r in rows:
        o = out.setdefault(r["tag"], {"open_n": 0, "open_inr": 0.0})
        o["open_n"] += 1
        if r.get("fut_last") and (r.get("opt_entry") is None or r.get("opt_last") is not None):
            o["open_inr"] += trade_result(r["direction"], float(r["lot_size"]), float(r["fut_entry"]),
                                          float(r["fut_last"]), r.get("opt_entry"), r.get("opt_last"))["net_inr"]
    for o in out.values():
        o["open_inr"] = round(o["open_inr"], 2)
    return out
