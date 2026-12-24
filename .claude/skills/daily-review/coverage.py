"""Who traded real money, who never did, and why: strategies, NIFTY 200 stocks, indices and commodities (user 2026-12-24:
"Keep both - strategy list and symbol list and index list - part of 4pm report"). Read-only: git copies plus saved live answers.

Usage: coverage.py --live DIR --out DIR [--since 2026-09-01]
DIR holds diag.sh logs (the last line starting with "{" is the answer); a missing one is named in the report, never guessed:
  funnel.log /entry-funnel?rejects=1   paper.log /paper-swing-open-positions   scans.log /symbol-check-counts-today
  index.log  /index-intraday-paper     mcx.log   /mcx-intraday-paper?limit=500
Writes strategies.csv, never_traded.csv, nifty200.csv, indices.csv and prints the summary. Order ids and account details are never written."""
import argparse
import collections as C
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
IST = lambda ts: dt.datetime.fromtimestamp(float(ts), dt.timezone.utc) + dt.timedelta(minutes=330)  # noqa: E731
SPLITS = {"TECHM.NS": (2, "2026-11-30")}  # bonus / split between entry and exit: exit price x factor
FILLS_FROM = "2026-11-02"  # first day with a full Kotak fill record
IGNORE = {"skipped_exit_in_flight", "skipped_already_closed_at_kotak"}
UNDERLYINGS = ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTY", "BANKEX", "SENSEX", "NATGASMINI", "NATURALGAS", "CRUDEOILM", "CRUDEOIL",
               "GOLDPETAL", "GOLDM", "GOLD", "SILVERMIC", "SILVERM", "SILVER", "COPPER")


def git_rows(path):
    out = {}
    for b in ("origin/main", "origin/state-sync"):
        r = subprocess.run(["git", "-C", ROOT, "show", f"{b}:{path}"], capture_output=True, text=True)
        if r.returncode:
            continue
        d = json.loads(r.stdout)
        for x in d if isinstance(d, list) else next((v for v in d.values() if isinstance(v, list)), []):
            out.setdefault(json.dumps([x.get(k) for k in ("ts", "symbol", "event", "leg", "status", "strategy", "day", "trdsym", "source", "tag",
                                                         "sig_bar_ts", "updated_at", "created_at")]), x)
    return list(out.values())


def live(d, name, missing):
    try:
        return json.loads([x for x in open(os.path.join(d, name + ".log"), errors="ignore") if x.startswith(("{", "["))][-1])
    except (OSError, IndexError, ValueError):
        missing.append(name)
        return {}


def allowed():
    """{tag: facts} with ok = the live rule lets it trade real money (the newest saved viability definition)."""
    os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "x.db"))
    import main
    import strategy_registry as sr
    row = git_rows("docs/tables/strategy_viable_stack.json")
    row = max(row, key=lambda r: float(r["created_at"]))
    adm = main._slots_admit_map(main._stack_slots(row["label"], row["names"]))
    main._load_viable_overrides = lambda *a, **k: None
    sr.VIABLE_STACK_ACTIVE = True
    sr.VIABLE_OVERRIDES.clear()
    sr.VIABLE_OVERRIDES.update(dict.fromkeys(adm, 1) if isinstance(sr.VIABLE_OVERRIDES, dict) else set(adm))
    reg, out = {d.name: d for d in sr.REGISTRY}, {}
    for t, n in main._STRATEGY_TAG_TO_REGISTRY_NAME.items():
        d = reg.get(n)
        out[t] = {"ok": main._viability_verdict(t, False)[0], "tf": d.timeframe if d else "", "pf": d.metrics.pfnet if d and d.metrics else None}
    return out, set(main._IDX_IP_REAL_CELLS), set(main._MCX_IP_REAL_CELLS)


def trades(since):
    import rebuild_real_closed_trades as R
    R.TAG = re.compile(r"(?:strategy[_ ](?:tag=)?|View 6 )([A-Za-z0-9_|]{6,})")
    ev, led = git_rows("docs/tables/real_order_events.json") + git_rows("docs/real_order_log.json"), git_rows("docs/tables/kotak_fill_ledger.json")
    note = json.load(open(os.path.join(ROOT, "docs", "kotak_contract_note_fills.json")))
    led = [x for x in led if x["day"] not in note["covered_days"]]
    have = {(x["day"], x["trdsym"]) for x in led if x["source"] == "kotak_positions"}
    led += [dict(x, source="kotak_positions") for x in note["rows"] if x["source"] != "opening" and (x["day"], x["trdsym"]) not in have]
    closed, _, still = R.pair(ev, since)
    R.add_ledger(closed, led)
    out = []
    for r in closed:
        opt = ":" in r["symbol"]
        px, f = r["exit_price"], SPLITS.get(r["symbol"])
        if px and f and R.ist_day(r["opened_ts"]) < f[1] <= r["exit_day"]:
            px *= f[0]
        pnl = None if opt or not px or not r["entry_price"] else (px - r["entry_price"]) * r["qty"] * (1 if r["direction"] == "long" else -1)
        out.append({"tag": r["strategy_tag"] or "(not recorded)", "symbol": r["symbol"], "opt": opt, "day": R.ist_day(r["opened_ts"]), "exit": r["exit_day"],
                    "open": False, "pnl": pnl})
    for x in still:  # no exit in the log: closed later at Kotak (a sell in the ledger after the entry) or still open
        t, sign = x["symbol"].replace(".NS", "-EQ"), 1 if x["direction"] == "long" else -1
        side = "sell" if sign > 0 else "buy"
        f = next((y for y in sorted(led, key=lambda y: y["day"]) if y["trdsym"] == t and y["day"] >= x["entry_day"] and y["source"] == "kotak_positions"
                  and float(y[f"{side}_qty"] or 0) >= float(x["qty"] or 0) > 0), None)
        pnl = (float(f[f"{side}_amt"]) / float(f[f"{side}_qty"]) - x["entry_price"]) * x["qty"] * sign if f and x["entry_price"] else None
        out.append({"tag": x["strategy_tag"] or "(not recorded)", "symbol": x["symbol"], "opt": ":" in x["symbol"], "day": x["entry_day"], "exit": f["day"] if f else "",
                    "open": not f and x["entry_day"] >= FILLS_FROM, "pnl": pnl})  # older: Kotak's fills are not on record, result unknown
    return out, led


def tally(rows):
    n = {"trades": len(rows), "won": 0, "lost": 0, "open": 0, "no_exit_price": 0, "options": 0, "rupees_before_charges": 0.0}
    for r in rows:
        if r["opt"]:
            n["options"] += 1
        elif r["open"]:
            n["open"] += 1
        elif r["pnl"] is None:
            n["no_exit_price"] += 1
        else:
            n["won" if r["pnl"] > 0 else "lost"] += 1
            n["rupees_before_charges"] = round(n["rupees_before_charges"] + r["pnl"], 2)
    return n


def save(path, rows):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--since", default="2026-09-01")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    missing = []
    fun, pap, scn, idx, mcx = (live(a.live, n, missing) for n in ("funnel", "paper", "scans", "index", "mcx"))
    el, idx_tags, mcx_tags = allowed()
    ok = {t for t, x in el.items() if x["ok"]}
    tr, led = trades(a.since)
    att = [x for x in git_rows("docs/real_trade_log.json") if not str(x.get("detail") or "").startswith("[exit]") and x["status"] not in IGNORE | {"confirmed"}]
    scans = C.Counter()
    for x in git_rows("docs/tables/strategy_scan_counts.json"):
        scans[x["tag"]] += int(float(x["n"]))
    paper_idx = git_rows("docs/tables/index_intraday_paper_trades.json") + git_rows("docs/tables/mcx_intraday_paper_trades.json")
    by_tag, by_sym, why_tag, why_sym = C.defaultdict(list), C.defaultdict(list), C.defaultdict(C.Counter), C.defaultdict(C.Counter)
    for r in tr:
        by_tag[r["tag"]].append(r)
        by_sym[r["symbol"].split(":")[0] + ".NS" if r["opt"] else r["symbol"]].append(r)
    for x in {(x.get("strategy"), x["day"], x["symbol"], x["status"]) for x in att}:
        why_tag[x[0]][x[3]] += 1
        why_sym[x[2]][x[3]] += 1

    # 1. strategies
    save(os.path.join(a.out, "strategies.csv"), [{"strategy": t, **tally(r), "allowed_today": "yes" if t in ok else "no", "last_entry": max(x["day"] for x in r)}
                                                 for t, r in sorted(by_tag.items(), key=lambda z: -len(z[1]))])
    fired = {x["tag"] for x in paper_idx}
    never, groups = [], C.Counter()
    for t in sorted(ok - set(by_tag)):
        if why_tag[t]:
            g = "signal reached the order step, blocked"
        elif t in idx_tags or t in mcx_tags:
            g = ("index" if t in idx_tags else "commodity") + (" rule: paper trade, no real one" if t in fired else " rule: no signal on record")
        else:
            g = "stock rule: scanned, no order attempt" if scans[t] else "NO SCAN COUNT"
        groups[g] += 1
        never.append({"strategy": t, "candle": el[t]["tf"], "backtest_pfnet": el[t]["pf"], "why": g, "blocks": "; ".join(f"{k} {n}" for k, n in why_tag[t].most_common())})
    save(os.path.join(a.out, "never_traded.csv"), never)

    # 2. NIFTY 200 stocks
    u = json.load(open(os.path.join(ROOT, "docs", "nifty200_universe.json")))["symbols"]
    u = [(x if isinstance(x, str) else x["symbol"]) for x in u]
    u = [x if x.endswith(".NS") else x + ".NS" for x in u]
    rows = pap if isinstance(pap, list) else next((v for v in pap.values() if isinstance(v, list)), [])
    held = {x["symbol"]: x.get("strategy") for x in rows}
    per = scn.get("by_symbol") or {}
    kotak = {x["trdsym"].replace("-EQ", ".NS") for x in led if x["source"] == "kotak_positions"}
    sym, s_never = [], C.Counter()
    for s in u:
        r = {"symbol": s[:-3], **tally(by_sym.get(s, [])), "why_never": ""}
        if s not in by_sym:
            w = why_sym[s]
            top = next((k for k, _ in w.most_common() if k != "skipped_strategy_not_viable"), None)
            r["why_never"] = ("traded at Kotak, entry not in the log" if s in kotak else "NOT SCANNED" if per and not (per.get(s) or {}).get("strategies_tested")
                              else top or ("only strategies not allowed real money" if w else "no signal"))
            s_never[r["why_never"]] += 1
        r.update(blocks="; ".join(f"{k} {n}" for k, n in why_sym[s].most_common(6)), paper_holder=held.get(s, ""),
                 paper_holder_allowed=("yes" if held.get(s) in ok else "no") if s in held else "")
        sym.append(r)
    save(os.path.join(a.out, "nifty200.csv"), sorted(sym, key=lambda r: (-r["trades"], r["symbol"])))

    # 3. indices and commodities: Kotak's own contract-day totals
    ix = {n: {"name": n, "real_contract_days": 0, "won": 0, "lost": 0, "flat": 0, "rupees_before_charges": 0.0} for n in UNDERLYINGS}
    for x in led:
        n = next((n for n in UNDERLYINGS if re.match(n + r"\d", x["trdsym"])), None) if x["source"] == "kotak_positions" else None
        if n and x["buy_qty"] and x["sell_qty"]:
            p = round(float(x["sell_amt"]) - float(x["buy_amt"]), 2)
            ix[n]["real_contract_days"] += 1
            ix[n]["won" if p > 0 else "lost" if p < 0 else "flat"] += 1
            ix[n]["rupees_before_charges"] = round(ix[n]["rupees_before_charges"] + p, 2)
    code = {"nifty": "NIFTY", "sensex": "SENSEX", "banknifty": "BANKNIFTY", "ng": "NATGASMINI", "cl": "CRUDEOILM", "gc": "GOLDM", "si": "SILVERM", "hg": "COPPER"}
    paper = C.Counter(code.get(str(x["sym"]).lower(), str(x["sym"]).upper()) for x in paper_idx)
    rules = C.Counter()
    for t in ok & (idx_tags | mcx_tags):
        head = "_".join(t.split("__")[:2])
        k = next((v for c, v in code.items() if re.search(rf"_{c}(_|$)", head)), None)
        rules[k or "other"] += 1
    for n, r in ix.items():
        r.update(allowed_rules=rules[n], paper_trades_on_record=paper[n])
        r["why_never"] = "" if r["real_contract_days"] else ("no allowed rule" if not rules[n] else "paper trades but no real one: find out why" if paper[n]
                                                            else "allowed rules, no signal on record")
    save(os.path.join(a.out, "indices.csv"), list(ix.values()))

    # summary
    shares = tally(tr)
    print(f"REAL TRADES since {a.since}: {shares}")
    print(f"STRATEGIES traded {len(set(by_tag) - {'(not recorded)'})}, allowed today {len(ok)}, allowed but never traded {len(never)}: {dict(groups.most_common())}")
    done = sum(1 for s in u if s in by_sym or s in kotak)
    print(f"NIFTY 200 stocks traded {done}, never {len(u) - done}: {dict(s_never.most_common())}")
    n_held = [s for s in u if s in held]
    print(f"HELD ON PAPER {len(n_held)} of {len(u)}, {sum(held[s] not in ok for s in n_held)} by strategies not allowed real money")
    print("INDICES / COMMODITIES", {n: (r["real_contract_days"], r["won"], r["lost"], r["rupees_before_charges"], r["why_never"]) for n, r in ix.items()
                                    if r["real_contract_days"] or r["allowed_rules"]})
    d = C.Counter(x["day"] for x in att if x.get("strategy") in ok)
    print("ORDER ATTEMPTS BY ALLOWED STRATEGIES, last 8 days:", dict(sorted(d.items())[-8:]))
    for c, v in (fun.get("categories") or {}).items():
        st = v.get("strategies") or []
        if v.get("viable_strategies"):
            print(f"TODAY {c}: attempts {v.get('attempts_total')}, placed {v.get('placed')}, held-stock blocks {sum(s.get('blocked_by_position', 0) for s in st)} "
                  f"({sum(s.get('blocked_by_position', 0) for s in st if s['strategy'] in ok)} allowed), {v.get('verdict')}")
    for n, x in (("index", idx), ("commodity", mcx)):
        h = x.get("health") or {}
        if h:
            print(f"TODAY {n} engine: rules {h.get('cells')}, opened {h.get('opened')}, real legs {len(x.get('real_legs') or [])}, last error {h.get('last_error')}, broken {len(h.get('broken_cells') or {})}")
    print("NOT READ (say so in the report):", missing or "nothing missing")


if __name__ == "__main__":
    main()
