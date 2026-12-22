#!/usr/bin/env python3
"""B-2013: small read-only view of the real order log (a saved /real-order-log JSON or docs/real_order_log.json).

  python3 scripts/orderlog.py                              counts by event, day and symbol
  python3 scripts/orderlog.py --day today --event placed   matching rows, newest last (IST)
  python3 scripts/orderlog.py saved.json --symbol BEL --reason "daily cap" --limit 20

Reads one local file; no network, no writes. Repeated copies of one event (same time and text) count once. Order ids and any other long number print as <id>, client codes as <client>.
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import sys

DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "real_order_log.json")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
TEXT_KEYS = ("prev_state", "new_state", "detail")
_CLIENT = re.compile(r"""\b(ucc|client[ _-]?(?:id|code)?|account(?:[ _-]?(?:id|no|number))?|actid|user[ _-]?id|clCode|mobile(?:[ _-]?(?:no|number))?|pan)"""
                     r"""(["']?\s*[:=#]\s*["']?)[^\s,;|"'}\])]+""", re.I)
_ID = re.compile(r"(?<![\w.])(?=[A-Z-]*\d)[A-Z]{0,4}-?\d{8,}(?![\w.]*\w)|\d{10,}(?!\.\d)")
_UUID = re.compile(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", re.I)
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")


def mask(text, order_id=None) -> str:
    """Any order id, account / client value or other long number replaced by a placeholder."""
    s = "" if text is None else str(text)
    if order_id:
        s = s.replace(str(order_id), "<id>")
    s = _CLIENT.sub(r"\1\2<client>", s)
    s = _PAN.sub("<client>", _UUID.sub("<id>", s))
    return _ID.sub("<id>", s)


def load(path) -> list:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, dict):  # a saved response
        d = next((d[k] for k in ("events", "rows", "log", "orders", "data") if isinstance(d.get(k), list)), None)
    if not isinstance(d, list):
        raise ValueError("no list of order events in this file")
    seen = {}  # the archive holds the same event several times (re-saved with a new row id): counted once
    for r in d:
        if isinstance(r, dict) and r.get("event"):
            seen.setdefault(json.dumps({k: v for k, v in r.items() if k != "id"}, sort_keys=True, default=str), r)
    return sorted(seen.values(), key=lambda r: _ts(r) or 0.0)


def _ts(r):
    try:
        return float(r.get("ts"))
    except (TypeError, ValueError):
        return None


def ist(r) -> str:
    t = _ts(r)
    return dt.datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d %H:%M:%S") if t else "no time"


def pick(rows, symbol=None, event=None, day=None, reason=None) -> list:
    """symbol: exact, or without its suffix (BEL = BEL.NS); event: exact or a prefix ending in *; reason: any text."""
    if day == "today":
        day = dt.datetime.now(IST).strftime("%Y-%m-%d")

    def ok(r):
        syms = {str(r.get(k) or "").upper() for k in ("symbol", "kotak_trading_symbol")}
        if symbol and symbol.upper() not in syms | {re.split(r"[.-]", s)[0] for s in syms}:
            return False
        ev = str(r["event"]).lower()
        if event and not (ev.startswith(event[:-1].lower()) if event.endswith("*") else ev == event.lower()):
            return False
        if day and not ist(r).startswith(day):
            return False
        return not reason or any(reason.lower() in str(r.get(k) or "").lower() for k in TEXT_KEYS)
    return [r for r in rows if ok(r)]


def counts(rows, top=15) -> str:
    out = [f"{len(rows)} events" + (f", {ist(rows[0])} to {ist(rows[-1])} IST" if rows else "")]
    for name, key in (("event", lambda r: r["event"]), ("day (IST)", lambda r: ist(r)[:10]),
                      ("symbol", lambda r: r.get("symbol") or "-")):
        c = collections.Counter(map(key, rows))
        items = sorted(c.items(), reverse=True) if name.startswith("day") else c.most_common()
        out.append(f"by {name}: " + ", ".join(f"{mask(k)} {n}" for k, n in items[:top])
                   + (f", +{len(items) - top} more" if len(items) > top else ""))
    return "\n".join(out)


def line(r, width=160) -> str:
    oid = r.get("order_id")
    state = " -> ".join(mask(r[k], oid) for k in ("prev_state", "new_state") if r.get(k))
    s = " | ".join(x for x in (f"{ist(r)} {mask(r.get('symbol') or '-', oid)} {r.get('leg') or '-'} {r['event']}" +
                               (" <id>" if oid else ""), state, mask(r.get("detail"), oid)) if x)
    s = " ".join(s.split())
    return s if len(s) <= width else s[:width - 3] + "..."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read-only view of the real order log (times in IST, ids masked).")
    ap.add_argument("file", nargs="?", default=DEFAULT)
    ap.add_argument("--symbol")
    ap.add_argument("--event", help="exact event, or a prefix with *: 'skipped*'")
    ap.add_argument("--day", help="YYYY-MM-DD (IST) or today")
    ap.add_argument("--reason", help="text inside the state or detail")
    ap.add_argument("--limit", type=int, default=30, help="rows shown, newest kept")
    ap.add_argument("--width", type=int, default=160)
    ap.add_argument("--counts", action="store_true", help="counts only, even with a filter")
    a = ap.parse_args(argv)
    try:
        rows = load(a.file)
    except (OSError, ValueError) as e:
        print(f"cannot read the log: {type(e).__name__}", file=sys.stderr)
        return 2
    rows = pick(rows, a.symbol, a.event, a.day, a.reason)
    print(counts(rows))
    if rows and not a.counts and (a.symbol or a.event or a.day or a.reason):
        shown = rows[-max(a.limit, 1):]
        print(f"rows ({len(shown)} of {len(rows)}, IST):")
        print("\n".join(line(r, max(a.width, 40)) for r in shown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
