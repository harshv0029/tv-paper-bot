"""B-2160 (Lowenstein), REPORT ONLY for the 16:00 IST review: what a bad day would cost on the real positions held now, and how many
separate bets they are. No cap, no block, nothing here is read by the bot.
 1 every stop is hit on the same day   2 the same, and every price opens 5% / 10% past its stop
 3 positions whose daily returns moved together over the last 60 days (correlation above 0.6, in the direction held) count as one bet
Prices: /real-positions-sl-today (a saved answer or a scripts/diag.sh log). Candles: the shared store.
Usage: scripts/diag.sh /real-positions-sl-today pos.log && python3 scripts/shock_report.py pos.log [--net RUPEES]"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
GAPS, SAME_BET, DAYS = (0.05, 0.10), 0.6, 60


def read(path):
    text = open(path).read()
    i = text.find('{"positions"')
    if i < 0:
        raise SystemExit("no positions in this file")
    return json.JSONDecoder().raw_decode(text[i:])[0]["positions"]


def loss(p, gap=0.0):
    """Rupees gained (+) or lost (-) from the last price if the stop fills `gap` past its level. No stop: the gap from the last price."""
    side = -1 if p["side"] == "short" else 1
    now = float(p.get("current_price") or p["entry_price"])
    stop = p.get("kotak_sl_trigger") or p.get("strategy_stop")
    fill = float(stop or now) * (1 - side * gap)
    return side * (fill - now) * int(p["qty"])


def bets(positions, returns):
    """Groups of positions that move together. returns: {symbol: list of daily returns, same days}."""
    import numpy as np
    left, out = list(range(len(positions))), []
    x = [None if returns.get(p["symbol"]) is None else np.asarray(returns[p["symbol"]], float) * (-1 if p["side"] == "short" else 1) for p in positions]

    def close(i, j):
        if positions[i]["symbol"] == positions[j]["symbol"]:
            return positions[i]["side"] == positions[j]["side"]
        if x[i] is None or x[j] is None:
            return False
        ok = np.isfinite(x[i]) & np.isfinite(x[j])
        return ok.sum() >= 30 and np.corrcoef(x[i][ok], x[j][ok])[0, 1] > SAME_BET
    while left:
        grp, todo = [], [left.pop(0)]
        while todo:
            i = todo.pop()
            grp.append(i)
            near = [j for j in left if close(i, j)]
            left = [j for j in left if j not in near]
            todo += near
        out.append([positions[i]["symbol"] for i in sorted(grp)])
    return sorted(out, key=len, reverse=True)


def daily_returns(symbols):
    import market_history as mh
    d = mh.load("1d", sorted(set(symbols)))
    c = d.pivot(index="ts", columns="sym", values="c").sort_index().tail(DAYS + 1)
    return {s: c[s].pct_change(fill_method=None).to_numpy()[1:] for s in c}


def report(positions, returns, net=None):
    if not positions:
        return "No real position is open."
    held = sum(abs(float(p.get("current_price") or p["entry_price"]) * int(p["qty"])) for p in positions)
    pct = lambda v: f" ({100 * v / net:.1f}% of Rs {net:,.0f})" if net else ""  # noqa: E731
    out = [f"{len(positions)} real positions, Rs {held:,.0f} held."]
    for g in (0.0, *GAPS):
        v = sum(loss(p, g) for p in positions)
        out.append(f"Every stop hit on one day{f', prices open {g:.0%} past it' if g else ''}: Rs {v:,.0f}{pct(v)}")
    bare = [p["symbol"] for p in positions if not (p.get("kotak_sl_trigger") or p.get("strategy_stop"))]
    if bare:
        out.append("NO STOP, counted from the last price: " + ", ".join(bare))
    grp = bets(positions, returns)
    out.append(f"Separate bets: {len(grp)} (60-day correlation above {SAME_BET})")
    out += ["  together: " + ", ".join(g) for g in grp if len(g) > 1]
    miss = sorted({p["symbol"] for p in positions if returns.get(p["symbol"]) is None})
    if miss:
        out.append("no daily candles, counted alone: " + ", ".join(miss))
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--net", type=float, help="account value, to show the losses in percent")
    a = ap.parse_args()
    pos = read(a.file)
    print(report(pos, daily_returns([p["symbol"] for p in pos]) if pos else {}, a.net))
