"""B-2200 (user 24-Dec-2026: "Log each remark so that u can investigate later. Why scanning not done. Or any issue."):
one small row per day, strategy, engine and reason, so any wired strategy can be asked "why did you not trade that day?".

RECORD ONLY. Nothing here is read by an entry, exit, stop, size or viability decision. note() adds up in memory (a dict
update, no database, no network) and never raises; flush() writes the sums in one short batch from the git-push thread.
Never stored: account ids, order ids, prices or money figures (scrub() masks every number in the free text)."""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import zlib

TABLE = "strategy_remarks"
KEEP_DAYS = 30
FLUSH_EVERY_S = 300
GIT_PUSH_EVERY_S = 1800
MAX_PENDING = 20000     # rows waiting in memory; past it new keys are counted under OVERFLOW
MAX_SYMBOLS = 400       # distinct symbols remembered per row (the watchlist is about 250)
DETAIL_MAX = 120
ALL = "*"               # a remark about a whole engine, not one strategy
SCANNED = "scanned"
PACKED = "scanned_packed"  # all plain scan counts of one engine and day in one row (days that are over, and the git copy)
OVERFLOW = "too_many_remarks"
COLS = ("day", "tag", "engine", "reason", "count", "symbols", "first_ts", "last_ts", "last_symbol", "detail")
SCHEMA = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    day TEXT NOT NULL, tag TEXT NOT NULL, engine TEXT NOT NULL, reason TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0, symbols INTEGER NOT NULL DEFAULT 0,
    first_ts REAL, last_ts REAL, last_symbol TEXT, detail TEXT,
    PRIMARY KEY (day, tag, engine, reason)) WITHOUT ROWID"""

_LOCK = threading.Lock()
_PENDING: dict = {}   # key -> [count, first_ts, last_ts, last_symbol, detail] not yet written
_SYMBOLS: dict = {}   # key -> set of symbols seen since start (today only)
_SCANS: dict = {}     # tag -> scans of _SCAN_DAY since start (or since the restore)
_SCAN_DAY = [""]
STATE = {"last_flush_ts": None, "last_flush_rows": 0, "flush_errors": 0, "note_errors": 0, "last_error": None,
         "restored": False, "last_push_ts": None, "push_errors": 0, "last_push_bytes": 0}

_NUM = re.compile(r"(?<![\w.:])[-+]?\d[\d,]*(?:\.\d+)?(?![\w:])")
_MONEY = re.compile(r"(?i)(rs\.?|inr|₹)\s*[-+]?\d[\d,]*(?:\.\d+)?")
_ID = re.compile(r"\b(?=[A-Za-z]*\d)[A-Za-z0-9]{0,40}\d{6,}[A-Za-z0-9]*\b|\b[0-9a-f]{8}-[0-9a-f]{4}[0-9a-f-]*\b")
_ACCOUNT = re.compile(r"(?i)\b(account|client|entity|order)([-_ ]?(?:id|no|code)?[-_ :=]*)(?=\S*\d)\S+")


def scrub(text) -> str | None:
    """Short free text with no account or order id and no figures (every stand-alone number becomes #)."""
    if text is None:
        return None
    s = " ".join(str(text).split())[:600]
    s = _ACCOUNT.sub(r"\1 #", s)
    s = _MONEY.sub(r"\1#", s)
    s = _ID.sub("#", s)
    s = _NUM.sub("#", s)
    return s[:DETAIL_MAX] or None


def reason_key(reason) -> tuple:
    """('skipped_x', rest): the first word is the reason, the rest is detail, so one reason stays one row."""
    s = str(reason or "unknown").strip()
    m = re.match(r"[A-Za-z][A-Za-z0-9_\-]*", s)
    if not m:
        return "other", s
    return m.group(0)[:60], s[m.end():].strip(" :;,|") or None


def note(day: str, tag, engine: str, reason, symbol=None, detail=None, n: int = 1, ts: float | None = None) -> None:
    """Adds one remark in memory. Never raises, never touches the database."""
    try:
        ts = time.time() if ts is None else ts
        reason, rest = reason_key(reason)
        key = (day, str(tag or ALL), str(engine or "other"), reason)
        with _LOCK:
            if reason == SCANNED:
                if _SCAN_DAY[0] != day:
                    _SCANS.clear()
                    _SCAN_DAY[0] = day
                _SCANS[key[1]] = _SCANS.get(key[1], 0) + n
            row = _PENDING.get(key)
            if row is None:
                if len(_PENDING) >= MAX_PENDING:
                    key = (day, ALL, "other", OVERFLOW)
                    row = _PENDING.get(key)
                if row is None:
                    row = _PENDING[key] = [0, ts, ts, None, None]
            row[0] += n
            row[2] = ts
            if symbol:
                row[3] = str(symbol)[:40]
                if reason != SCANNED:  # a scan count needs no symbol list (about 8,000 of them a day)
                    seen = _SYMBOLS.setdefault(key, set())
                    if len(seen) < MAX_SYMBOLS:
                        seen.add(row[3])
            if detail or rest:
                row[4] = detail or rest  # cleaned when written, not in the scan
    except Exception as e:  # noqa: BLE001
        STATE["note_errors"] += 1
        STATE["last_error"] = f"note {type(e).__name__}"


def seen_today(day: str, tag, engine, reason, symbol) -> bool:
    """True when this remark was already noted for the symbol since the start of the process."""
    with _LOCK:
        return str(symbol)[:40] in _SYMBOLS.get((day, str(tag or ALL), str(engine or "other"), reason), ())


def scans_today(tag: str, day: str) -> int:
    return _SCANS.get(tag, 0) if _SCAN_DAY[0] == day else 0


def ensure(conn) -> None:
    conn.execute(SCHEMA)


_UPSERT = (f"INSERT INTO {TABLE} ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))}) "
           "ON CONFLICT (day, tag, engine, reason) DO UPDATE SET count = {count}, "
           "symbols = MAX(symbols, excluded.symbols), first_ts = MIN(COALESCE(first_ts, excluded.first_ts), "
           "COALESCE(excluded.first_ts, first_ts)), last_ts = MAX(COALESCE(last_ts, 0), COALESCE(excluded.last_ts, 0)), "
           "last_symbol = COALESCE(excluded.last_symbol, last_symbol), detail = COALESCE(excluded.detail, detail)")


def flush(connect, today: str, keep_from: str) -> int:
    """Writes what was added since the last flush in one batch. A failed write keeps the sums for the next try.
    Never raises. `connect` returns a sqlite connection, closed here."""
    with _LOCK:
        batch = dict(_PENDING)
        _PENDING.clear()
        sizes = {k: len(_SYMBOLS.get(k, ())) for k in batch}
        for k in [k for k in _SYMBOLS if k[0] != today]:
            _SYMBOLS.pop(k, None)
    if not batch:
        STATE["last_flush_ts"] = time.time()
        return 0
    conn = None
    try:
        conn = connect()
        ensure(conn)
        conn.executemany(_UPSERT.format(count="count + excluded.count"),
                         [(*k, v[0], sizes[k], v[1], v[2], v[3], scrub(v[4])) for k, v in batch.items()])
        conn.execute(f"DELETE FROM {TABLE} WHERE day < ?", (keep_from,))
        _pack_old(conn, today)
        conn.commit()
        STATE.update(last_flush_ts=time.time(), last_flush_rows=len(batch))
        return len(batch)
    except Exception as e:  # noqa: BLE001
        STATE["flush_errors"] += 1
        STATE["last_error"] = f"flush {type(e).__name__}: {str(e)[:100]}"
        with _LOCK:
            for k, v in batch.items():
                cur = _PENDING.get(k)
                if cur is None:
                    _PENDING[k] = v
                else:
                    cur[0] += v[0]
                    cur[1] = min(cur[1], v[1])
                    cur[3], cur[4] = cur[3] or v[3], cur[4] or v[4]
        return 0
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def _pack_old(conn, today: str) -> None:
    """The scan counts of days that are over become one row per engine (about 8,000 rows a day otherwise)."""
    for (day,) in conn.execute(f"SELECT DISTINCT day FROM {TABLE} WHERE day < ? AND reason = ? AND tag <> ?",
                               (today, SCANNED, ALL)).fetchall():
        old = [dict(zip(COLS, tuple(r))) for r in conn.execute(
            f"SELECT {','.join(COLS)} FROM {TABLE} WHERE day = ? AND reason IN (?, ?)", (day, SCANNED, PACKED))]
        keep = [dict(r) for r in pack(unpack(old, day)) if r["reason"] == PACKED]
        conn.execute(f"DELETE FROM {TABLE} WHERE day = ? AND reason = ? AND tag <> ?", (day, SCANNED, ALL))
        conn.executemany(f"INSERT OR REPLACE INTO {TABLE} (day, tag, engine, reason, count, detail) VALUES (?,?,?,?,?,?)",
                         [(r["day"], r["tag"], r["engine"], r["reason"], r["count"], r["detail"]) for r in keep])


def rows(conn, day: str) -> list:
    """Stored rows of the day plus what is still in memory."""
    ensure(conn)
    out = {}
    stored = [dict(zip(COLS, tuple(r))) for r in conn.execute(f"SELECT {','.join(COLS)} FROM {TABLE} WHERE day = ?", (day,))]
    for d in unpack(stored, day):
        out[(d["day"], d["tag"], d["engine"], d["reason"])] = d
    with _LOCK:
        wait = [(k, list(v), len(_SYMBOLS.get(k, ()))) for k, v in _PENDING.items() if k[0] == day]
    for k, v, ns in wait:
        d = out.get(k)
        if d is None:
            out[k] = dict(zip(COLS, (*k, v[0], ns, v[1], v[2], v[3], scrub(v[4]))))
        else:
            d.update(count=d["count"] + v[0], symbols=max(d["symbols"], ns), last_ts=v[2],
                     last_symbol=v[3] or d["last_symbol"], detail=scrub(v[4]) or d["detail"])
    return list(out.values())


# ---- git copy: one file per day, plain scan counts packed so they stay small ----
def pack(day_rows: list) -> list:
    """Rows as stored in git: every remark as is; the plain scan counts of one engine as ONE packed row."""
    out, scans = [], {}
    for r in day_rows:
        if r["reason"] == SCANNED and r["tag"] != ALL:
            m = scans.setdefault((r["day"], r["engine"]), {})
            m[r["tag"]] = max(m.get(r["tag"], 0), int(r["count"]))
        else:
            out.append({c: (round(r[c]) if c in ("first_ts", "last_ts") and r[c] else r[c]) for c in COLS})
    for (day, eng), m in scans.items():
        blob = base64.b64encode(zlib.compress(json.dumps(m, sort_keys=True).encode(), 9)).decode()
        out.append({"day": day, "engine": eng, "tag": ALL, "reason": PACKED, "count": len(m), "detail": blob})
    return sorted(out, key=lambda r: (r["day"], r["engine"], r["reason"], r["tag"]))


def git_text(day: str, packed: list) -> str:
    """One row per line, empty fields left out: small, and git stores only the lines that changed."""
    return ('{"day": "%s", "rows": [\n' % day) + ",\n".join(
        json.dumps({k: v for k, v in r.items() if v not in (None, "", 0) and k != "day" and not (k == "count" and v == 1)},
                   separators=(",", ":"), sort_keys=True) for r in packed) + "\n]}\n"


def unpack(git_rows: list, day: str | None = None) -> list:
    out = []
    for r in git_rows or []:
        r = {"day": day, "count": 1, "symbols": 0, **r}
        if r.get("reason") == PACKED:
            for tag, n in json.loads(zlib.decompress(base64.b64decode(r["detail"]))).items():
                out.append(dict.fromkeys(COLS) | {"day": r["day"], "engine": r["engine"], "tag": tag,
                                                  "reason": SCANNED, "count": int(n), "symbols": 0})
        else:
            out.append({c: r.get(c) for c in COLS})
    return out


def merge_in(conn, add: list) -> int:
    """Puts rows from the git copy into the table: the higher count wins (a count only grows within a day)."""
    ensure(conn)
    ok = [r for r in add if r.get("day") and r.get("tag") and r.get("engine") and r.get("reason")]
    conn.executemany(_UPSERT.format(count="MAX(count, excluded.count)"),
                     [tuple((r.get(c) or 0) if c in ("count", "symbols") else r.get(c) for c in COLS) for r in ok])
    conn.commit()
    return len(ok)


def seed_scans(conn, day: str) -> None:
    """After a restart: today's scan counts already stored go back into the counters the views read."""
    ensure(conn)
    with _LOCK:
        if _SCAN_DAY[0] != day:
            _SCANS.clear()
            _SCAN_DAY[0] = day
        for tag, n in conn.execute(f"SELECT tag, SUM(count) FROM {TABLE} WHERE day = ? AND reason = ? GROUP BY tag",
                                   (day, SCANNED)):
            _SCANS[tag] = max(_SCANS.get(tag, 0), int(n))


def reset() -> None:
    """Tests only."""
    with _LOCK:
        _PENDING.clear()
        _SYMBOLS.clear()
        _SCANS.clear()
        _SCAN_DAY[0] = ""
    STATE.update(restored=False, last_push_ts=None, last_flush_ts=None, flush_errors=0, note_errors=0, last_error=None)
