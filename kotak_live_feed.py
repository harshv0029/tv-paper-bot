"""
Kotak Neo live tick feed - background WebSocket consumer.

Explicit user instruction (2026-09-04): stream real live ticks from Kotak
Neo via its SFeed WebSocket (kotakneoapi v3's create_websocket()/
subscribe_scrips(), confirmed real against the SDK's actual source before
building on it - see docs/TRADING_CONSTRAINTS.md "Kotak Neo connection").

This is DISPLAY data only. Nothing here feeds any strategy's entry/exit
decisions - those still run entirely on Yahoo Finance candle history,
which this feed cannot replace (Kotak's Trade API has no historical/
candle endpoint at all, documented at length elsewhere in this repo).
Also does NOT place, modify, or cancel any order - read-only market data,
same isolation-from-the-trading-engine rule as kotak_neo.py's other
functions.

Runs as a background asyncio task (see main.py's startup event),
completely isolated from the scheduler's own task - a crash or reconnect
loop here never affects paper-trading signal generation.

Render free-tier reality, stated plainly rather than glossed over: the
whole process suspends on inactivity, which kills this task along with
everything else. It isn't "always-on" in the strict sense - it's "on
whenever the app process itself is," restarting fresh (re-login,
re-resolve tokens, re-subscribe) each time a request wakes the app back
up, via the same startup event that launches it the first time.
"""
import asyncio
import weakref
import contextlib
import time

import kotak_neo
import kotak_scrip_lowmem

# In-memory tick store - deliberately not persisted. This is live display
# data, stale the instant the process restarts, and nothing downstream
# needs it to survive a restart (unlike the journal-synced trading state).
# {watchlist_symbol: {"ltp": float, "trading_symbol": str,
#                      "instrument_token": str, "updated_at_utc": float,
#                      B-1512: "exchange_segment", "last_trade_epoch", "volume_traded_today",
#                      "trade_advanced_at_utc"}}
_live_ticks: dict = {}

_feed_status = {
    "connected": False,
    "last_error": None,
    "started_at_utc": None,
    "subscribed_symbols": [],
    "unresolved_symbols": [],
    # B-1269: the MCX futures contract each proxy (GC=F/SI=F/CL=F) resolved to, so the expiry roll
    # is visible on /kotak-neo/live-ticks' status without waiting for a tick.
    "mcx_contracts": {},
    "resolve_error": None,  # B-2270: why the share list did not load (None = it loaded)
    "reload_at_utc": None,  # B-2270: when an incomplete share list is loaded again
}

# After the SDK's own built-in initial-connect retries (max_connect_retries,
# default 3) are exhausted, or after a post-connect failure exhausts
# max_reconnect_attempts, this task waits before trying the whole
# login+resolve+connect sequence again from scratch - each attempt is a
# REAL TOTP login against the live account, so a sustained outage must
# never turn into a login every RESTART_BACKOFF_MIN_SECONDS for hours
# (found in a real-money risk review 2026-09-04) - backoff doubles on
# each consecutive failure, capped at RESTART_BACKOFF_MAX_SECONDS, and
# resets to the minimum the moment a connection actually succeeds.
RESTART_BACKOFF_MIN_SECONDS = 60
RESTART_BACKOFF_MAX_SECONDS = 900  # 15 min ceiling

# Hard ceilings on this loop's own two blocking calls (2026-09-16/17,
# live incident): a live check found BOTH this feed and
# kotak_fo_candle_feed's own feed stuck at connected: false forever,
# even though the app itself had booted fine. main._heavy_startup_
# resolve_lock (shared by both feeds, to stop their heavy resolves'
# peak memory from stacking) has no timeout of its own - if either of
# THIS module's own calls hangs at a network layer that ignores its
# own timeout (same failure class already found and fixed for the
# Upstash hydration calls), the lock never gets released and the OTHER
# feed then waits on it forever too. LOGIN_TIMEOUT_SECONDS is short -
# login() is a single request. RESOLVE_TOKENS_TIMEOUT_SECONDS is
# longer - resolve_tokens() downloads/parses Kotak's entire nse_cm
# scrip master (see the comment above _TOKEN_MAP_CACHE_TTL_SECONDS
# below), genuinely slower under healthy conditions than a plain login.
LOGIN_TIMEOUT_SECONDS = 30
RESOLVE_TOKENS_TIMEOUT_SECONDS = 120

# Cached resolved tokens - added 2026-09-07 after a second Render OOM
# crash (Render's own email alert) with the earlier fetch_ohlc leak
# already fixed. Root cause here: resolve_tokens() downloads and parses
# Kotak's ENTIRE nse_cm scrip master (tens of thousands of rows, a large
# CSV) via search_scrip - and, per its own docstring, that full download
# happens regardless of how many symbols are actually being resolved, so
# this was never proportional to watchlist size. The problem is WHEN it
# ran: every single time run_feed's outer loop retried after ANY failure
# (min 60s backoff, uncapped attempts) - a long-lived free-tier websocket
# dropping periodically means this large transient parse repeats
# indefinitely, and Python/glibc doesn't reliably return that memory to
# the OS between parses, so RSS ratchets upward over many reconnects
# rather than settling back down. Instrument tokens for a given symbol
# don't change intraday, so there was never a need to re-resolve them on
# every reconnect - cached here with a 24h TTL (resolved once per day,
# reused across however many reconnects happen in between); a fresh
# login is still required every reconnect (session tokens DO expire),
# just not a fresh scrip-master download.
_TOKEN_MAP_CACHE_TTL_SECONDS = 24 * 60 * 60
_token_map_cache = {"value": None, "resolved_at": 0.0}

# B-2270 (live 30-Dec 12:34 to 31-Dec-2026 09:47 IST): the share list failed to load at one boot, the empty map was kept
# for 24 h and every real share entry was refused. A map with more than this many shares, or any commodity, missing is never kept: the feed
# runs on what it has and loads the list again after 1, 2, 4, 8, then every 15 minutes (the download is large).
MAX_MISSING_SHARES = 5


def _missing_shares(token_map: dict, watchlist_symbols: list) -> list:
    return [s for s in watchlist_symbols if _bare_nse_symbol(s) and s not in token_map]


def _keep_token_map(token_map: dict, watchlist_symbols: list) -> tuple:
    """(map to use, complete?). An incomplete load is filled from the previous map and cached only when complete then."""
    token_map = {**(_token_map_cache["value"] or {}), **token_map}
    complete = (len(_missing_shares(token_map, watchlist_symbols)) <= MAX_MISSING_SHARES
                and not any(s in _MCX_SYMBOL_MAP and s not in token_map for s in watchlist_symbols))
    _token_map_cache["value"] = token_map
    _token_map_cache["resolved_at"] = time.time() if complete else 0.0  # 0 = load again on the next pass
    return token_map, complete


async def _stream(ws, reverse_lookup: dict) -> None:
    from neo_api_client.websocket.feed import SFeedIndex, SFeedScrip
    async for first in ws:
        for message in drain_pending(ws, first):  # B-1382
            if isinstance(message, SFeedScrip):
                key = reverse_lookup.get((message.exchange_segment, str(message.instrument_token)))
                if key:
                    note_tick(key, message.exchange_segment, message.last_traded_price,
                              message.trading_symbol, message.instrument_token,
                              last_trade_time=getattr(message, "last_trade_time", None),
                              volume_traded_today=getattr(message, "volume_traded_today", None))
            elif isinstance(message, SFeedIndex):  # B-2295: an index comes by name, not by the token asked for
                key = reverse_lookup.get(("index", str(message.name or "").strip().lower()))
                if key and message.last_traded_price > 0:  # segment "index": an index value is no trade, so never proof of an open market
                    note_tick(key, "index", message.last_traded_price, message.name, message.instrument_token)


async def subscribe_indices(ws, token_map: dict, reverse_lookup: dict) -> None:
    """B-2295 (2026-12-31): NIFTY and BANKNIFTY never had a live price, because Kotak sends index values only on its index subscription.
    A refusal never costs the share prices: it is noted and the shares go on."""
    from neo_api_client.websocket.feed import WsToken
    names = {s: token_map[s] for s in _INDEX_TOKENS if s in token_map}
    for s, (_seg, name) in names.items():
        reverse_lookup[("index", str(name).strip().lower())] = s
    try:
        if names:
            await ws.subscribe_index([WsToken(seg, name) for seg, name in names.values()])
        _feed_status["index_error"] = None
    except Exception as e:  # noqa: BLE001
        _feed_status["index_error"] = f"{type(e).__name__}: {str(e)[:120]}"
        print(f"[KOTAK FEED] index subscription failed (shares unaffected): {_feed_status['index_error']}")


# B-1382: the SDK's feed client queues every parsed tick in an UNBOUNDED asyncio.Queue, and `async for message in ws`
# takes one message per event-loop wake-up while the receiver can enqueue a whole frame of them. With the loop busy
# (seconds of lag in market hours) the queue grew to ~240k SFeedScrip (+~480k DepthLevel) objects and Render
# OOM-restarted every ~20 min (2026-10-27). Consumers now take everything already queued in the same wake-up.
def drain_pending(ws, first) -> list:
    """`first` plus every message already waiting in `ws`'s queue, without awaiting. Never raises."""
    out = [first]
    q = getattr(ws, "_message_queue", None)
    if q is None:
        return out
    try:
        while True:
            out.append(q.get_nowait())
    except asyncio.QueueEmpty:
        pass
    except Exception:
        pass
    return out


def retire_ws(ws) -> None:
    """B-1432: called as a consumer leaves its stream, BEFORE the SDK client closes. The SDK auto-reconnects from its
    own receive task (_handle_disconnect -> connect -> new receive task); if close() lands while that reconnect is
    mid-flight it cancels only the NEW receive task, the old one's resubscribe hits the closed socket and recurses
    into another reconnect, leaving a client nobody consumes whose unbounded queue grows forever. With reconnects
    disabled that path returns at once; run_feed / run_fo_candle_feed reconnect with a fresh client. Never raises."""
    try:
        ws.max_reconnect_attempts = 0
    except Exception:
        pass


def clear_ws_queues(ws) -> None:
    """B-1432: drop any ticks still held by a closed SDK client so nothing referencing it keeps them. Never raises."""
    q = getattr(ws, "_message_queue", None)
    try:
        while q is not None:
            q.get_nowait()
    except Exception:
        pass
    try:
        if isinstance(getattr(ws, "_pending_latest_by_key", None), dict):
            ws._pending_latest_by_key = {}
    except Exception:
        pass


# B-1641 (2026-11-19: OOM restarts 12:07 and 13:03 IST in market hours, peaks 1990/2065 MB of 2048; /memory-breakdown
# 13:22 IST held 149k SFeedScrip + 298k DepthLevel objects). The SDK's tick queue is unbounded (B-1382); when the
# event loop lags the backlog grows until Render kills the process. Cap it: past QUEUE_SOFT_CAP the OLDEST tick is
# dropped (a tick is a price snapshot, the newer one supersedes it; only an already-lagging backlog loses anything).
QUEUE_SOFT_CAP = 20000
queue_stats = {"dropped": 0, "max_seen": 0, "capped_clients": 0}


# B-1642 (2026-11-19 14:50 IST: 1,008,000 ticks dropped in 55 min, one queue pinned at the cap): per-queue stats so a
# lagging live consumer can be told from an orphaned client nobody reads, and an orphan shrinks to ORPHAN_CAP. A queue
# counts as orphaned when no consumer has taken a tick for ORPHAN_IDLE_SECONDS while ticks keep arriving. Any consumer
# get() clears it at once, so a live consumer that was only stalled loses nothing but already-stale ticks.
ORPHAN_IDLE_SECONDS = 120.0
ORPHAN_CAP = 50
_live_queues = weakref.WeakSet()


class _DropOldestQueue(asyncio.Queue):
    """asyncio.Queue whose put_nowait never grows past QUEUE_SOFT_CAP (ORPHAN_CAP once orphaned): it drops the oldest
    item first. Never raises QueueFull (the SDK's receive loop calls put_nowait and would die on it)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        now = time.monotonic()
        self.b1642_created = now
        self.b1642_last_get = now
        self.b1642_dropped = 0
        self.b1642_consumed = 0
        self.b1642_orphaned = False
        try:
            _live_queues.add(self)
        except Exception:
            pass

    def get_nowait(self):
        item = super().get_nowait()
        self.b1642_last_get = time.monotonic()
        self.b1642_consumed += 1
        self.b1642_orphaned = False
        return item

    def put_nowait(self, item):
        try:
            if not self.b1642_orphaned and time.monotonic() - self.b1642_last_get > ORPHAN_IDLE_SECONDS:
                self.b1642_orphaned = True
                queue_stats["orphaned_marked"] = queue_stats.get("orphaned_marked", 0) + 1
                print(f"[live_feed] B-1642 tick queue unread {ORPHAN_IDLE_SECONDS:.0f}s: shrinking to {ORPHAN_CAP}")
            cap = ORPHAN_CAP if self.b1642_orphaned else QUEUE_SOFT_CAP
            while self.qsize() >= cap:
                asyncio.Queue.get_nowait(self)
                self.task_done()
                self.b1642_dropped += 1
                queue_stats["dropped"] += 1
                if queue_stats["dropped"] % 10000 == 1:
                    print(f"[live_feed] B-1641 tick queue at cap {cap}: dropped oldest "
                          f"({queue_stats['dropped']} total)")
        except Exception:
            pass
        super().put_nowait(item)
        try:
            n = self.qsize()
            if n > queue_stats["max_seen"]:
                queue_stats["max_seen"] = n
        except Exception:
            pass


def per_queue_stats() -> list:
    """B-1642: one row per live capped queue: size, dropped, consumed, seconds since a consumer read it, orphaned."""
    now = time.monotonic()
    rows = []
    try:
        for q in list(_live_queues):
            rows.append({"size": q.qsize(), "dropped": q.b1642_dropped, "consumed": q.b1642_consumed,
                         "idle_s": round(now - q.b1642_last_get, 1), "age_s": round(now - q.b1642_created, 1),
                         "orphaned": q.b1642_orphaned})
    except Exception:
        pass
    return rows


def cap_ws_queue(ws) -> None:
    """B-1641: swap the SDK client's unbounded tick queue for a drop-oldest one (before any tick arrives). Never
    raises; a client without the attribute is left as is."""
    try:
        q = getattr(ws, "_message_queue", None)
        if isinstance(q, asyncio.Queue) and not isinstance(q, _DropOldestQueue):
            nq = _DropOldestQueue()
            while True:
                try:
                    nq.put_nowait(q.get_nowait())
                except asyncio.QueueEmpty:
                    break
            ws._message_queue = nq
            queue_stats["capped_clients"] += 1
    except Exception:
        pass


@contextlib.asynccontextmanager
async def retiring(ws):
    """`async with retiring(client.create_websocket()) as ws:` - the SDK client's own context manager plus
    retire_ws on the way out (before close) and clear_ws_queues after close (B-1432)."""
    cap_ws_queue(ws)  # B-1641
    try:
        async with ws:
            try:
                yield ws
            finally:
                retire_ws(ws)
    finally:
        clear_ws_queues(ws)


# B-1512 (2026-11-09, user: "when you receive a live ticker ... assume the market is open"): tick evidence of an
# OPEN market. Kotak sends a snapshot on every subscribe even when the exchange is closed, so a tick arriving is never
# proof by itself. A symbol counts as TRADING when a tick shows a NEW trade versus its previous tick (volume_traded_today
# grew or last_trade_time advanced) AND both ticks' last_trade_time fall on today's IST date (the pre-open equilibrium
# print is the first trade of the day, its baseline is yesterday, so it never counts) AND the trade time is within
# LIVE_LTT_FRESH_SECONDS of the receipt (a reconnect snapshot carrying old prints never counts). A segment is
# live-open when >= LIVE_OPEN_MIN_SYMBOLS of its symbols traded within LIVE_OPEN_WINDOW_SECONDS.
LIVE_OPEN_WINDOW_SECONDS = 120
LIVE_OPEN_MIN_SYMBOLS = 2
LIVE_LTT_FRESH_SECONDS = 300
_NSE_EPOCH_OFFSET = 315513000  # NSE/BSE exchange time counts seconds from 1980-01-01 00:00 IST
_IST = 19800
SEGMENTS = {"nse": ("nse_cm",), "mcx": ("mcx_fo",)}
on_trade_advance = None  # optional hook(segment) set by main.py: wakes the market-open event detector


def _ltt_epoch(v):
    """Unix seconds of an SFeedScrip last_trade_time (unix s, unix ms, or exchange-1980 s), else None."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    if v > 1e11:
        v /= 1000.0
    if v < 1577836800:  # before 2020 as unix -> exchange 1980 epoch
        v += _NSE_EPOCH_OFFSET
    return v


def _ist_date(epoch):
    return time.strftime("%Y-%m-%d", time.gmtime(epoch + _IST))


def segment_of(exchange_segment) -> str | None:
    seg = str(exchange_segment or "").lower()
    for name, segs in SEGMENTS.items():
        if seg in segs:
            return name
    return None


def note_tick(key, exchange_segment, ltp, trading_symbol, instrument_token, last_trade_time=None,
              volume_traded_today=None, now=None):
    """Store one SFeedScrip tick and update its trade-advance evidence. Never raises."""
    now = time.time() if now is None else now
    prev = _live_ticks.get(key) or {}
    ltt = _ltt_epoch(last_trade_time)
    try:
        vol = int(volume_traded_today) if volume_traded_today is not None else None
    except (TypeError, ValueError):
        vol = None
    today = _ist_date(now)
    advanced_at = prev.get("trade_advanced_at_utc")
    p_ltt, p_vol = prev.get("last_trade_epoch"), prev.get("volume_traded_today")
    if prev and ltt and p_ltt and _ist_date(ltt) == today and _ist_date(p_ltt) == today \
            and abs(now - ltt) <= LIVE_LTT_FRESH_SECONDS \
            and ((vol is not None and p_vol is not None and vol > p_vol) or ltt > p_ltt):
        advanced_at = now
    _live_ticks[key] = {
        "ltp": ltp, "trading_symbol": trading_symbol, "instrument_token": str(instrument_token),
        "updated_at_utc": now, "exchange_segment": exchange_segment, "last_trade_epoch": ltt,
        "volume_traded_today": vol, "trade_advanced_at_utc": advanced_at,
    }
    if advanced_at == now and on_trade_advance is not None:
        seg = segment_of(exchange_segment)
        if seg:
            try:
                on_trade_advance(seg)
            except Exception:  # noqa: BLE001
                pass


def market_live_evidence(segment="nse", now=None, ticks=None) -> dict:
    """{"open": bool, "reason": str, "symbols": [...], "count": n} from tick evidence only (see note above)."""
    now = time.time() if now is None else now
    segs = SEGMENTS.get(str(segment).lower(), ())
    ticks = _live_ticks if ticks is None else ticks
    live = []
    for k, t in list(ticks.items()):
        if str(t.get("exchange_segment") or "").lower() not in segs:
            continue
        a = t.get("trade_advanced_at_utc")
        if a and now - a <= LIVE_OPEN_WINDOW_SECONDS:
            live.append(k)
    ok = len(live) >= LIVE_OPEN_MIN_SYMBOLS
    reason = (f"{len(live)} {segment} symbols printed new trades today within {LIVE_OPEN_WINDOW_SECONDS}s"
              if ok else f"only {len(live)} {segment} symbols with a new trade in {LIVE_OPEN_WINDOW_SECONDS}s "
                         f"(need {LIVE_OPEN_MIN_SYMBOLS}; snapshots never count)")
    return {"open": ok, "reason": reason, "symbols": sorted(live)[:10], "count": len(live), "segment": segment}


def get_live_ticks() -> dict:
    """A snapshot copy - callers never get a reference into the live dict
    a background task is still mutating."""
    return dict(_live_ticks)


def get_live_tick(symbol):
    """B-1996: a copy of ONE symbol's tick (None when absent), for single-symbol lookups that used to copy the
    whole dict via get_live_ticks().get(symbol). Same snapshot semantics: the caller never holds a reference into
    the live dict (entries are replaced, never mutated, by the feed; the copy is belt and braces)."""
    t = _live_ticks.get(symbol)
    return dict(t) if isinstance(t, dict) else t


def get_feed_status() -> dict:
    return dict(_feed_status)


# Kotak's own literal, name-based instrument tokens for indices - NOT
# resolved via search_scrip (indices aren't equity rows in the nse_cm
# scrip master). "Nifty 50" is confirmed directly from the new SDK's own
# README example (WsToken("nse_cm", "Nifty 50")); "Nifty Bank" verified
# 2026-09-04 the same way every other Kotak claim this session was -
# against a real API response, not assumed from the naming pattern alone.
# SENSEX deliberately excluded: no equivalent confirmation found for a
# BSE index token, and guessing one risks silently subscribing to nothing
# or the wrong instrument.
_INDEX_TOKENS = {
    "^NSEI": ("nse_cm", "Nifty 50"),
    "^NSEBANK": ("nse_cm", "Nifty Bank"),
}


def _bare_nse_symbol(watchlist_symbol: str) -> str | None:
    """'RELIANCE.NS' -> 'RELIANCE'. None for anything that isn't a plain
    NSE equity ticker (indices, MCX proxies) - those are resolved
    differently or not at all (see resolve_tokens's docstring)."""
    if watchlist_symbol.endswith(".NS"):
        return watchlist_symbol[:-3]
    return None


# Explicit user-confirmed mapping (2026-09-04) - matches
# docs/TRADING_CONSTRAINTS.md's existing "Scope" section:
#   GC=F (COMEX Gold)      -> MCX GOLD
#   SI=F (COMEX Silver)    -> MCX SILVER
#   CL=F (NYMEX WTI Crude) -> MCX CRUDEOIL
# Exact pSymbolName - "gold" alone real-matched 4,287 rows on 2026-09-04
# across GOLD/GOLDM (mini)/GOLDGUINEA/GOLDTEN - different contracts, not
# variants of the same one, confirmed from real search_scrip data.
_MCX_SYMBOL_MAP = {"GC=F": "GOLD", "SI=F": "SILVER", "CL=F": "CRUDEOIL"}


def _resolve_mcx_tokens(client, watchlist_symbols: list) -> dict:
    """One search_scrip(exchange_segment="mcx_fo", symbol="") call for the
    WHOLE segment - confirmed from the SDK's own source that it downloads
    the full scrip-master CSV regardless of the `symbol` filter value (the
    filter is applied client-side, after download), so one unfiltered
    call costs the same as a filtered one and avoids downloading the same
    large CSV three times for three symbols.

    For each of GC=F/SI=F/CL=F, picks the contract via the shared
    nse_fo_chain.pick_mcx_future (B-1269): the EARLIEST lExpiryDate more than
    MCX_ROLL_DAYS from expiry, else the nearest not yet passed - MCX futures have
    many concurrent expiry months per underlying (GOLD alone had 05Feb2027
    and 05Apr2027 contracts live simultaneously, confirmed 2026-09-04);
    the nearest one is the conventional "current" contract a price-action
    proxy should track."""
    wanted = {sym: _MCX_SYMBOL_MAP[sym] for sym in watchlist_symbols if sym in _MCX_SYMBOL_MAP}
    if not wanted:
        return {}
    try:
        with kotak_scrip_lowmem.only_columns("pSymbolName", "pInstType", "lExpiryDate", "pSymbol", "pTrdSymbol"):  # B-2068
            all_mcx = client.search_scrip(exchange_segment="mcx_fo", symbol="")
    except Exception:
        return {}
    if not isinstance(all_mcx, list):
        return {}

    import datetime as _dt
    from nse_fo_chain import pick_mcx_future, _IST
    now_ts = time.time()
    candidates_by_kotak_name = {}
    for row in all_mcx:
        name = row.get("pSymbolName")
        if name not in wanted.values():
            continue
        # Real-money bug found + fixed 2026-09-04: pSymbolName alone isn't
        # enough - options and the odd spot/index admin row ("GOLDPETALCOM",
        # "MCXGOLDEXCOM") share the same pSymbolName as the futures contract
        # and can have a nearer lExpiryDate, so the old code silently picked
        # an OPTION for GC=F/CL=F in production (confirmed from a real
        # /kotak-neo/live-ticks response: GC=F resolved to a PE, CL=F to a
        # CE). pInstType == "FUTCOM" is the real field that isolates the
        # future - verified against a live search_scrip(mcx_fo) response
        # before adding this filter, not guessed.
        if row.get("pInstType") != "FUTCOM":
            continue
        exp = row.get("lExpiryDate")
        if not isinstance(exp, (int, float)) or exp <= now_ts:
            continue  # skip malformed rows and already-expired contracts
        candidates_by_kotak_name.setdefault(name, []).append(
            (_dt.datetime.fromtimestamp(exp, _IST).date(), row))
    # ROLL (B-1269): the SAME shared picker the real-order path (select_nse_future) uses.
    nearest_by_kotak_name = {n: pick_mcx_future(c) for n, c in candidates_by_kotak_name.items()}

    resolved = {}
    for watchlist_sym, kotak_name in wanted.items():
        row = nearest_by_kotak_name.get(kotak_name)
        if row and row.get("pSymbol") is not None:
            resolved[watchlist_sym] = ("mcx_fo", str(row["pSymbol"]))
            exp = row.get("lExpiryDate")
            _feed_status.setdefault("mcx_contracts", {})[watchlist_sym] = {
                "trading_symbol": row.get("pTrdSymbol"),
                "instrument_token": str(row["pSymbol"]),
                "expiry_ist": (_dt.datetime.fromtimestamp(exp, _IST).date().isoformat()
                               if isinstance(exp, (int, float)) else None),
            }
    return resolved


FEED_SILENT_SECONDS = 300  # B-2271: no share printed any tick for this long in market hours
_SHARE_SERIES = ("-EQ", "-BE", "-BZ", "-SM", "-ST")  # ordinary share first, then trade-to-trade and small-company shares


def _series_rank(row) -> int:
    """B-2246: 0 = ordinary share (-EQ); higher = less wanted; a bond, warrant or unknown series comes last."""
    ts = str(row.get("pTrdSymbol") or "").strip().upper()
    return next((i for i, suffix in enumerate(_SHARE_SERIES) if ts.endswith(suffix)), len(_SHARE_SERIES))


def feed_check(prices_expected: bool, now=None) -> dict:
    """B-2246: the shares whose live feed cannot be right: another series than a share (any time), or no price while the
    market is open (prices_expected). B-2271: also the shares that never loaded, and a feed that went silent.
    In-memory read, no Kotak call."""
    now = time.time() if now is None else now
    wrong = {s: "not loaded" for s in _feed_status.get("unresolved_symbols") or [] if s.endswith(".NS")}
    not_loaded, newest = len(wrong), 0.0
    for sym in _feed_status.get("subscribed_symbols") or []:
        if not sym.endswith(".NS"):
            continue
        tick = _live_ticks.get(sym) or {}
        newest = max(newest, float(tick.get("updated_at_utc") or 0))
        ts = str(tick.get("trading_symbol") or "").upper()
        if ts and not ts.endswith(_SHARE_SERIES):
            wrong[sym] = f"wrong series {ts}"
        elif prices_expected and not (tick.get("ltp") or 0) > 0:
            wrong[sym] = "no price"
    age = round(now - newest) if newest else None
    silent = bool(prices_expected and age is not None and age > FEED_SILENT_SECONDS)
    return {"ok": not wrong and not silent, "wrong_count": len(wrong), "not_loaded": not_loaded,
            "last_share_tick_age_s": age, "silent": silent, "resolve_error": _feed_status.get("resolve_error"),
            "index_no_price": [s for s in _INDEX_TOKENS if not now - float((_live_ticks.get(s) or {}).get("updated_at_utc") or 0) <= 300]
            if prices_expected else [], "index_error": _feed_status.get("index_error"),  # B-2295: information, `ok` is about the shares
            "wrong": dict(list(wrong.items())[:20])}


def resolve_tokens(client, watchlist_symbols: list) -> dict:
    """{watchlist_symbol: (exchange_segment, instrument_token)} for every
    symbol this feed can actually resolve a real Kotak instrument for.

    Indices: the literal names in _INDEX_TOKENS above.
    NSE equities ('*.NS'): ONE search_scrip(exchange_segment="nse_cm",
    symbol="") call for the WHOLE segment (not one call per symbol, which
    would re-download the entire scrip master CSV up to ~100 times - slow
    and wasteful), matched locally by EXACT pSymbolName - a substring
    match wrongly matched NIFTYFPI for "nifty" earlier the same day, so
    this uses '==', never .contains()/.str.contains().
    MCX proxies (GC=F/SI=F/CL=F): resolved via _resolve_mcx_tokens() - see
    its own docstring (explicit user-confirmed mapping to the real
    MCX GOLD/SILVER/CRUDEOIL contracts, nearest live expiry).

    Never raises - a segment whose search_scrip call itself fails just
    leaves those symbols unresolved (they show up in _feed_status's
    unresolved_symbols via run_feed's own check, not tracked in here), so
    one Kotak-side hiccup doesn't take down resolution for symbols in
    other segments.
    """
    resolved = {}

    for sym in watchlist_symbols:
        if sym in _INDEX_TOKENS:
            resolved[sym] = _INDEX_TOKENS[sym]

    nse_names = {}
    for sym in watchlist_symbols:
        bare = _bare_nse_symbol(sym)
        if bare:
            nse_names[bare] = sym

    if nse_names:
        _feed_status["resolve_error"] = None
        try:
            with kotak_scrip_lowmem.only_columns("pSymbolName", "pTrdSymbol", "pSymbol"):  # B-2068
                all_nse_cm = client.search_scrip(exchange_segment="nse_cm", symbol="")
            if isinstance(all_nse_cm, list):
                by_name = {}
                for row in all_nse_cm:
                    name = row.get("pSymbolName")
                    # B-2246: the ordinary share (-EQ) wins wherever it stands in the list; a bond of the same company
                    # (MOTHERSON-D1) used to win when Kotak listed it first. Same rank: first hit wins, as before.
                    if name and (name not in by_name or _series_rank(row) < _series_rank(by_name[name])):
                        by_name[name] = row
                for bare_name, watchlist_sym in nse_names.items():
                    row = by_name.get(bare_name)
                    if row and row.get("pSymbol") is not None:
                        resolved[watchlist_sym] = ("nse_cm", str(row["pSymbol"]))
                # Live Render OOM incident (2026-09-16): all_nse_cm/by_name
                # together hold Kotak's ENTIRE nse_cm scrip master (tens
                # of thousands of rows) - needed only for this brief
                # lookup, but without freeing them here they'd stay
                # referenced by this function's own frame all the way
                # through the MCX resolution below, unnecessarily
                # doubling this call's peak memory footprint for no
                # reason (this module's own history already documents
                # two prior Render OOM crashes from this exact download -
                # see _TOKEN_MAP_CACHE_TTL_SECONDS's comment).
                del all_nse_cm, by_name
            else:
                _feed_status["resolve_error"] = f"share list was not a list: {type(all_nse_cm).__name__}"
        except Exception as e:  # left unresolved: run_feed loads the list again (B-2270)
            _feed_status["resolve_error"] = f"{type(e).__name__}: {str(e)[:200]}"

    mcx_wanted = [sym for sym in watchlist_symbols if sym in _MCX_SYMBOL_MAP]
    if mcx_wanted:
        resolved.update(_resolve_mcx_tokens(client, mcx_wanted))

    return resolved


async def _stream_until(ws, reverse_lookup: dict, seconds) -> bool:
    """Stream until the socket ends (True) or, with an incomplete share list, until it is due to be loaded again (False)."""
    try:
        await asyncio.wait_for(_stream(ws, reverse_lookup), timeout=seconds)
    except asyncio.TimeoutError:
        if seconds is None:
            raise
        return False
    return True


async def run_feed(watchlist_symbols: list):
    """The background task main.py's startup event launches. Runs forever
    (until the process itself stops) - login, resolve tokens, connect,
    stream, and on any failure wait (capped exponential backoff - see
    RESTART_BACKOFF_MIN/MAX_SECONDS above) and start the whole sequence
    over. See module docstring for the Render free-tier caveat this
    design accepts rather than hides."""
    backoff = RESTART_BACKOFF_MIN_SECONDS
    reload_wait = RESTART_BACKOFF_MIN_SECONDS  # B-2270
    while True:
        complete = True
        try:
            # asyncio.to_thread (2026-09-16, same live Render restart-loop
            # fix applied to kotak_fo_candle_feed.resolve_fo_universe - see
            # that call site's own comment for the full mechanism). Both
            # calls here are blocking synchronous network I/O: login() is
            # one request, but resolve_tokens() - per this module's own
            # comment above _TOKEN_MAP_CACHE_TTL_SECONDS - downloads and
            # parses Kotak's ENTIRE nse_cm scrip master (tens of thousands
            # of rows) EVERY time this in-memory cache is empty, which is
            # always true right after a fresh process start. Called bare
            # inside this coroutine, on every single restart, that blocks
            # the whole event loop - including uvicorn's own request
            # handling and Render's health check - for however long that
            # download+parse takes, same failure mode as the F&O universe
            # resolve, just on the equity feed instead.
            # asyncio.wait_for (2026-09-16/17, live "both feeds stuck
            # forever" follow-up) - see LOGIN_TIMEOUT_SECONDS's own
            # comment above for why this must be bounded: a hang here
            # ignoring asyncio.to_thread's own lack of a deadline would
            # mean this coroutine (and, once resolve_tokens is reached,
            # the shared lock) never moves forward again.
            client = await asyncio.wait_for(
                asyncio.to_thread(kotak_neo.login), timeout=LOGIN_TIMEOUT_SECONDS,
            )
            cache_age = time.time() - _token_map_cache["resolved_at"]
            if _token_map_cache["value"] is None or cache_age > _TOKEN_MAP_CACHE_TTL_SECONDS:
                # main._heavy_startup_resolve_lock (2026-09-16, live OOM
                # follow-up): to_thread alone fixed the event-loop block
                # but let this resolve run at the SAME TIME as kotak_
                # fo_candle_feed's own heavy resolve_fo_universe() - see
                # that lock's own docstring for why their peak memory
                # usage stacking, rather than being accidentally
                # serialized as before, is the live incident's actual
                # root cause.
                #
                # asyncio.wait_for here too, same reasoning as login()
                # above: the lock has no timeout of its own, so a hang
                # inside it (ignoring resolve_tokens' own lack of a
                # deadline) would starve kotak_fo_candle_feed's own
                # resolve forever, not just this one - a live-observed
                # symptom (both feeds stuck at connected: false).
                import main  # deferred - avoids a circular import at module load time
                async with main._heavy_startup_resolve_lock:
                    token_map = await asyncio.wait_for(
                        asyncio.to_thread(resolve_tokens, client, watchlist_symbols),
                        timeout=RESOLVE_TOKENS_TIMEOUT_SECONDS,
                    )
                token_map, complete = _keep_token_map(token_map, watchlist_symbols)
                if complete:
                    reload_wait = RESTART_BACKOFF_MIN_SECONDS
            else:
                token_map = _token_map_cache["value"]
            _feed_status["subscribed_symbols"] = sorted(token_map.keys())
            _feed_status["unresolved_symbols"] = sorted(
                s for s in watchlist_symbols
                if s not in token_map
                and (s in _INDEX_TOKENS or _bare_nse_symbol(s) or s in _MCX_SYMBOL_MAP)
            )
            if not token_map:
                _feed_status["last_error"] = "No instrument tokens resolved - nothing to subscribe to"
                _feed_status["connected"] = False
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, RESTART_BACKOFF_MAX_SECONDS)
                continue

            # WsToken/SFeedScrip import deferred to inside the function
            # (not module top-level) so a broken/missing kotakneoapi
            # install can't crash the whole app at import time - same
            # reasoning as kotak_neo.py's lazy `import kotak_neo` in
            # main.py's endpoints.
            from neo_api_client.websocket.feed import WsToken

            reverse_lookup = {}  # (exchange_segment, instrument_token) -> watchlist_symbol
            ws_tokens = []
            for watchlist_sym, (seg, tok) in token_map.items():
                if watchlist_sym in _INDEX_TOKENS:
                    continue  # B-2295: subscribe_indices
                ws_tokens.append(WsToken(seg, tok))
                reverse_lookup[(seg, tok)] = watchlist_sym

            async with retiring(client.create_websocket()) as ws:  # B-1432
                await ws.subscribe_scrips(ws_tokens)
                await subscribe_indices(ws, token_map, reverse_lookup)
                _feed_status["connected"] = True
                _feed_status["started_at_utc"] = time.time()
                _feed_status["last_error"] = None
                backoff = RESTART_BACKOFF_MIN_SECONDS  # a real connection succeeded - reset the backoff
                _feed_status["reload_at_utc"] = None if complete else time.time() + reload_wait
                if not await _stream_until(ws, reverse_lookup, None if complete else reload_wait):
                    reload_wait = min(reload_wait * 2, RESTART_BACKOFF_MAX_SECONDS)
                    continue  # B-2270: load the share list again
        except Exception as e:
            _feed_status["connected"] = False
            _feed_status["last_error"] = str(e)

        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, RESTART_BACKOFF_MAX_SECONDS)
