"""B-2068: Kotak contract searches without parsing the whole contract list into memory.

Kotak's SDK (services/scrip_search.py) reads the full segment file (NSE F&O: about 100,000 contracts) into a pandas
frame on every search_scrip call, then keeps the few matching rows. One call adds some hundred MB for a second or two,
and two at once stack up (28-Dec-2026: 1,602 MB at 00:17 IST inside search_scrip, 1,641 MB at 09:16 IST).

install() leaves the SDK's own filter, date and sort code untouched. It only hands that code a frame that already lacks
the rows which cannot match:
  * the column types of the whole file are read once per file, in small pieces, so a filtered frame has exactly the types
    the full read gives (the answer is the same, value for value: tests/test_b2068_scrip_lowmem.py);
  * lines without the searched text are dropped before pandas sees them;
  * parses run one at a time (never the download, and a waiting caller goes ahead after LOCK_WAIT_S).
Anything unusual (a quoted value over two lines, odd column types, a search text with special characters, any error) falls back
to the SDK's full read, as before."""
from __future__ import annotations

import contextlib
import functools
import io
import re
import threading
import zlib

import pandas as pd

ENABLED = True
LOCK_WAIT_S = 20
CHUNK_ROWS = 4000
_PLAIN = re.compile(r"[a-z0-9&_ -]+\Z")  # no character with a meaning in a regular expression (the SDK's match is one)
_NEEDED = ("pExpiryDate", "pSymbolName", "pOptionType", "dStrikePrice;")  # columns the SDK's own code reads
_ctx = threading.local()
_parse_lock = threading.Lock()
_dtypes: dict = {}  # segment -> (file key, {column: type} or None)
STATS = {"small": 0, "full": 0, "scans": 0, "last_error": None}


@contextlib.contextmanager
def only_columns(*names):
    """Searches inside this block return just these columns (plus the four the SDK needs): a whole-segment search is
    otherwise a list of tens of thousands of dicts with every column."""
    prev = getattr(_ctx, "columns", None)
    _ctx.columns = set(names)
    try:
        yield
    finally:
        _ctx.columns = prev


def _scan_dtypes(content: bytes):
    """{column: type} as one full read (low_memory=False) would infer it, or None when that cannot be told in pieces."""
    if content.count(b"\r") != content.count(b"\r\n"):
        return None
    if b'"' in content and any(line.count(b'"') % 2 for line in io.BytesIO(content)):
        return None  # a quoted value runs over a line end, so lines are not rows
    seen: dict = {}
    with pd.read_csv(io.BytesIO(content), low_memory=False, chunksize=CHUNK_ROWS) as reader:
        for chunk in reader:
            if not isinstance(chunk.index, pd.RangeIndex):
                return None
            for col, typ in chunk.dtypes.items():
                seen.setdefault(col, set()).add(str(typ))
    out = {}
    for col, types in seen.items():
        if not types <= {"int64", "float64", "object", "str"} or {"object", "str"} <= types:
            return None
        text = "str" if "str" in types else (object if "object" in types else None)  # pandas 3 calls text "str"
        out[col] = text or ("float64" if "float64" in types else "int64")
    return out or None


def _file_dtypes(segment, content: bytes):
    key = (len(content), zlib.crc32(content))
    hit = _dtypes.get(segment)
    if hit is None or hit[0] != key:
        STATS["scans"] += 1
        hit = _dtypes[segment] = (key, _scan_dtypes(content))
    return hit[1]


def _matching_lines(content: bytes, symbol: str) -> bytes:
    """The header plus every line that holds the text anywhere, in file order."""
    head_end = content.find(b"\n") + 1
    low, want = content.lower(), symbol.encode()
    parts, pos = [content[:head_end]], head_end
    while head_end:
        hit = low.find(want, pos)
        if hit < 0:
            break
        start = max(low.rfind(b"\n", 0, hit) + 1, head_end)
        end = low.find(b"\n", hit)
        end = len(content) if end < 0 else end + 1
        parts.append(content[start:end])
        pos = end
    return b"".join(parts)


def _read_small(content: bytes):
    """The frame without the rows / columns this search cannot use, or None = use the SDK's full read."""
    symbol, segment, columns = _ctx.symbol, _ctx.segment, getattr(_ctx, "columns", None)
    if symbol and not _PLAIN.match(symbol):
        return None
    if not symbol and not columns:
        return None
    dtypes = _file_dtypes(segment, content)
    if dtypes is None:
        return None
    if symbol:
        content = _matching_lines(content, symbol)
    kw = {}
    if columns:
        keep = columns | set(_NEEDED)
        kw["usecols"] = [c for c in dtypes if str(c).strip() in keep]
        dtypes = {c: dtypes[c] for c in kw["usecols"]}
    return pd.read_csv(io.BytesIO(content), dtype=dtypes, low_memory=False, **kw)


def _read_csv(source, *args, **kwargs):
    if not (ENABLED and getattr(_ctx, "active", False) and isinstance(source, io.BytesIO) and not args
            and kwargs == {"low_memory": False}):
        return pd.read_csv(source, *args, **kwargs)
    got = _parse_lock.acquire(timeout=LOCK_WAIT_S)
    try:
        try:
            df = _read_small(source.getvalue())
        except Exception as e:  # noqa: BLE001 - the SDK's own read answers instead
            STATS["last_error"] = f"{type(e).__name__}: {str(e)[:120]}"
            df = None
        STATS["small" if df is not None else "full"] += 1
        return df if df is not None else pd.read_csv(source, **kwargs)
    finally:
        if got:
            _parse_lock.release()


class _Pandas:
    """pandas as the SDK's search module sees it: only read_csv differs."""
    read_csv = staticmethod(_read_csv)

    def __getattr__(self, name):
        return getattr(pd, name)


def install() -> bool:
    """Once per process. False (and nothing changed) when the SDK no longer looks as expected."""
    try:
        from neo_api_client.services import scrip_search as mod
        inner = mod.ScripSearch.scrip_search
        if getattr(inner, "_b2068", False):
            return True
        if not hasattr(mod, "pd"):
            return False

        @functools.wraps(inner)
        def scrip_search(self, symbol, exchange_segment, *args, **kwargs):
            _ctx.symbol, _ctx.segment, _ctx.active = str(symbol or ""), exchange_segment, True
            try:
                return inner(self, symbol, exchange_segment, *args, **kwargs)
            finally:
                _ctx.active = False
        scrip_search._b2068 = True
        mod.pd = _Pandas()
        mod.ScripSearch.scrip_search = scrip_search
        return True
    except Exception as e:  # noqa: BLE001 - searches then work as the SDK ships them
        STATS["last_error"] = f"install: {type(e).__name__}: {str(e)[:120]}"
        return False
