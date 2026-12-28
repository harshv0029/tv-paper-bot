"""
Kotak Neo TradeAPI - auth + read-only account/market data.

Explicit user instruction (2026-09-03): connect a real Kotak Neo account.
This module is deliberately isolated from main.py's trading engine for
order placement - nothing here places, modifies, or cancels any order,
and nothing in main.py's scheduler/entry/exit logic imports or calls
anything here for that purpose. get_scheduler_capital_inr() (main.py)
DOES use limits() here for real position sizing (2026-09-04) - see
docs/TRADING_CONSTRAINTS.md "Kotak Neo connection" for the full phased
plan (Phase 1 auth, Phase 2 account data, Phase 2.5 market-data search;
Phase 3 real order placement remains unbuilt, needs its own go-ahead).

Runs on kotakneoapi==3.0.13 (3.0.1 until 2026-12-26; 2026-09-04, migrated from the legacy
git-installed neo-api-client==2.0.2 - see requirements.txt comment and
docs/TRADING_CONSTRAINTS.md for what changed). Same Python import name
(neo_api_client), same method signatures and error shapes for every
function this module calls - verified against the new SDK's actual
source before migrating, not assumed from its docs.

Credentials are read from env vars (Render's Environment tab), never
committed to the repo, never logged, never returned by any endpoint:
  KOTAK_NEO_CONSUMER_KEY  - the "default application" token from the
                            Kotak Neo app/web -> Invest tab -> Trade API
                            card (confirmed via Kotak's own actively-
                            maintained SDK - consumer_key is the ONLY
                            credential the login flow needs; an older
                            support article mentions a separate
                            "Consumer Secret" via a WSO2 portal - that's
                            a legacy flow, not what this SDK's real,
                            current __init__ accepts).
  KOTAK_NEO_MOBILE_NUMBER - registered mobile number, with country code.
  KOTAK_NEO_UCC           - Unique Client Code (Neo app -> Profile).
  KOTAK_NEO_MPIN          - the account's MPIN.
  KOTAK_NEO_TOTP_SEED     - the TOTP secret from registration (the same
                            seed value an authenticator app is seeded
                            with) - needed so this runs unattended
                            without a human retyping a 6-digit code
                            every 30 seconds.
"""
import datetime as dt
import os
import threading
import time

import pyotp
# SDK 3.0.13 writes its own log file to disk by default; keep it off as it was with 3.0.1.
os.environ.setdefault("NEO_LOG_FILE_ENABLED", "false")
from neo_api_client import NeoAPI

import kotak_scrip_lowmem

kotak_scrip_lowmem.install()  # B-2068: contract searches no longer load the whole contract list

REQUIRED_ENV_VARS = [
    "KOTAK_NEO_CONSUMER_KEY",
    "KOTAK_NEO_MOBILE_NUMBER",
    "KOTAK_NEO_UCC",
    "KOTAK_NEO_MPIN",
    "KOTAK_NEO_TOTP_SEED",
]


def missing_credentials() -> list[str]:
    """Which required env vars aren't set yet - never returns their values,
    just which names are absent, so a caller can report what's missing
    without risking a leak."""
    return [name for name in REQUIRED_ENV_VARS if not os.environ.get(name)]


def _current_totp_code() -> str:
    seed = os.environ["KOTAK_NEO_TOTP_SEED"]
    return pyotp.TOTP(seed).now()


def login():
    """Logs in to the REAL Kotak Neo account (environment='prod') and
    returns an authenticated NeoAPI client. Raises RuntimeError with a
    caller-safe message (no credential values) if anything's missing or
    the login itself fails - never leaves partial credentials in the
    exception text.

    This function is auth-only - it does not place any order. Nothing
    calls it automatically; it's invoked by /kotak-neo/test-login
    (main.py) as a manual, deliberate smoke test."""
    missing = missing_credentials()
    if missing:
        raise RuntimeError(f"Kotak Neo not configured - missing env var(s): {', '.join(missing)}")
    pinned = _pinned_order_client()
    if pinned is not None:
        return pinned

    client = NeoAPI(
        environment="prod",
        access_token=None,
        neo_fin_key=None,
        consumer_key=os.environ["KOTAK_NEO_CONSUMER_KEY"],
    )
    # Both calls return a plain dict either way - success looks like
    # {"data": {...}}, an application-level failure (bad TOTP, wrong MPIN,
    # expired credential) comes back as {"error": [{"message": "..."}]}
    # rather than raising. Surface just the message text (never the full
    # dict - it can echo back the ucc/mobile_number that were sent).
    login_resp = client.totp_login(
        mobile_number=os.environ["KOTAK_NEO_MOBILE_NUMBER"],
        ucc=os.environ["KOTAK_NEO_UCC"],
        totp=_current_totp_code(),
    )
    if isinstance(login_resp, dict) and login_resp.get("error"):
        msg = login_resp["error"][0].get("message", "totp_login failed")
        raise RuntimeError(f"Kotak Neo totp_login failed: {msg}")

    validate_resp = client.totp_validate(mpin=os.environ["KOTAK_NEO_MPIN"])
    if isinstance(validate_resp, dict) and validate_resp.get("error"):
        msg = validate_resp["error"][0].get("message", "totp_validate failed")
        raise RuntimeError(f"Kotak Neo totp_validate failed: {msg}")

    # The SDK's own internal convention (see positions()/holdings()) - a
    # real session only exists once both of these are set.
    if not (client.configuration.edit_token and client.configuration.edit_sid):
        raise RuntimeError("Kotak Neo login did not establish a session (no edit_token/edit_sid)")

    return client


# B-1363 (2026-11-02): at the 09:15 IST open every SL placement did 3-4 full TOTP logins of its own (ensure scan,
# place, verify), ~2-3 s each, so one SL took ~12-14 s and the 5 overnight holdings were not all covered until
# 09:16:29 IST (SUZLON, 28-Oct). The open-protect thread logs in ONCE at 09:14:55 IST and pins that session for a
# short, bounded window, so the placements at 09:15:00 reuse it. Expires on its own; unpin_order_session() clears it.
_pinned_lock = threading.Lock()
_pinned_client = None
_pinned_until = 0.0


def pin_order_session(client, seconds: float) -> None:
    global _pinned_client, _pinned_until
    with _pinned_lock:
        _pinned_client, _pinned_until = client, time.time() + max(0.0, float(seconds))


def unpin_order_session() -> None:
    global _pinned_client, _pinned_until
    with _pinned_lock:
        _pinned_client, _pinned_until = None, 0.0


def _pinned_order_client():
    with _pinned_lock:
        if _pinned_client is not None and time.time() < _pinned_until:
            return _pinned_client
        return None


# B-1306 (2026-10-21): every Kotak call did a full TOTP login of its own, no
# reuse and no serialisation. At the 09:15 open the protect pass runs every
# tick and each position needs several calls, so dozens of simultaneous
# logins piled up (Kotak throttles repeated TOTP codes), tied up every
# worker thread and left even pure-SQLite endpoints hanging. One shared
# session, re-used for a short TTL and logged in under a lock, fixes that.
_SESSION_TTL_SECONDS = 600
_session_lock = threading.Lock()
_session_client = None
_session_at = 0.0


def invalidate_session():
    global _session_client
    with _session_lock:
        _session_client = None


def shared_login():
    """READ-ONLY paths only (order placement keeps login()'s fresh session).
    Authenticated NeoAPI client, shared for _SESSION_TTL_SECONDS. A
    failed login is never cached; call invalidate_session() after an auth
    error to force a fresh one."""
    global _session_client, _session_at
    with _session_lock:
        if _session_client is not None and time.time() - _session_at < _SESSION_TTL_SECONDS:
            return _session_client
        client = login()
        _session_client, _session_at = client, time.time()
        return client


# --- Phase 2: read-only account data (2026-09-03) ---------------------------
# Explicit user instruction: "do phase 2" - read-only market/account data,
# still no order placement. Each function below logs in fresh (no session
# caching yet - these are low-frequency diagnostic calls, not a hot path)
# and returns whatever dict/list the SDK itself returns. Callers in main.py
# are responsible for gating access (see KOTAK_NEO_API_TOKEN) - this module
# stays agnostic of HTTP/auth concerns, same as login().


def holdings():
    """Current portfolio holdings for the real account. Read-only - places
    no order. Returns the SDK's own response shape unmodified."""
    return shared_login().holdings()


def positions():
    """Current open positions for the real account. Read-only - places no
    order. Returns the SDK's own response shape unmodified."""
    return shared_login().positions()


def limits():
    """Available margin/funds across all segments for the real account.
    Read-only - places no order. Returns the SDK's own response shape
    unmodified."""
    return shared_login().limits()


def order_report(order_id: str | None = None):
    """The real account's order book (or a single order, if order_id is
    given) - the ONLY place a REJECTED order's actual reason text lives
    (2026-09-08, added to diagnose real SL-M sell orders coming back
    REJECTED with no reason ever surfaced by this codebase before now -
    place_real_stop_loss's own "ok"/nOrdNo check only ever saw order
    ACCEPTANCE, never final fill/reject status). Read-only - places no
    order. Returns the SDK's own response shape unmodified; field names
    for the rejection reason are NOT independently confirmed yet (Kotak's
    own docs are the source, not a verified live response) - read the raw
    response via GET /kotak-neo/order-report first rather than assuming a
    key name."""
    return shared_login().order_report(order_id=order_id)


def trade_report():
    """The real account's trade book (executed fills) - the only source of
    realised real-money P&L (B-59, 2026-10-06). Read-only - places no
    order. Returns the SDK's own response shape unmodified; field names
    are NOT assumed - inspect via the audit workflow's key listing first."""
    return shared_login().trade_report()  # SDK 3.0.1 signature takes no arguments (verified by inspect)


# Live Render OOM/slowness incident (2026-09-16):
# kotak_fo_candle_feed.resolve_fo_universe() calls search_scrip (via
# nse_fo_chain._fo_rows, the shared choke point every contract-
# resolution function in that module funnels through) roughly 645
# times in a single pass (210 stocks x 3 + 3 indices x 5, per that
# function's own capacity-math comment). Every one of those calls used
# to go through this function's own bare login() - a REAL TOTP login,
# per this module's own "Phase 2... no session caching yet" comment
# above holdings() - meaning ~645 brand-new authenticated NeoAPI client
# objects (each with its own HTTP session/connection state) created and
# discarded in one resolution pass. That's real, previously
# unrecognized resource churn - a major contributor to both this
# resolution's own slowness and the app's live OOM crashes, on top of
# the ~645 sequential TOTP round trips this also used to cost.
#
# Cached here (search_scrip only - login() itself is UNCHANGED and
# stays fresh-every-call for every other caller, notably real-order
# placement in kotak_real_orders.py/kotak_real_fo_orders.py, which
# deliberately wants a fresh session each time) with a short TTL -
# session tokens last far longer than this (kotak_live_feed.py's own
# token-map cache uses 24h for the SAME underlying session concept).
# Safe specifically because search_scrip is READ-ONLY contract/market
# search: reusing the session changes nothing about the data itself -
# every search_scrip call through the cached client still hits Kotak's
# live API fresh - only how often a NEW client object gets created.
_SEARCH_SCRIP_CLIENT_CACHE_TTL_SECONDS = 5 * 60  # 5 min
_search_scrip_client_cache = {"value": None, "resolved_at": 0.0}


# B-2224: Kotak's NSE F&O file counts expiry seconds from 1980, not 1970. SDK 3.0.1 corrected for that; 3.0.13 no longer
# does, so 29-Dec-2026 came back as 29Dec2016 and every NSE index and stock contract looked expired (28-Dec-2026).
_EPOCH_1980_DAYS = 3652
_EXPIRY_TOO_OLD_DAYS = 5 * 365  # only a date years in the past is moved, so an SDK that corrects it again is left alone


def _fix_nse_fo_expiry(result, today=None):
    """Kotak's F&O search rows with pExpiryDate (DDMonYYYY) on the real calendar. Anything else is returned untouched."""
    if not isinstance(result, list):
        return result
    today = today or (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).date()
    fixed = {}
    for row in result:
        raw = row.get("pExpiryDate") if isinstance(row, dict) else None
        if not isinstance(raw, str):
            continue
        if raw not in fixed:
            try:
                d = dt.datetime.strptime(raw, "%d%b%Y").date()
            except ValueError:
                fixed[raw] = raw
                continue
            old = (today - d).days > _EXPIRY_TOO_OLD_DAYS
            fixed[raw] = (d + dt.timedelta(days=_EPOCH_1980_DAYS)).strftime("%d%b%Y") if old else raw
        row["pExpiryDate"] = fixed[raw]
    return result


def search_scrip(exchange_segment, symbol="", expiry=None, option_type=None, strike_price=None):
    """Searches Kotak's live scrip master for contracts matching the given
    filters (e.g. exchange_segment="nse_fo", symbol="nifty",
    option_type="ce,pe" for an options chain). Read-only - no order placed.

    Deliberately NOT wrapped into a higher-level "ATM strike chain"
    function yet: the SDK's own source (scrip_search.py) confirms this
    returns whatever columns Kotak's live scrip-master CSV has (including
    'dStrikePrice;' and 'pOptionType', confirmed from the SDK's own filter
    logic) but does not document the column that names the instrument
    token quotes() needs - guessing that column name risks silently
    matching the wrong contract, which matters a lot more for financial
    data than most bugs. Call this directly (via
    GET /kotak-neo/search-scrip) to see the real column names first, then
    build the ATM-chain-with-live-quotes function on confirmed data rather
    than a guess.

    Uses a short-TTL cached login session (see
    _search_scrip_client_cache above) rather than login()'s own always-
    fresh default - see that cache's own comment for why this is safe
    here specifically."""
    now = time.time()
    if (
        _search_scrip_client_cache["value"] is None
        or now - _search_scrip_client_cache["resolved_at"] > _SEARCH_SCRIP_CLIENT_CACHE_TTL_SECONDS
    ):
        _search_scrip_client_cache["value"] = login()
        _search_scrip_client_cache["resolved_at"] = now
    try:
        result = _search_scrip_client_cache["value"].search_scrip(
            exchange_segment=exchange_segment, symbol=symbol, expiry=expiry,
            option_type=option_type, strike_price=strike_price,
        )
        return _fix_nse_fo_expiry(result) if exchange_segment == "nse_fo" else result
    except Exception:
        # A stale/invalid cached session could surface here - clear it
        # so the NEXT call gets a fresh login instead of repeating the
        # same failure for the rest of the TTL window, then re-raise so
        # this call's own caller sees the failure exactly as before
        # (every existing caller already treats a search_scrip
        # exception as non-fatal for the one leg/lookup it was for).
        _search_scrip_client_cache["value"] = None
        raise


def scrip_master(exchange_segment="nse_cm"):
    """Points at Kotak's own live scrip master for a whole exchange segment
    (default "nse_cm" - NSE cash/equity market) - the real, always-current
    list of every tradable instrument on that segment, straight from
    Kotak's infrastructure. Read-only - no order placed.

    Explicit user instruction (2026-09-05): "can't you source it from
    kotak neo" - after NSE's own official list turned out unreachable both
    from GitHub Actions (Akamai bot-protection blocks its IPs, confirmed
    2026-09-03 and again today) and from this project's own sandbox
    (network egress policy blocks nseindia.com's domains outright). Kotak's
    scrip-master endpoint is a different host entirely, sidesteps both.

    Per the SDK's own docstring, this needs only consumer_key (not a full
    TOTP session) - reuses login() anyway for simplicity/consistency with
    every other function in this module; the extra TOTP round trip costs
    nothing on an occasional (weekly) refresh, not a hot path.

    Returns a single URL string pointing at the real CSV file for that
    segment (confirmed from the SDK's own source, services/scrip_master.py)
    - the actual file still needs a follow-up plain GET, same "verify the
    real shape before parsing it" discipline as search_scrip below."""
    return login().scrip_master(exchange_segment=exchange_segment)


def quotes(instrument_tokens, quote_type="ltp"):
    """Live quote(s) for the given instruments. Read-only - no order
    placed. instrument_tokens: list of {"instrument_token": str,
    "exchange_segment": str} dicts.

    Used 2026-09-04 as the verification tool for index instrument tokens
    (e.g. is "Nifty Bank" a real, resolvable token for nse_cm) - indices
    aren't rows in the scrip master search_scrip() reads, so search_scrip
    can't confirm or deny an index token name; only an actual quotes()
    call against it can. Never guess an index token name into
    kotak_live_feed.py's _INDEX_TOKENS without confirming it here first,
    same discipline as every other Kotak field-name claim this session."""
    return shared_login().quotes(instrument_tokens=instrument_tokens, quote_type=quote_type)


def margin_required(exchange_segment, instrument_token, transaction_type, quantity,
                     order_type="MKT", product="NRML", price="0", trigger_price=None):
    """Computes the margin a hypothetical order would need - NEVER places
    an order, read-only against the real account (confirmed from the
    SDK's own source, neo_api.py:margin_required - it calls a dedicated
    margin-calculation endpoint, not place_order). Used 2026-09-07 as the
    real, non-destructive way to verify segment tradeability (F&O/
    currency/commodity) instead of guessing from a scrip-master field
    whose exact meaning wasn't independently confirmed - if the account
    genuinely isn't permitted for a segment, this call is expected to
    fail distinctly (same as search_scrip did for cde_fo: "Exchange
    Segment is not available"), while a permitted segment returns real
    margin figures.

    order_type: exact match only - 'L' (limit), 'MKT' (market), 'SL'
    (stop-loss limit), 'SL-M' (stop-loss market) - confirmed from the
    SDK's own margin_required signature, the same real order types
    place_order itself accepts (relevant for building a real resting
    stop-loss order later, not just this margin check).
    product: exact match only - 'CNC', 'NRML', 'MIS', 'MTF'."""
    return login().margin_required(
        exchange_segment=exchange_segment, price=price, order_type=order_type,
        product=product, quantity=str(quantity), instrument_token=str(instrument_token),
        transaction_type=transaction_type, trigger_price=trigger_price,
    )
