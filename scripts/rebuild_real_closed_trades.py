"""B-2105 DRY RUN ONLY: which closed real trades are missing from real_closed_trades (it lost its rows at every restart since
17-Dec-2026), and what putting them back would do to each strategy's updated PFnet. This script has no write path: it reads
files, works in a private in-memory database and prints. Loading the rows changes which strategies may trade real money, so
that is a separate step the user approves.
Sources, best first:
  page    docs/real_closed_trades_page_20261222.json - rows the server itself had resolved
  log     docs/tables/real_order_events.json         - confirmed entries paired with their exits (exit fill or stop fill price)
  ledger  --ledger FILE (rows of kotak_fill_ledger: day, trdsym, source, buy_qty, buy_amt, sell_qty, sell_amt) - prices the
          exits the log does not, exactly as main._resolve_real_closed_trades does
An exit with no price stays `unpriced` and never counts. Single-leg options carry no price in the log, so they need the ledger.
Usage: python3 scripts/rebuild_real_closed_trades.py [--since 2026-12-17] [--log F] [--ledger F] [--json OUT]"""
import argparse
import contextlib
import datetime as dt
import io
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
PAGE = os.path.join(ROOT, "docs", "real_closed_trades_page_20261222.json")
LOG = os.path.join(ROOT, "docs", "tables", "real_order_events.json")
OPEN = {("entry", "confirmed"): "long", ("short_entry", "confirmed"): "short", ("fo_entry", "confirmed"): "option"}
CLOSE = {("exit", "confirmed"): "long", ("short_cover", "confirmed"): "short", ("sl", "filled"): None,
         ("fo_exit", "confirmed"): "option", ("fo_exit", "closed_per_kotak"): "option"}
MAX_STEP = 0.40  # a share cannot fall or rise this far against a resting stop: the price basis changed (TECHM, Dec-2026)
TAG = re.compile(r"(?:strategy[_ ](?:tag=)?|View 6 )([A-Za-z0-9_|]+__[A-Za-z0-9_|]+)")


def ist_day(ts):
    return (dt.datetime.fromtimestamp(float(ts), dt.timezone.utc) + dt.timedelta(minutes=330)).strftime("%Y-%m-%d")


def _fill(text):
    m = re.search(r"(\d+)\s*@\s*Rs([\d.]+)", text or "")
    return (int(m.group(1)), float(m.group(2))) if m else (None, None)


def _unique(events):
    seen = {}
    for e in events:  # the git log holds the same event under more than one id
        seen.setdefault((round(float(e["ts"]), 2), e.get("symbol"), e.get("leg"), e.get("event"), e.get("new_state")), e)
    return sorted(seen.values(), key=lambda e: float(e["ts"]))


def pair(events, since):
    """(closed trades whose exit day is `since` or later, exits with no known entry, positions opened since then with no
    exit in the log: still open, or closed by an order the log only shows as a bare Kotak order)."""
    book, closed, orphans = {}, [], []
    for e in _unique(events):
        k, sym, ts, detail = (e.get("leg"), e.get("event")), e.get("symbol"), float(e["ts"]), e.get("detail") or ""
        if k in OPEN:
            qty, px = _fill(e.get("new_state"))
            tag = TAG.search(detail)
            side = OPEN[k]
            src = "real_fo_positions" if side == "option" else ("real_positions" if side == "long" else "real_positions_short")
            if "swing entry signal" in detail:
                src = "real_positions_swing"
            elif "swing short" in detail:
                src = "real_positions_swing_short"
            book[(sym, side)] = {"src_table": src, "direction": "short" if side == "short" else "long", "symbol": sym,
                                 "strategy_tag": tag.group(1) if tag else None, "kotak_trading_symbol": e.get("kotak_trading_symbol"),
                                 "qty": qty, "entry_price": px, "opened_ts": ts, "left": qty, "parts": [], "stop_fill": False}
        elif k in CLOSE:
            side = CLOSE[k]
            if side is None:  # a stop fill: the side Kotak traded says which position it closed
                m = re.search(r"trnsTp=([BS]) qty=(\d+)", detail)
                side = "short" if m and m.group(1) == "B" else "long"
                qty, (_, px) = int(m.group(2)) if m else None, _fill("1 @ " + (e.get("new_state") or "").rpartition("@ ")[2])
            else:
                qty, px = _fill(e.get("new_state"))
                if qty is None:
                    m = re.match(r"(?:short|long) (\d+)", e.get("prev_state") or "")
                    qty = int(m.group(1)) if m else None
            pos = book.get((sym, side))
            if pos is None:
                if ist_day(ts) >= since:
                    orphans.append({"symbol": sym, "side": side, "exit_day": ist_day(ts), "qty": qty, "exit_price": px})
                continue
            take = pos["left"] if qty is None or pos["left"] is None else min(qty, pos["left"])
            pos["parts"].append((take, px))
            pos["left"] = None if pos["left"] is None else pos["left"] - take
            if pos["left"]:
                continue
            del book[(sym, side)]
            if ist_day(ts) < since:
                continue
            known = all(p is not None for _, p in pos["parts"]) and pos["entry_price"]
            n = sum(q or 0 for q, _ in pos["parts"])
            closed.append({**{x: pos[x] for x in ("src_table", "direction", "strategy_tag", "symbol", "kotak_trading_symbol", "qty",
                                                  "entry_price", "opened_ts")},
                           "exit_day": ist_day(ts), "exit_ts": ts, "source": "log",
                           "exit_price": round(sum(q * p for q, p in pos["parts"]) / n, 4) if known and n else None})
    still = [{x: p[x] for x in ("symbol", "direction", "qty", "entry_price", "strategy_tag")} | {"entry_day": ist_day(p["opened_ts"])}
             for p in book.values() if ist_day(p["opened_ts"]) >= since]
    return closed, orphans, still


def combine(page, log_rows):
    """Page rows win; a log row is the same trade when stock, side, quantity, day and entry price agree."""
    key = lambda r: (r["kotak_trading_symbol"], r["direction"], float(r["qty"] or 0), r["exit_day"], round(float(r["entry_price"] or 0), 2))  # noqa: E731
    have = {key(r) for r in page}
    return [dict(r, source="page") for r in page] + [r for r in log_rows if key(r) not in have]


def add_ledger(rows, ledger):
    """Same rule as main._resolve_real_closed_trades: the day's average fill on the closing side."""
    for r in rows:
        if r.get("exit_price") is not None or not r.get("entry_price"):
            continue
        side = "sell" if r["direction"] == "long" else "buy"
        f = [x for x in ledger if x.get("day") == r["exit_day"] and x.get("trdsym") == r["kotak_trading_symbol"]
             and x.get("source") == "kotak_positions"]
        q, a = (sum(float(x.get(f"{side}_{p}") or 0) for x in f) for p in ("qty", "amt"))
        for k in rows:  # what is left of the day's fills after the exits whose own price is known (SIEMENS 17-Dec: two in a day)
            if (k is not r and k.get("exit_price") and k.get("source") != "log + ledger"
                    and (k["exit_day"], k["kotak_trading_symbol"], k["direction"]) == (r["exit_day"], r["kotak_trading_symbol"], r["direction"])):
                q, a = q - float(k["qty"]), a - float(k["qty"]) * float(k["exit_price"])
        if q > 0 and a > 0:
            r.update(exit_price=round(a / q, 4), source="log + ledger")


def effect(bot, rows):
    """Names, net returns and updated PFnet, computed by the bot's own functions in an in-memory database."""
    import strategy_registry as sr
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    with contextlib.redirect_stdout(io.StringIO()):  # "trigger not created": there are no position tables here, as intended
        bot._init_real_closed_trades(conn)
    for i, r in enumerate(rows):
        name = r.get("registry_name") or bot._registry_name_for_real_tag(r["strategy_tag"])
        strat = bot._registry_entry(name) if name else None
        cost = sr.product_cost_pct(getattr(strat, "asset_class", None)) if strat is not None else sr.BASE_COST_PCT
        step = r["exit_price"] / r["entry_price"] - 1.0 if r.get("exit_price") and r.get("entry_price") else 0.0
        if abs(step) > MAX_STEP and r["src_table"] != "real_fo_positions":
            r.update(net_ret_pct=None, exit_price=None, note=f"{step:+.0%} from the entry: a bonus or split, not a result")
        if r.get("net_ret_pct") is None and r.get("exit_price") and r.get("entry_price"):
            sign = 1.0 if r["direction"] == "long" else -1.0
            r["net_ret_pct"] = round(sign * (r["exit_price"] / r["entry_price"] - 1.0) * 100.0 - cost, 4)
        r.update(registry_name=name, status="unpriced" if r.get("net_ret_pct") is None else "resolved")
        conn.execute("INSERT INTO real_closed_trades (src_table, direction, strategy_tag, registry_name, kotak_trading_symbol, opened_at, "
                     "deleted_ts, status, net_ret_pct) VALUES (?,?,?,?,?,?,?,?,?)",
                     (r["src_table"], r["direction"], r["strategy_tag"], name, r["kotak_trading_symbol"], i, 0, r["status"], r.get("net_ret_pct")))
    out = {}
    for label, where in (("before", "WHERE rowid <= %d" % sum(r["source"] == "page" for r in rows)), ("after", "")):
        c2 = sqlite3.connect(":memory:")
        c2.execute("CREATE TABLE real_closed_trades (registry_name, net_ret_pct, status)")
        c2.executemany("INSERT INTO real_closed_trades VALUES (?,?,?)",
                       [tuple(x) for x in conn.execute(f"SELECT registry_name, net_ret_pct, status FROM real_closed_trades {where}")])
        out[label] = {k: dict(v) for k, v in bot._refresh_updated_pfnet(c2).items()}
    sr.UPDATED_PFNET.clear()
    return out


def slot_names(bot, value_of, name):
    """Enabled View 1 slots of the saved definition that a PFnet value passes for this strategy."""
    try:
        st = max(json.load(open(os.path.join(ROOT, "docs", "viable_stack.json")))["stack"], key=lambda r: r["created_at"])
        m = bot._registry_entry(name).metrics
        return [s["name"] for s in bot._stack_slots(st["label"], json.dumps(st.get("names") or []))
                if s.get("enabled") and not bot._slot_fail_factors(s["criteria"], m, value_of)]
    except Exception as e:  # noqa: BLE001
        return [f"not checked ({type(e).__name__})"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="dry run: prints, never writes to the bot")
    ap.add_argument("--since", default="2026-12-17")
    ap.add_argument("--page", default=PAGE)
    ap.add_argument("--log", default=LOG)
    ap.add_argument("--ledger")
    ap.add_argument("--json", help="also save the proposed rows to this file")
    a = ap.parse_args(argv)
    import main as bot
    log_rows, orphans, still = pair(json.load(open(a.log))["rows"], a.since)
    rows = combine(json.load(open(a.page))["rows"], log_rows)
    if a.ledger:
        led = json.load(open(a.ledger))
        add_ledger(rows, led["rows"] if isinstance(led, dict) else led)
    eff = effect(bot, rows)
    print(f"DRY RUN, nothing written. Closed real trades since {a.since}: {len(rows)} ({sum(r['source'] == 'page' for r in rows)} already on the "
          f"page, {sum(r['source'] != 'page' for r in rows)} missing), {sum(r['status'] == 'unpriced' for r in rows)} without an exit price.")
    for r in sorted(rows, key=lambda r: (r["exit_day"], r["kotak_trading_symbol"] or "")):
        print(f"  {r['exit_day']} {r['source']:12} {r['kotak_trading_symbol'] or r.get('symbol')} {r['direction']} {r['qty']:g} @ {r['entry_price']} -> "
              f"{r['exit_price']} net {r.get('net_ret_pct')}% {r['strategy_tag']}" if r["qty"] else
              f"  {r['exit_day']} {r['source']:12} {r['kotak_trading_symbol'] or r.get('symbol')} {r['direction']} option, no price in the log, {r['strategy_tag']}")
    print("Exits with no entry in the log:", orphans or "none")
    print("Entries with no exit in the log (open, or the exit fill is only at Kotak):", still or "none")
    print("Updated PFnet per strategy (backtest -> with page rows -> with all rows), View 1 slots passed before / after:")
    for name, v in sorted(eff["after"].items()):
        b = eff["before"].get(name, {}).get("updated_pfnet")
        s0, s1 = (slot_names(bot, x if x is not None else v["backtest_pfnet"], name) for x in (b, v["updated_pfnet"]))
        print(f"  {name}: {v['backtest_pfnet']} -> {b} -> {v['updated_pfnet']} (real trades {v['real_n']}) slots {s0} / {s1}"
              f"{'  <-- CHANGES' if s0 != s1 else ''}{' ' + v['reason'] if v.get('reason') else ''}")
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"note": "B-2105 proposed rows, dry run, not loaded anywhere", "since": a.since, "rows": rows}, f, indent=1)
    return rows, eff


if __name__ == "__main__":
    main()
