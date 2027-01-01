"""
Real F&O contract resolution via Kotak's own live scrip master - NSE
index options AND MCX commodity options.

Explicit user instruction (2026-09-07): "build it right now" (real F&O
order placement) + "also mcx" - this module is the contract-resolution
half of that. No synthesis, no yfinance: NSE index/MCX commodity options
aren't on yfinance's free chain at all (options_pricing.py's
select_option_contract only ever worked for US underliers, which
WATCHLIST stopped trading 2026-09-03 - see its own comment there). Every
strike/expiry/lot-size/instrument-token this module returns comes
straight from Kotak's live search_scrip(...) response, confirmed
field-by-field against real dumps taken 2026-09-07 (NIFTY futures+options,
GOLD/GOLDM/SILVERM/CRUDEOILM) before this was written.

CRITICAL, confirmed live 2026-09-07: kotak_neo.search_scrip's `symbol`
filter is a SUBSTRING match against Kotak's OWN live scrip master, not an
exact one - searching "nifty" real-matched "NIFTYFPI" rows (a wildly
different, low-liquidity contract, lot size 1100) instead of/alongside
genuine NIFTY rows; same failure mode kotak_neo.py's own module docstring
already flagged for MCX ("gold" matching GOLD/GOLDM/GOLDGUINEA/GOLDTEN).
Every function here re-filters the response for an EXACT pSymbolName
match (case-insensitive) before using anything from it - never trust the
substring match alone.

MCX real-money finding (2026-09-07, live dumps): the FULL-size commodity
contract (pSymbolName "GOLD"/"SILVER"/"CRUDEOIL" - same names
kotak_live_feed.py's own already-verified _MCX_SYMBOL_MAP uses for price-
proxy futures) lists FUTURES ONLY in a live dump - no options chain. Only
the MINI contract (pSymbolName "GOLDM"/"SILVERM"/"CRUDEOILM") actually
lists options (real CE/PE rows confirmed live for all three). _UNDERLYING_TO_SEGMENT
below covers both names per commodity - futures resolution against the
full-size name, options resolution against the mini name - a caller
never guesses which to use, select_nse_future/select_nse_option_contract
each take whatever underlying string is actually relevant to what
they're resolving.

quotes()'s response shape IS confirmed (2026-09-07, live GET
/kotak-neo/quotes against the real NIFTY future): a LIST of dicts, e.g.
[{"exchange_token": "68407", "display_symbol": "NIFTY26SEPFUT",
"exchange": "nse_fo", "ltp": "23866.1000"}] - see _extract_ltp's own
comment. search_scrip's real shape (also confirmed the same day, after
an actual live bug - see _fo_rows) is a plain LIST too, not the
{"total_matched","showing"} shape that only exists in main.py's own
/kotak-neo/search-scrip diagnostic wrapper.
"""
import datetime as dt
import re
import sys
import time

import kotak_neo
import kotak_scrip_lowmem

# Exact Kotak pSymbolName -> its exchange_segment - confirmed live
# 2026-09-07 for every entry here (see this module's docstring). Index
# options (NIFTY/BANKNIFTY) share one name for futures+options; MCX
# commodities use TWO different names (full-size for futures, mini for
# options - see docstring) so both appear here as separate keys.
#
# SENSEX added 2026-09-16 (explicit user request), confirmed live the
# same day via GET /kotak-neo/search-scrip against exchange_segment=
# bse_fo: real IF (future, lot_size=20) and IO (option, real CE/PE rows,
# lot_size=20, 100-point strike spacing, e.g. 67000/67100/67200...)
# contracts exist under the EXACT pSymbolName "SENSEX". A separate,
# genuinely distinct BSE index "SENSEX50" (lot_size=75, ~23000-strike
# range) is ALSO real and ALSO live on bse_fo and substring-matches
# "sensex" - NOT added here, out of scope of what was asked; _fo_rows's
# existing exact-pSymbolName filter already excludes it correctly, same
# discipline as the NIFTY/NIFTYFPI and MCX GOLD/GOLDM cases above.
_UNDERLYING_TO_SEGMENT = {
    "NIFTY": "nse_fo", "BANKNIFTY": "nse_fo",
    "FINNIFTY": "nse_fo", "MIDCPNIFTY": "nse_fo",
    "NIFTYNXT50": "nse_fo",  # B-1712: View 6 chain via Kotak (pSymbolName NIFTYNXT50 confirmed live 2026-11-25)
    "SENSEX": "bse_fo",
    "BANKEX": "bse_fo",  # B-1955: BSE bank index options (fails safe: no exact pSymbolName rows -> no contract)
    "GOLD": "mcx_fo", "GOLDM": "mcx_fo",
    "SILVER": "mcx_fo", "SILVERM": "mcx_fo",
    "CRUDEOIL": "mcx_fo", "CRUDEOILM": "mcx_fo",
    "NATURALGAS": "mcx_fo", "NATGASMINI": "mcx_fo",  # probe 2026-10-10: lots 1250 / 250
}

# Single-stock F&O (2026-09-16, explicit user request: "Update this to
# all tickers Not just equity" -> "Expand F&O trading to single-stock
# options too"). Confirmed live the same day via GET /kotak-neo/
# search-scrip against exchange_segment=nse_fo, option_type=FUT, no
# symbol filter (downloads the whole nse_fo futures universe in one
# call - same "one unfiltered call costs the same as a filtered one"
# reasoning kotak_live_feed.py's _resolve_mcx_tokens already documents):
# every pInstType=="FUTSTK" row's pSymbolName is EXACTLY the bare NSE
# equity ticker (e.g. "RELIANCE"), same convention kotak_live_feed.py's
# own _bare_nse_symbol already assumes for the cash-market side. 210
# distinct FUTSTK names found live that day - this is that exact
# confirmed list, not a guessed/scraped "F&O eligible stocks" list from
# anywhere else, since NSE's F&O-eligible set changes periodically and
# only Kotak's own live scrip master is this module's source of truth.
#
# CRITICAL, distinct from every other underlying in this module:
# confirmed live the same day that single-stock F&O in India is
# PHYSICALLY settled (pSettlementType="Physical" on a real RELIANCE
# contract), not cash-settled like every index/commodity underlying
# above. kotak_real_fo_orders.py's own docstring ("premium paid is the
# entire risk, capped and known upfront") is true for index options and
# FALSE for single-stock ones left open past expiry - a bought call/put
# on any of these 210 names that isn't closed before expiry can result
# in a REAL obligation to buy/sell the underlying shares (500+ per lot,
# lot-size dependent), not a cash settlement. Any code that places real
# orders against this list MUST force-close the position before expiry;
# this module only resolves contracts, it never places or manages a
# position, so that safety rule belongs wherever real orders eventually
# get wired up, not here - flagging it at the point of definition so it
# can't be missed later.
STOCK_FO_UNDERLYINGS = (
    "360ONE", "ABB", "ABCAPITAL", "ADANIENSOL", "ADANIENT", "ADANIGREEN", "ADANIPORTS",
    "ADANIPOWER", "ALKEM", "AMBER", "AMBUJACEM", "ANGELONE", "APLAPOLLO", "APOLLOHOSP",
    "ASHOKLEY", "ASIANPAINT", "ASTRAL", "ATHERENERG", "AUBANK", "AUROPHARMA", "AXISBANK",
    "BAJAJ-AUTO", "BAJAJFINSV", "BAJAJHLDNG", "BAJFINANCE", "BANDHANBNK", "BANKBARODA",
    "BANKINDIA", "BDL", "BEL", "BHARATFORG", "BHARTIARTL", "BHEL", "BIOCON", "BLUESTARCO",
    "BOSCHLTD", "BPCL", "BRITANNIA", "BSE", "CAMS", "CANBK", "CDSL", "CGPOWER", "CHOLAFIN",
    "CIPLA", "COALINDIA", "COCHINSHIP", "COFORGE", "COLPAL", "CONCOR", "CROMPTON",
    "CUMMINSIND", "DABUR", "DELHIVERY", "DIVISLAB", "DIXON", "DLF", "DMART", "DRREDDY",
    "EICHERMOT", "ETERNAL", "FEDERALBNK", "FORCEMOT", "FORTIS", "GAIL", "GLENMARK",
    "GMRAIRPORT", "GODFRYPHLP", "GODREJCP", "GODREJPROP", "GRASIM", "GVT&D", "HAL", "HAVELLS",
    "HCLTECH", "HDFCAMC", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO", "HINDALCO", "HINDPETRO",
    "HINDUNILVR", "HINDZINC", "HYUNDAI", "ICICIBANK", "ICICIGI", "ICICILIFE", "IDEA",
    "IDFCFIRSTB", "IEX", "INDHOTEL", "INDIANB", "INDIGO", "INDUSINDBK", "INDUSTOWER", "INFY",
    "INOXWIND", "IOC", "IREDA", "IRFC", "ITC", "JINDALSTEL", "JIOFIN", "JSWENERGY", "JSWSTEEL",
    "JUBLFOOD", "KALYANKJIL", "KAYNES", "KEI", "KFINTECH", "KOTAKBANK", "KPITTECH",
    "LAURUSLABS", "LICHSGFIN", "LICI", "LODHA", "LT", "LTF", "LTM", "LUPIN", "M&M", "MAHABANK",
    "MANAPPURAM", "MANKIND", "MARICO", "MARUTI", "MAXHEALTH", "MAZDOCK", "MCX", "MFSL",
    "MOTHERSON", "MOTILALOFS", "MPHASIS", "MUTHOOTFIN", "NAM-INDIA", "NATIONALUM", "NAUKRI",
    "NBCC", "NESTLEIND", "NHPC", "NMDC", "NTPC", "NYKAA", "OBEROIRLTY", "OFSS", "OIL", "ONGC",
    "PAGEIND", "PATANJALI", "PAYTM", "PERSISTENT", "PETRONET", "PFC", "PGEL", "PHOENIXLTD",
    "PIDILITIND", "PIIND", "PNB", "PNBHOUSING", "POLICYBZR", "POLYCAB", "POWERGRID",
    "POWERINDIA", "PREMIERENE", "PRESTIGE", "RADICO", "RBLBANK", "RECLTD", "RELIANCE", "RVNL",
    "SAGILITY", "SAIL", "SBICARD", "SBILIFE", "SBIN", "SHREECEM", "SHRIRAMFIN", "SIEMENS",
    "SOLARINDS", "SONACOMS", "SRF", "SUNPHARMA", "SUPREMEIND", "SUZLON", "SWIGGY",
    "TATACONSUM", "TATAELXSI", "TATAPOWER", "TATASTEEL", "TCS", "TECHM", "TIINDIA", "TITAN",
    "TMPV", "TORNTPHARM", "TRENT", "TVSMOTOR", "ULTRACEMCO", "UNIONBANK", "UNITDSPR",
    "UNOMINDA", "UPL", "VBL", "VEDL", "VMM", "VOLTAS", "WAAREEENER", "WIPRO", "YESBANK",
    "ZYDUSLIFE",
)
_UNDERLYING_TO_SEGMENT.update({name: "nse_fo" for name in STOCK_FO_UNDERLYINGS})

# Physical-settlement force-close safety rule (2026-09-16, explicit user
# instruction after the physical-settlement risk finding: "do it").
# Confirmed live the same day: RELIANCE's OWN FUTSTK row (the future, not
# just an option) also carries pSettlementType="Physical" - the risk
# applies to single-stock FUTURES too, not options alone, so this checks
# any position in a STOCK_FO_UNDERLYINGS name, option or future.
#
# 2 trading days chosen as a deliberately conservative buffer (Kotak's
# own physical-settlement mechanics - assignment cutoffs, margin calls on
# an ITM position approaching expiry - haven't been live-verified in this
# codebase; 2 days gives real margin for a scheduler tick to actually
# catch and close the position before anything irreversible, rather than
# cutting it exactly at expiry day itself).
#
# NOT YET WIRED to any caller: no F&O position-management/exit loop
# exists yet for the ATM-banded candle-feed strategy engine (still being
# built) - this is the pure, tested rule ready for that engine to call
# once it exists. See kotak_real_fo_orders.py's own module docstring for
# why its "premium paid is the entire risk" safety premise needs this
# function's help to stay true for these 210 underlyings.
PHYSICAL_SETTLEMENT_FORCE_CLOSE_DAYS_BEFORE_EXPIRY = 2


def is_physically_settled(underlying: str) -> bool:
    """True if `underlying` is one of the 210 confirmed single-stock F&O
    names (settles by physical delivery, not cash) - i.e. it's in
    STOCK_FO_UNDERLYINGS. Every index/commodity underlying this module
    resolves (NIFTY/BANKNIFTY/SENSEX/GOLD/GOLDM/SILVER/SILVERM/
    CRUDEOIL/CRUDEOILM) is cash-settled and always returns False here."""
    return underlying in STOCK_FO_UNDERLYINGS


def must_force_close_before_expiry(underlying: str, expiry: str, as_of: dt.date | None = None) -> bool:
    """True if a position (option OR future) in `underlying` expiring on
    `expiry` (YYYY-MM-DD) must be closed NOW to avoid reaching physical
    settlement - i.e. `as_of` (defaults to today) is within
    PHYSICAL_SETTLEMENT_FORCE_CLOSE_DAYS_BEFORE_EXPIRY days of `expiry`.
    Always False for a cash-settled underlying
    (is_physically_settled(underlying) is False) - a pure no-op for
    every index/commodity underlying this module resolves, so it's safe
    to call unconditionally on any position without first checking which
    kind of underlying it is."""
    if not is_physically_settled(underlying):
        return False
    expiry_date = _parse_iso_date(expiry)
    today = as_of or _ist_date()
    return (expiry_date - today).days <= PHYSICAL_SETTLEMENT_FORCE_CLOSE_DAYS_BEFORE_EXPIRY


def _parse_iso_date(iso_date: str) -> dt.date:
    return dt.datetime.strptime(iso_date, "%Y-%m-%d").date()


OPTIONS_MIN_DTE = 1
# Contract ROLL (B-1269, 2026-10-14): an MCX future within this many calendar days of expiry
# is skipped for NEW scans/entries and the next expiry is used (CRUDEOIL/CRUDEOILM expire
# 15 Oct 2026). A constant, not an env switch. An OPEN position keeps its own stored contract.
MCX_ROLL_DAYS = 2
_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def ist_today() -> dt.date:
    """Today's date in IST (Render runs UTC, whose date lags IST until 05:30 IST)."""
    return dt.datetime.now(_IST).date()


def pick_mcx_future(candidates, today=None):
    """THE single MCX futures contract picker (B-1269), shared by the live price-feed
    scan (kotak_live_feed._resolve_mcx_tokens) and every real/paper entry resolver
    (select_nse_future), so the scan and the order path never disagree.

    `candidates`: iterable of (expiry_date: dt.date, row) for ONE underlying's FUTCOM
    contracts. Expired contracts (expiry before `today`, IST) are dropped. Returns the
    nearest contract more than MCX_ROLL_DAYS calendar days from expiry; if none exists,
    the nearest non-expired one (never nothing when a live contract exists). None if
    no candidate is live. For NEW scans/entries only: an open position keeps the
    trading symbol stored on its own row and is never re-resolved through this."""
    today = today or ist_today()
    live = [(exp, row) for exp, row in candidates if (exp - today).days >= 0]
    if not live:
        return None
    rolled = [t for t in live if (t[0] - today).days > MCX_ROLL_DAYS]
    return min(rolled or live, key=lambda t: t[0])[1]
OPTIONS_MAX_DTE = 10  # same near-week window options_pricing.py already uses for US chains


def _parse_expiry(p_expiry_date: str) -> dt.date:
    # "27Oct2026" - confirmed real format from the live 2026-09-07 dumps.
    return dt.datetime.strptime(p_expiry_date, "%d%b%Y").date()


def _to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# B-1362 (2026-10-24): the SDK's search_scrip re-parses the whole segment scrip master with pd.read_csv on every call
# (only the CSV bytes are cached). The F&O snapshot made ~20 such calls in a row, and the parse holds the GIL, so
# the event loop froze ~18 s each time on Render's small CPU (/health watchdog stacks). Contract lists do not
# change intraday, so the exact-match rows are kept for 30 min within one IST date; errors are never cached.
# B-1447 (2026-11-03): 30 min -> whole IST date. Each refresh re-ran the SDK's full scrip-master parse, and the
# /health watchdog showed RSS alarms (75-84% of 2 GB) at every ~15-30 min snapshot. The IST-date check below still
# drops every entry at midnight IST, so a new day's listings are always picked up.
_FO_ROWS_CACHE_TTL_SECONDS = 24 * 60 * 60
_fo_rows_cache: dict = {}


def _ist_date() -> dt.date:
    """Today's IST date. B-2000 (2026-12-15): every DTE / expiry / force-close date in this module uses this, never
    dt.date.today() (the server's UTC date, a day behind between 00:00 and 05:30 IST)."""
    return (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).date()


# B-2068 (2026-12-28): a scrip-master row is a dict of about 70 columns (6 to 7 KB); every F&O stock's CE and PE rows stay in
# _fo_rows_cache for the day, some hundred MB in total that no memory report showed. Only these columns are ever read.
_FO_ROW_KEYS = ("pSymbolName", "pTrdSymbol", "pSymbol", "pInstType", "pOptionType", "pExpiryDate", "lExpiryDate",
                "dStrikePrice;", "lLotSize", "dTickSize", "lPrecision", "pExchSeg")


def _slim_fo_row(row: dict) -> dict:
    return {k: (sys.intern(v) if type(v := row[k]) is str else v) for k in _FO_ROW_KEYS if k in row}


def _fo_rows(underlying: str, option_type: str | None = None):
    key = (underlying.upper(), option_type)
    hit = _fo_rows_cache.get(key)
    if hit and hit[0] == _ist_date() and time.time() - hit[1] < _FO_ROWS_CACHE_TTL_SECONDS:
        return list(hit[2]), None
    rows, err = _fo_rows_uncached(underlying, option_type)
    if rows and err is None:
        _fo_rows_cache[key] = (_ist_date(), time.time(), list(rows))
        _KOTAK_NO_FO.pop(key[0], None)
    elif err and "no data found" in str(err).lower() and key[0] in STOCK_FO_UNDERLYINGS:
        _KOTAK_NO_FO[key[0]] = _ist_date()  # B-2002: Kotak's nse_fo master has no contracts for this name today
    return rows, err


# B-2002 (2026-12-14, IREDA): STOCK_FO_UNDERLYINGS is a static list; a name can be on it while Kotak's nse_fo master
# has no contracts (IREDA: search_scrip "No data found", IRFC fine). Kotak's own answer is remembered for the IST day
# (no scrip-master CSV download: zero extra Render egress, no memory spike), so later triggers on that name log
# skipped_not_fo_stock instead of a fresh skipped_no_contract search each time.
_KOTAK_NO_FO: dict = {}


def kotak_has_no_fo(underlying: str) -> bool:
    """True when Kotak's nse_fo search returned "No data found" for this stock underlying earlier today (IST)."""
    return _KOTAK_NO_FO.get(str(underlying or "").upper()) == _ist_date()


def _fo_rows_uncached(underlying: str, option_type: str | None = None):
    fo_symbol = underlying.upper()
    segment = _UNDERLYING_TO_SEGMENT.get(fo_symbol)
    if segment is None:
        return [], f"no_segment_mapping_for:{underlying}"
    try:
        with kotak_scrip_lowmem.only_columns(*_FO_ROW_KEYS):  # B-2068
            resp = kotak_neo.search_scrip(
                exchange_segment=segment, symbol=fo_symbol.lower(), option_type=option_type,
            )
    except Exception as e:
        return [], f"search_scrip_error:{e}"
    # REAL, CONFIRMED response shape (2026-09-07, found live - a genuine bug
    # in an earlier version of this function, not a Kotak API limitation):
    # kotak_neo.search_scrip returns the SDK's raw result UNMODIFIED - a
    # plain LIST of scrip dicts on success (confirmed from main.py's own
    # /kotak-neo/search-scrip endpoint: `if isinstance(result, list): ...` -
    # the "total_matched"/"showing" shape only exists in THAT diagnostic
    # endpoint's own wrapper, built by slicing the real list to `limit`;
    # it is NOT what search_scrip itself returns). A dict response means
    # an error (e.g. {"error": [...]} for bad TOTP, or the SDK's own
    # {"Error": e, "message": "Exchange Segment is not available"}) - see
    # kotak_neo.py's search_scrip docstring. The earlier version of this
    # function looked for a "showing" key that never existed on the real
    # list response, so _fo_rows always silently returned zero rows -
    # caught live 2026-09-07 by comparing this function's own failure
    # against a direct GET /kotak-neo/search-scrip call that DID find the
    # real NIFTY future rows.
    if isinstance(resp, list):
        rows = resp
    elif isinstance(resp, dict):
        err = resp.get("error") or resp.get("Error") or resp.get("message")
        return [], f"search_scrip_error_response:{err}"
    else:
        return [], f"unexpected_search_scrip_response_type:{type(resp).__name__}"
    exact = [_slim_fo_row(r) for r in rows if str(r.get("pSymbolName", "")).strip().upper() == fo_symbol]
    if not exact:
        return [], f"no_exact_pSymbolName_match_for:{fo_symbol}"
    return exact, None


def select_nse_future(underlying: str, not_before: str | None = None):
    """`not_before` (B-2367, NSE only): the nearest contract that expires on or after this day (YYYY-MM-DD).
    Nearest-expiry future contract for `underlying`. Returns
    (contract_dict, None) or (None, reason_str) - never invents a
    contract. contract_dict: {underlying, kotak_trading_symbol,
    instrument_token, exchange_segment, lot_size, expiry (YYYY-MM-DD), dte}.

    Not wired to any automatic real entry in main.py - see
    kotak_real_fo_orders.py's module docstring for why (no backtested
    outright-futures signal exists, and a 1-lot NIFTY future's own margin
    made it impractical at every capital level checked live 2026-09-07).
    Exposed for manual/diagnostic use and so futures need no new
    resolution code later, only a wiring decision.

    Real reliability finding (2026-09-07): search_scrip's `symbol` filter
    is a broad substring match, and Kotak's OWN API only ever returns a
    small top-N "showing" slice out of the real total_matched count (a
    live "nifty" search returned total_matched=11840 but only ~20 rows) -
    without a type filter, that slice can easily be dominated by
    NIFTYFPI/FINNIFTY/MIDCPNIFTY/NIFTYNXT50/every NIFTY option strike
    and miss the actual NIFTY future entirely (confirmed live: a bare
    search_scrip("nse_fo","nifty") call found it, but this function's
    OWN first version - which passed no option_type - did not, on the
    live deployed endpoint). option_type="FUT" is the SDK's own real,
    documented value for narrowing server-side to futures rows only
    (confirmed from the SDK's own search_scrip docstring) - passing it
    here makes the "showing" slice almost entirely futures contracts for
    this symbol, not diluted by every option strike across every
    similarly-named product."""
    rows, err = _fo_rows(underlying, option_type="FUT")
    if err:
        return None, err
    # FUTIDX (NSE index futures), FUTCOM (MCX commodity futures) - both
    # confirmed real pInstType values from the live 2026-09-07 dumps -
    # and FUTSTK (NSE single-stock futures, confirmed live 2026-09-16,
    # see STOCK_FO_UNDERLYINGS's own comment above). FUTSTK was missing
    # here from 2026-09-16 (when single-stock F&O was added) until
    # 2026-09-21 (live diagnostic finding) - this function's own
    # _fo_rows() call was finding the real row for every one of the 210
    # stock underlyings (exact pSymbolName match succeeding), only for
    # this filter to then discard every single one of them, so
    # select_nse_future() has NEVER been able to return a real contract
    # for ANY single stock, always failing "no_future_rows" regardless
    # of the underlying's actual liquidity or contract availability.
    # select_nse_option_contract() has no equivalent pInstType filter,
    # so it was never affected by this - only the future leg was broken.
    futs = [r for r in rows if r.get("pInstType") in ("FUTIDX", "FUTCOM", "FUTSTK")]
    if not futs:
        return None, "no_future_rows"
    with_dte = []
    for r in futs:
        try:
            exp = _parse_expiry(r["pExpiryDate"])
        except Exception:
            continue
        dte = (exp - _ist_date()).days
        if dte >= 0:
            with_dte.append((dte, exp, r))
    if not with_dte:
        return None, "no_upcoming_future"
    # Roll only MCX commodity futures (FUTCOM) via the shared picker; NSE futures keep
    # nearest-expiry behaviour.
    mcx = [(e, r) for _d, e, r in with_dte if r.get("pInstType") == "FUTCOM"]
    if mcx:
        row = pick_mcx_future(mcx)
        if row is None:
            return None, "no_upcoming_future"
        exp = next(e for _d, e, r in with_dte if r is row)
        dte = (exp - ist_today()).days
    else:
        if not_before:
            with_dte = [t for t in with_dte if t[1].strftime("%Y-%m-%d") >= str(not_before)[:10]]
            if not with_dte:
                return None, f"no_future_that_lasts_to_{str(not_before)[:10]}"
        dte, exp, row = min(with_dte, key=lambda t: t[0])
    return {
        "underlying": underlying, "kotak_trading_symbol": row["pTrdSymbol"],
        "instrument_token": str(row["pSymbol"]), "exchange_segment": _UNDERLYING_TO_SEGMENT[underlying.upper()],
        "lot_size": int(row["lLotSize"]), "expiry": exp.strftime("%Y-%m-%d"), "dte": dte, "tick_size": _row_tick(row),
    }, None


def _row_tick(row):
    """Price step of a scrip-master row in rupees (dTickSize / 10^lPrecision, as kotak_real_orders._tick_size_for), or None."""
    try:
        t = float(row["dTickSize"]) / 10 ** int(row.get("lPrecision") or 2)
        return t if t > 0 else None
    except (KeyError, TypeError, ValueError):
        return None


SINGLE_LEG_STRIKE_BAND = 10  # B-1952 (user 2026-12-10): the bought strike is at most 10 strikes away from ATM


# B-1957 (user 2026-12-10): liquidity before quantity for single-leg strike choice.
LIQ_MIN_OI_LOTS = 500                # open interest on the strike, in lots (user 2026-12-10 "ok")
LIQ_MIN_VOL_LOTS = 200               # today's traded volume on the strike, in lots
LIQ_MIN_VOL_FRAC_OF_BUSIEST = 0.20   # and at least 20% of the band's busiest strike's volume
LIQ_MAX_SPREAD_PCT = 3.0             # (ask-bid)/mid, in percent
LIQ_MAX_QTY_FRAC_OF_VOL = 0.05       # our quantity <= 5% of the strike's volume today
# B-1959 (user 2026-12-10, TITAN 5200 CE 1m chart: "no movement in one minute candle ... Add conditions for avoiding
# such trades"): a day total can pass while the strike barely trades now. Two more checks:
LIQ_MIN_PACE_LOTS_PER_MIN = 5.0      # today's volume / minutes since the open, in lots per minute
LIQ_MIN_RECENT_LOTS_PER_MIN = 5.0    # volume traded across the watch window, in lots per minute
# "scattered dots" (user 2026-12-10): 1-minute candles with no trade, or a trade at an unchanged price
ACT_WINDOW_MIN = 5                   # the band is watched for 5 whole minutes (a look every scheduler tick, ~30 s)
ACT_MIN_TRADED_MINUTES = 4           # >= 4 of those 5 minutes must show new volume (at most 1 empty minute)
ACT_MIN_MOVED_MINUTES = 3            # >= 3 of those 5 minutes must close at a different price than the minute before
# B-1960 (user 2026-12-10 "We can't afford this delay", chose 1+2+3): no 6-minute watch.
#  1) index legs read a BACKGROUND watch (sample_band every scheduler tick, all day) -> the 5-minute check is instant;
#  2) every leg: instant order-book checks on the live quote;
#  3) stock legs (and an index leg whose watch has no history yet): one 20-second double look at the whole band.
LIQ_FRESH_S = 60                     # the quote's last update (lstup_time) is at most 60 s old
LIQ_MIN_BOOK_ORDERS = 10             # >= 10 orders across the 5 bid levels and >= 10 across the 5 ask levels
LIQ_MAX_LEVEL_GAP_TICKS = 2          # neighbouring book levels at most 2 ticks apart (no holes in the book)
LIQ_TICK = 0.05
LIQ_BOOK_QTY_MULT = 10               # each side of the 5-level book holds >= 10x our quantity (lots capped to fit)
DOUBLE_LOOK_S = 20
DOUBLE_LOOK_MIN_LOTS = 2             # >= 2 lots traded during the 20 s
# B-1965 (user 2026-12-10, TITAN 5100 CE bought on a 20 s look inside a 13:58-14:00 burst; approved 1+2+3):
#  1) stock legs also read a background watch (main._band_watch_loop: own thread, every 30 s, top STOCK_WATCH_MAX_STOCKS
#     F&O stocks, ATM +-STOCK_WATCH_BAND CE+PE) with the index rule (traded >= 4 of 5 min, moved >= 3, >= 5 lots/min);
#  2) a stock leg with no watch history takes a 2-minute triple look (each minute >= 2 lots and a fresh quote), not 20 s;
#  3) a stock leg needs >= 50 lots traded in the last 5 minutes (>= 20 lots across the 2-minute triple look).
TRIPLE_LOOK_S = 60
TRIPLE_LOOK_MIN_LOTS = 2             # per minute, both minutes
STOCK_MIN_LOTS_5MIN = 50
STOCK_MIN_LOTS_TRIPLE = 20           # 50 lots / 5 min, prorated to the 2-minute triple look
STOCK_WATCH_BAND = 5
STOCK_WATCH_MAX_STOCKS = 40
# B-1966 (user 2026-12-10 approved): shadow volume identifiers, logged on every candidate strike, never a gate yet.
SHADOW_WINDOW_MIN = 10
QUOTE_CHUNK = 50                     # quotes(quote_type=all) batch size, live-confirmed (B-1712)
_sleep = __import__("time").sleep


def quote_batch(tokens, segment) -> dict:
    """{token: quote dict} for many tokens in batches; raises on an error response."""
    out = {}
    tokens = [str(t) for t in tokens]
    for i in range(0, len(tokens), QUOTE_CHUNK):
        q = kotak_neo.quotes([{"instrument_token": t, "exchange_segment": segment} for t in tokens[i:i + QUOTE_CHUNK]],
                             quote_type="all")
        if isinstance(q, dict):
            raise RuntimeError("quotes error " + str(q.get("message") or q.get("error") or q)[:120])
        for d in q or []:
            if isinstance(d, dict) and d.get("exchange_token") is not None:
                out[str(d["exchange_token"])] = d
    return out


def book_check(d, now=None):
    """Pure. (ok, reason, min side quantity) from one quote dict: fresh last update, enough orders, no book holes."""
    import time as _t
    now = _t.time() if now is None else now
    upd = _to_float((d or {}).get("lstup_time"))
    if upd is None or now - upd > LIQ_FRESH_S:
        return False, "stale" if upd is None else f"stale{now - upd:.0f}s", 0.0
    depth = (d or {}).get("depth") or {}
    sides = []
    for side in ("buy", "sell"):
        lv = [x for x in (depth.get(side) or []) if isinstance(x, dict) and (_to_float(x.get("price")) or 0) > 0]
        if not lv:
            return False, f"no_{side}_book", 0.0
        orders = sum(_to_float(x.get("orders")) or 0 for x in lv)
        if orders < LIQ_MIN_BOOK_ORDERS:
            return False, f"{side}_orders{orders:.0f}<{LIQ_MIN_BOOK_ORDERS}", 0.0
        px = [_to_float(x.get("price")) for x in lv]
        gap = max([abs(a - b) for a, b in zip(px, px[1:])] or [0.0])
        if gap > LIQ_MAX_LEVEL_GAP_TICKS * LIQ_TICK + 1e-9:
            return False, f"{side}_gap{gap:.2f}", 0.0
        sides.append(sum(_to_float(x.get("quantity")) or 0 for x in lv))
    return True, "ok", min(sides)


def sample_band(underlying, spot, band=SINGLE_LEG_STRIKE_BAND + 2, min_dte=0):
    """B-1960 background watch: one look at every CE and PE within ATM +-band of the nearest valid expiry, recorded
    in _VOL_SAMPLES (cumulative volume + LTP). Returns the number of strikes recorded. Never raises."""
    try:
        seg = _UNDERLYING_TO_SEGMENT[underlying.upper()]
        toks = []
        for ot in ("CE", "PE"):
            rows, err = _fo_rows(underlying, ot)
            if err or not rows:
                continue
            by = {}
            for r in rows:
                try:
                    by.setdefault(_parse_expiry(r["pExpiryDate"]), []).append(r)
                except Exception:
                    continue
            today = _ist_date()
            pool = [e for e in by if min_dte <= (e - today).days <= OPTIONS_MAX_DTE] or [e for e in by if e >= today]
            if not pool:
                continue
            ch = sorted(((_to_float(r.get("dStrikePrice;")) or 0) / 100.0, r) for r in by[min(pool)])
            ks = [k for k, _ in ch]
            i0 = min(range(len(ks)), key=lambda i: abs(ks[i] - spot)) if ks else 0
            toks += [str(r["pSymbol"]) for _, r in ch[max(0, i0 - band):i0 + band + 1]]
        if not toks:
            return 0
        got = quote_batch(toks, seg)
        for t, d in got.items():
            liq = parse_option_liquidity([d])
            record_vol_sample(t, _to_float(d.get("last_volume")), _extract_ltp([d]), spread=_spread_pct(liq),
                              oi=liq.get("open_interest"))
        return len(got)
    except Exception:
        return 0


_VOL_SAMPLES: dict = {}  # instrument token -> [(ts, cumulative volume, ltp, spread %, oi)], in-process, last 30 min
_OI_FIRST: dict = {}     # B-1966: instrument token -> (IST date, first OI seen that day)


def _spread_pct(liq):
    b, a = _to_float((liq or {}).get("bid")), _to_float((liq or {}).get("ask"))
    if b is None or a is None or b <= 0 or a < b:
        return None
    return (a - b) / ((a + b) / 2.0) * 100.0


def record_vol_sample(token, vol, ltp=None, now=None, spread=None, oi=None):
    """Store one look (cumulative volume + LTP, plus spread % and OI for B-1966) and return the strike's activity over
    the watch window: None until the looks span ACT_WINDOW_MIN whole minutes, else {rate_per_min, traded, moved, minutes}."""
    import time as _t
    now = _t.time() if now is None else now
    v, p = _to_float(vol), _to_float(ltp)
    oi = _to_float(oi)
    if oi is not None:
        day = dt.datetime.fromtimestamp(now, dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
        if _OI_FIRST.get(str(token), (None,))[0] != day:
            _OI_FIRST[str(token)] = (day, oi)
    hist = [h for h in _VOL_SAMPLES.get(str(token), []) if now - h[0] <= 1800]
    if v is not None:
        hist.append((now, v, p, _to_float(spread), oi))
    _VOL_SAMPLES[str(token)] = hist[-80:]
    return activity_stats(hist, now)


def activity_stats(hist, now):
    """Pure. Minute m 'traded' if the last look in m shows more volume than the last look in m-1; 'moved' if its
    last LTP differs from m-1's. Uses the last ACT_WINDOW_MIN whole minutes before now's minute."""
    if not hist:
        return None
    cur = int(now // 60)
    last_in = {}
    for h in hist:
        last_in[int(h[0] // 60)] = (h[1], h[2])  # hist is in time order: keeps the minute's last look
    mins = list(range(cur - ACT_WINDOW_MIN, cur))  # whole minutes m-5..m-1, each compared with the one before
    if (cur - ACT_WINDOW_MIN - 1) not in last_in or any(m not in last_in for m in mins):
        return None
    traded = moved = 0
    prev = last_in[cur - ACT_WINDOW_MIN - 1]
    for m in mins:
        v, p = last_in[m]
        traded += v > prev[0]
        moved += (p is not None and prev[1] is not None and p != prev[1])
        prev = (v, p)
    v0 = last_in[cur - ACT_WINDOW_MIN - 1][0]
    return {"rate_per_min": max(0.0, last_in[cur - 1][0] - v0) / ACT_WINDOW_MIN, "traded": traded, "moved": moved,
            "minutes": ACT_WINDOW_MIN}


def shadow_metrics(hist, now, qty=None, quote=None, token=None):
    """Pure (B-1966). Volume identifiers over the last SHADOW_WINDOW_MIN minutes of looks; None where unreadable.
    lt: seconds since the last trade (quote's last-trade time if present, else the last look whose volume rose);
    am: minutes with new volume / minutes observed; bs: biggest minute's share of the window's volume (%);
    tc: looks whose volume rose (trade-count proxy); ms: median spread % of the last 5 looks;
    q5: our qty / volume of the last 5 minutes; doi: OI now - first OI seen today."""
    h = [x for x in (hist or []) if now - x[0] <= SHADOW_WINDOW_MIN * 60 + 60]
    out = {"lt": None, "am": None, "bs": None, "tc": None, "ms": None, "q5": None, "doi": None}
    for k in ("last_trade_time", "ltt", "last_traded_time"):
        t = _to_float((quote or {}).get(k))
        if t and t > 1e9:
            out["lt"] = max(0.0, now - t)
            break
    rises = [(b[0], b[1] - a[1]) for a, b in zip(h, h[1:]) if b[1] > a[1]]
    if h:
        out["tc"] = len(rises)
        if out["lt"] is None and rises:
            out["lt"] = max(0.0, now - rises[-1][0])
        last_in = {}
        for x in h:
            last_in[int(x[0] // 60)] = x[1]
        ms_ = sorted(last_in)
        deltas = [last_in[b] - last_in[a] for a, b in zip(ms_, ms_[1:])]
        if deltas:
            out["am"] = f"{sum(d > 0 for d in deltas)}/{len(deltas)}"
            tot = sum(d for d in deltas if d > 0)
            out["bs"] = round(max(deltas) / tot * 100.0) if tot > 0 else None
        sp = sorted(x[3] for x in h[-5:] if len(x) > 3 and x[3] is not None)
        out["ms"] = round(sp[len(sp) // 2], 2) if sp else None
        old = [x for x in h if x[0] <= now - 300]
        if qty and old:
            v5 = h[-1][1] - old[-1][1]
            out["q5"] = round(qty / v5, 3) if v5 > 0 else None
        oi_now = next((x[4] for x in reversed(h) if len(x) > 4 and x[4] is not None), None)
        first = _OI_FIRST.get(str(token)) if token is not None else None
        if oi_now is not None and first:
            out["doi"] = oi_now - first[1]
    return out


def shadow_note(m):
    f = lambda v, fmt="{:.0f}": "na" if v is None else (v if isinstance(v, str) else fmt.format(v))
    return (f"sh[lt{f(m['lt'])} am{f(m['am'])} bs{f(m['bs'])} tc{f(m['tc'])} ms{f(m['ms'], '{:g}')}"
            f" q5{f(m['q5'], '{:g}')} doi{f(m['doi'], '{:+.0f}')}]")


def _minutes_since_open(segment, now_ist=None):
    n = now_ist or dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    open_min = 9 * 60 if str(segment).startswith("mcx") else 9 * 60 + 15
    return max(1.0, n.hour * 60 + n.minute - open_min)


def strike_liquid(vol, bid, ask, lot, busiest, oi=None, minutes_open=None, activity=None, check_activity=False,
                  check_pace=None):
    """Pure. (True, 'ok') or (False, reason). Fails closed on any unreadable field."""
    vol, bid, ask, oi = _to_float(vol), _to_float(bid), _to_float(ask), _to_float(oi)
    if check_activity if check_pace is None else check_pace:
        if vol is not None and minutes_open and vol / lot / minutes_open < LIQ_MIN_PACE_LOTS_PER_MIN:
            return False, f"pace{vol / lot / minutes_open:.1f}lpm<{LIQ_MIN_PACE_LOTS_PER_MIN:g}"
    if check_activity:
        if not activity:
            return False, "no_activity_window"
        if activity["traded"] < ACT_MIN_TRADED_MINUTES:
            return False, f"traded{activity['traded']}of{activity['minutes']}min<{ACT_MIN_TRADED_MINUTES}"
        if activity["moved"] < ACT_MIN_MOVED_MINUTES:
            return False, f"moved{activity['moved']}of{activity['minutes']}min<{ACT_MIN_MOVED_MINUTES}"
        if activity["rate_per_min"] / lot < LIQ_MIN_RECENT_LOTS_PER_MIN:
            return False, f"recent{activity['rate_per_min'] / lot:.1f}lpm<{LIQ_MIN_RECENT_LOTS_PER_MIN:g}"
    if oi is None or oi < LIQ_MIN_OI_LOTS * lot:
        return False, "no_oi" if oi is None else f"oi{oi / lot:.0f}lots<{LIQ_MIN_OI_LOTS}"
    if vol is None or vol <= 0:
        return False, "no_volume"
    if vol < LIQ_MIN_VOL_LOTS * lot:
        return False, f"vol{vol / lot:.0f}lots<{LIQ_MIN_VOL_LOTS}"
    if busiest and vol < LIQ_MIN_VOL_FRAC_OF_BUSIEST * busiest:
        return False, f"vol{vol / busiest * 100:.0f}%ofbusiest"
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return False, "no_bid_ask"
    sp = (ask - bid) / ((ask + bid) / 2.0) * 100.0
    if sp > LIQ_MAX_SPREAD_PCT:
        return False, f"spread{sp:.1f}%"
    return True, "ok"


NO_WATCH_YET = "no_5min_watch_yet"


def quote_div(name) -> float:
    """B-1269: 10.0 for MCX GOLD and GOLDM (quoted per 10 g, lot and quantity in grams), else 1.0. Takes an underlying or a
    trading symbol; GOLDGUINEA, GOLDPETAL and GOLDTEN are other contracts, and an ETF or share name never matches."""
    return 10.0 if re.fullmatch(r"GOLDM?(\d{2}.*)?", str(name or "").upper()) else 1.0


def contract_check(segment: str, today=None):
    """B-2228: (what is wrong or None, contracts read) for the option rows of this exchange segment the bot already holds in
    memory (no extra search). Each value is compared with the contract's own trading symbol, so a field whose meaning changed
    after an SDK upgrade shows up. (None, 0) = nothing loaded yet."""
    today = today or ist_today()
    held = [(k, h[2]) for k, h in list(_fo_rows_cache.items()) if _UNDERLYING_TO_SEGMENT.get(k[0]) == segment and h[0] == _ist_date()]
    bad, n = [], 0
    for (name, _ot), rows in held[:6]:
        exps = []
        for r in rows:
            sym = str(r.get("pTrdSymbol") or "").upper()
            if not sym.endswith(("CE", "PE")):
                continue
            n += 1
            try:
                exps.append(_parse_expiry(r["pExpiryDate"]))
                strike, lot = _to_float(r.get("dStrikePrice;")) / 100.0, int(r["lLotSize"])
            except Exception as e:  # noqa: BLE001
                bad.append(f"{sym}: unreadable ({type(e).__name__})")
                continue
            if not sym[:-2].endswith(f"{strike:g}"):
                bad.append(f"{sym}: strike {strike:g}")
            if lot < 1:
                bad.append(f"{sym}: lot {lot}")
            if r.get("pOptionType") and str(r["pOptionType"]).upper() != sym[-2:]:
                bad.append(f"{sym}: {r['pOptionType']}")
        near = min((e for e in exps if e >= today), default=None)
        if exps and (near is None or (near - today).days > 70):
            bad.append(f"{name}: nearest expiry {near}")
    return ("; ".join(bad[:3]) + (f" (+{len(bad) - 3} more)" if len(bad) > 3 else "") if bad else None), n


def near_miss(near, strike, px, dte) -> float:
    """B-2209, pure: 0.0 when the strike's delta is inside near = (low, high, delta_fn), else how far outside it is
    (2 decimals); 1.0 when the delta cannot be read, so a readable strike always goes first."""
    lo, hi, delta_fn = near
    try:
        d = abs(float(delta_fn(strike, px, dte)))
    except Exception:  # noqa: BLE001
        return 1.0
    return round(max(lo - d, d - hi, 0.0), 2)


def recent_move(token, now=None, window_s=600, min_span_s=240):
    """B-2209, from the background watch: highest minus lowest price of the option in the last `window_s` seconds;
    None when the looks do not span `min_span_s`. Only looks where volume rose count (an old price is not a move)."""
    now = time.time() if now is None else now
    h = [x for x in _VOL_SAMPLES.get(str(token), []) if now - x[0] <= window_s]
    if len(h) < 3 or h[-1][0] - h[0][0] < min_span_s:
        return None
    px = [b[2] for a, b in zip(h, h[1:]) if b[1] > a[1] and b[2]]
    return max(px) - min(px) if px else 0.0


def select_nse_option_contract(underlying: str, spot: float, right: str, expiry_ok=None, max_lot_cost=None,
                               min_dte=None, band=SINGLE_LEG_STRIKE_BAND, lots_fn=None, activity_check=False,
                               pick=None, near=None):
    """Nearest-ATM strike, nearest valid-DTE-window expiry, for
    `underlying`'s `right` ('call'/'put'). Returns (contract_dict, None)
    or (None, reason_str). Mirrors options_pricing.py's
    select_option_contract's field names where the two overlap
    (underlying/right/expiry/dte/strike/premium) but carries no greeks -
    Kotak's scrip master doesn't carry IV/delta the way a yfinance chain
    does, so ATM selection substitutes for delta-targeting here. premium
    is a live LTP from kotak_neo.quotes(), never synthetic.

    KNOWN RELIABILITY GAP (2026-09-07, see select_nse_future's own
    docstring for the fuller finding): Kotak's search_scrip only ever
    returns a small top-N slice of a broad substring match, and for
    "nifty" specifically that match competes against NIFTYFPI/FINNIFTY/
    MIDCPNIFTY/NIFTYNXT50's own option strikes too - option_type
    narrows to CE/PE only (already applied here) but can't fully
    eliminate that competition the way option_type="FUT" does for
    futures. This function still fails safe either way (a missed
    contract returns "no_option_rows"/no_exact_pSymbolName_match, never
    a wrong one - see _fo_rows's own exact-match filter) - it just may
    more often report no contract for NIFTY specifically than for a less
    crowded underlying (BANKNIFTY, GOLDM, SILVERM, CRUDEOILM)."""
    opt_type = "ce" if right == "call" else "pe"
    rows, err = _fo_rows(underlying, option_type=opt_type)
    if err:
        return None, err
    opt_rows = [r for r in rows if str(r.get("pOptionType", "")).strip().lower() == opt_type]
    if not opt_rows:
        return None, "no_option_rows"

    by_expiry: dict = {}
    for r in opt_rows:
        try:
            exp = _parse_expiry(r["pExpiryDate"])
        except Exception:
            continue
        by_expiry.setdefault(exp, []).append(r)

    today = _ist_date()
    candidates = [(exp, (exp - today).days) for exp in by_expiry if (exp - today).days >= 0]
    if expiry_ok is not None:
        # B-1386/B-1384: caller-side expiry filter (the option hold window); the nearest expiry that passes is used,
        # which rolls to the next month when the near expiry cannot cover the hold.
        candidates = [(exp, dte) for exp, dte in candidates if expiry_ok(exp)]
        if not candidates:
            return None, "no_expiry_fits_hold"
    # B-1953 (user 2026-12-10 "You can trade in expiry days too, it is money making day"): a same-day buy may take
    # the expiry-day contract (min_dte=0); the default window still starts at OPTIONS_MIN_DTE.
    _min_dte = OPTIONS_MIN_DTE if min_dte is None else int(min_dte)
    in_window = [(exp, dte) for exp, dte in candidates if _min_dte <= dte <= OPTIONS_MAX_DTE]
    pool = in_window or candidates
    if not pool:
        return None, "no_upcoming_expiry"
    expiry, dte = min(pool, key=lambda t: t[1])

    chain = by_expiry[expiry]
    # dStrikePrice; is the real strike * 100 - confirmed from the live
    # 2026-09-07 dump (e.g. pTrdSymbol "...840CE" carried
    # dStrikePrice;: 84000.0). The trailing semicolon is part of the real
    # field name, not a typo.
    scored = []
    for r in chain:
        strike = _to_float(r.get("dStrikePrice;"))
        if strike is None:
            continue
        scored.append((abs(strike / 100.0 - spot), strike / 100.0, r))
    if not scored:
        return None, "no_strike_data"
    _, atm_strike, atm_row = min(scored, key=lambda t: t[0])
    segment = _UNDERLYING_TO_SEGMENT[underlying.upper()]

    def _ltp(row):
        q = kotak_neo.quotes([{"instrument_token": str(row["pSymbol"]), "exchange_segment": segment}],
                             quote_type="ltp")
        return _extract_ltp(q)

    _picked_note = ""
    if max_lot_cost is not None:
        # B-1952 (user 2026-12-10): "ATM is not necessary but the contract which comes under the budget ... the strike
        # should not be away from ATM by +-10 ... once you fix the strike then decide the qty". Walk from ATM outward
        # on the OTM side (ITM only costs more), at most `band` strikes, and take the first whose 1 lot fits.
        ladder = sorted({s_ for _, s_, _ in scored})
        rows_by = {}
        for _, s_, r_ in scored:
            rows_by.setdefault(s_, r_)
        i0 = ladder.index(atm_strike)
        steps = ladder[i0:i0 + band + 1] if right == "call" else list(reversed(ladder[max(0, i0 - band):i0 + 1]))
        most_active = pick == "most_active" and lots_fn is not None
        if most_active:
            # B-2043 (user 2026-12-18): the index engine takes the MOST ACTIVE strike (highest volume today) within ATM
            # +-band on BOTH sides for the right; qty is decided after (may be 0 lots: the caller logs the skip).
            # Default pick (every other caller) is unchanged.
            steps = ladder[max(0, i0 - band):i0 + band + 1]
        tried, best = [], None
        if lots_fn is not None:
            # B-1957 (user 2026-12-10, TITAN 5300 CE: "Volume was not there ... Volume must be there then u maximise
            # the qty"): every strike in the band is quoted in full (LTP, bid/ask, today's volume). A strike is
            # liquid only if (a) its volume today is >= LIQ_MIN_VOL_LOTS lots, (b) >= LIQ_MIN_VOL_FRAC_OF_BUSIEST of
            # the band's busiest strike, (c) open interest >= LIQ_MIN_OI_LOTS lots, (d) its bid/ask spread is <= LIQ_MAX_SPREAD_PCT; then the lots are also
            # capped so our quantity is <= LIQ_MAX_QTY_FRAC_OF_VOL of today's volume. Max quantity wins among the
            # liquid strikes only; unreadable volume or spread fails closed.
            watch_only = activity_check == "watch"  # B-2209: commodity legs never fall back to the 20 s look
            if watch_only:
                activity_check = "history"
            mode = activity_check if activity_check in ("history", "double_look", "stock") else ("history" if activity_check else "")
            stock = mode == "stock"
            toks = [str(rows_by[s_]["pSymbol"]) for s_ in steps]
            try:
                q1 = quote_batch(toks, segment)
            except Exception as e:
                return None, f"quotes_error:{e}"
            hist = {t: activity_stats(_VOL_SAMPLES.get(t, []), __import__("time").time()) for t in toks}
            if stock:  # B-1965: a stock leg reads the background watch, else a 2-minute triple look
                mode = "history" if any(hist.values()) else "triple_look"
            elif watch_only and not any(hist.values()):
                return None, NO_WATCH_YET  # the caller asks again once the watch has 5 whole minutes
            elif mode == "history" and not any(hist.values()):
                mode = "double_look"  # B-1960: the background watch has no 5 minutes yet -> 20 s double look instead
            q0 = qm = None
            tm = None

            def _rec(qd):
                for t_, d_ in (qd or {}).items():
                    l_ = parse_option_liquidity([d_])
                    record_vol_sample(t_, _to_float(l_.get("volume")), _extract_ltp([d_]), spread=_spread_pct(l_),
                                      oi=l_.get("open_interest"))
            if mode == "triple_look":
                q0 = q1
                _rec(q0)
                try:
                    _sleep(TRIPLE_LOOK_S)
                    qm = quote_batch(toks, segment)
                    tm = __import__("time").time()
                    _rec(qm)
                    _sleep(TRIPLE_LOOK_S)
                    q1 = quote_batch(toks, segment)
                except Exception as e:
                    return None, f"quotes_error:{e}"
            elif mode == "double_look":
                q0 = q1
                _sleep(DOUBLE_LOOK_S)
                try:
                    q1 = quote_batch(toks, segment)
                except Exception as e:
                    return None, f"quotes_error:{e}"
            cands = []
            for s_ in steps:
                row = rows_by[s_]
                t = str(row["pSymbol"])
                d = q1.get(t)
                px = _extract_ltp([d]) if d else None
                lot = int(row["lLotSize"])
                if px is None or px <= 0:
                    tried.append(f"{s_:g}:no_ltp")
                    continue
                liq = parse_option_liquidity([d])
                _v = _to_float(liq.get("volume"))
                if mode:
                    record_vol_sample(t, _v, px, spread=_spread_pct(liq), oi=liq.get("open_interest"))
                cands.append((s_, row, px, lot, _v, liq.get("bid"), liq.get("ask"), liq.get("open_interest"),
                              {"mode": mode, "hist": hist.get(t), "q": d, "q0": (q0 or {}).get(t), "qm": (qm or {}).get(t),
                               "t": t}))
            busiest = max([c[4] for c in cands if c[4]] or [0.0])
            _mins = _minutes_since_open(segment)
            for s_, row, px, lot, vol, bid, ask, oi, ctx in cands:
                cost = px * lot
                if cost > float(max_lot_cost):
                    tried.append(f"{s_:g}:{cost:.0f}")
                    continue
                m = ctx["mode"]
                ok, why = strike_liquid(vol, bid, ask, lot, busiest, oi, minutes_open=_mins, activity=ctx["hist"],
                                        check_activity=(m == "history"), check_pace=bool(m))
                side_qty = None
                if ok and m:
                    ok, why, side_qty = book_check(ctx["q"])
                if ok and m == "double_look":
                    v0 = _to_float(parse_option_liquidity([ctx["q0"]]).get("volume")) if ctx["q0"] else None
                    dl = (vol - v0) / lot if (vol is not None and v0 is not None) else None
                    if dl is None or dl < DOUBLE_LOOK_MIN_LOTS:
                        ok, why = False, f"dl{(dl or 0):.0f}lots<{DOUBLE_LOOK_MIN_LOTS}in{DOUBLE_LOOK_S}s"
                if ok and m == "triple_look":
                    v0 = _to_float(parse_option_liquidity([ctx["q0"]]).get("volume")) if ctx["q0"] else None
                    vm = _to_float(parse_option_liquidity([ctx["qm"]]).get("volume")) if ctx["qm"] else None
                    upd = _to_float((ctx["qm"] or {}).get("lstup_time"))
                    if vol is None or v0 is None or vm is None:
                        ok, why = False, "tl_no_volume"
                    elif upd is None or tm is None or tm - upd > LIQ_FRESH_S:
                        ok, why = False, "tl_stale_mid_look"
                    else:
                        d1, d2 = (vm - v0) / lot, (vol - vm) / lot
                        if min(d1, d2) < TRIPLE_LOOK_MIN_LOTS:
                            ok, why = False, f"tl{d1:.0f}/{d2:.0f}lots<{TRIPLE_LOOK_MIN_LOTS}permin"
                        elif d1 + d2 < STOCK_MIN_LOTS_TRIPLE:
                            ok, why = False, f"tl{d1 + d2:.0f}lots<{STOCK_MIN_LOTS_TRIPLE}in2min"
                if ok and stock and m == "history":
                    l5 = ctx["hist"]["rate_per_min"] * ACT_WINDOW_MIN / lot
                    if l5 < STOCK_MIN_LOTS_5MIN:
                        ok, why = False, f"5m{l5:.0f}lots<{STOCK_MIN_LOTS_5MIN}"
                _now = __import__("time").time()
                if not ok:
                    tried.append(f"{s_:g}:{why} " + shadow_note(shadow_metrics(_VOL_SAMPLES.get(ctx["t"], []), _now, lot,
                                                                              ctx["q"], ctx["t"])))
                    continue
                n = min(int(lots_fn(px / quote_div(underlying), lot) or 0), int((vol * LIQ_MAX_QTY_FRAC_OF_VOL) // lot))
                if side_qty is not None:
                    n = min(n, int(side_qty // (LIQ_BOOK_QTY_MULT * lot)))
                h = ctx["hist"]
                tried.append(f"{s_:g}:{cost:.0f}x{n}v{vol:.0f}oi{_to_float(oi) or 0:.0f}{m[:2]}"
                             + (f"r{h['rate_per_min'] / lot:.1f}lpm t{h['traded']}m{h['moved']}" if h and m == "history"
                                else "") + (f"bk{side_qty / lot:.0f}" if side_qty is not None else "")
                             + " " + shadow_note(shadow_metrics(_VOL_SAMPLES.get(ctx["t"], []), _now, max(1, n) * lot,
                                                                ctx["q"], ctx["t"])))
                if most_active:
                    if best is None or float(vol or 0) > best[4]:
                        best = (s_, row, px, max(int(n), 0), float(vol or 0))
                    continue
                if near is not None:  # B-2209: strike near the price first, then the most lots
                    if n >= 1:
                        key = (near_miss(near, s_, px, dte), -n * lot)
                        if best is None or key < best[4]:
                            best = (s_, row, px, n, key)
                    continue
                if n >= 1 and (best is None or n * lot > best[3] * int(best[1]["lLotSize"])):
                    best = (s_, row, px, n)
        else:
            for s_ in steps:
                row = rows_by[s_]
                try:
                    px = _ltp(row)
                except Exception as e:
                    return None, f"quotes_error:{e}"
                if px is None or px <= 0:
                    tried.append(f"{s_:g}:no_ltp")
                    continue
                cost = px / quote_div(underlying) * int(row["lLotSize"])
                if cost > float(max_lot_cost):
                    tried.append(f"{s_:g}:{cost:.0f}")
                    continue
                best = (s_, row, px, 1)  # nearest-ATM strike that fits
                break
        if best is None:
            return None, f"no_liquid_strike_fits_budget:{float(max_lot_cost):.0f} tried " + ",".join(tried[:12])
        atm_strike, atm_row, premium = best[0], best[1], best[2]
        _picked_note = next((t for t in reversed(tried) if t.startswith(f"{best[0]:g}:")), "")
    else:
        try:
            premium = _ltp(atm_row)
        except Exception as e:
            return None, f"quotes_error:{e}"
    if premium is None or premium <= 0:
        return None, "no_live_premium"

    return {
        "underlying": underlying, "right": right, "expiry": expiry.strftime("%Y-%m-%d"), "dte": dte,
        "strike": atm_strike, "premium": round(premium, 2),
        "kotak_trading_symbol": atm_row["pTrdSymbol"], "instrument_token": str(atm_row["pSymbol"]),
        "exchange_segment": segment, "lot_size": int(atm_row["lLotSize"]),
        "liquidity_note": _picked_note if max_lot_cost is not None and lots_fn is not None else "",
        **({"lots": int(best[3]), "pick": "most_active"}
           if max_lot_cost is not None and lots_fn is not None and pick == "most_active" else {}),
    }, None


def classify_expiries_weekly_monthly(expiries: list) -> dict:
    """Pure function (no network call) - buckets a list of `datetime.date`
    expiries into {"weekly": date|None, "monthly": date|None}. Added
    2026-09-16 for F&O chain monitoring (weekly/monthly tracked
    separately, per explicit user instruction).

    Rule (a heuristic, not an NSE-published rule - NSE doesn't expose a
    "this expiry is the monthly one" flag anywhere this codebase already
    reads): "monthly" = the LATEST available expiry that falls within the
    SOONEST expiry's own calendar month, since NSE's monthly index-options
    contract for a given month simply IS that month's last weekly expiry
    (same contract, not a separate listing). "weekly" = the SOONEST
    available expiry overall (today's/next Thursday) - usually differs
    from "monthly" except during the final week of a month, when they can
    legitimately be the same date - both keys may then hold equal dates,
    which is correct, not a bug.

    `expiries` must be non-empty `datetime.date` objects, already filtered
    to today-or-later by the caller (this function does no date-math
    beyond grouping/comparison)."""
    if not expiries:
        return {"weekly": None, "monthly": None}
    weekly = min(expiries)
    this_month = [e for e in expiries if (e.year, e.month) == (weekly.year, weekly.month)]
    monthly = max(this_month) if this_month else weekly
    return {"weekly": weekly, "monthly": monthly}


def select_nse_option_contract_by_expiry_class(underlying: str, spot: float, right: str, expiry_class: str):
    """Same ATM-strike/live-premium resolution as select_nse_option_contract,
    but lets the caller choose "weekly" or "monthly" instead of always the
    single nearest-DTE-window expiry - added 2026-09-16 for F&O chain
    monitoring, so weekly and monthly contracts can be tracked as two
    genuinely separate rows rather than only ever seeing whichever one
    select_nse_option_contract's OPTIONS_MIN_DTE/MAX_DTE window happened to
    pick. Returns (contract_dict, None) or (None, reason_str) - same
    fields as select_nse_option_contract, plus "expiry_class"."""
    if expiry_class not in ("weekly", "monthly"):
        return None, f"invalid_expiry_class:{expiry_class}"
    opt_type = "ce" if right == "call" else "pe"
    rows, err = _fo_rows(underlying, option_type=opt_type)
    if err:
        return None, err
    opt_rows = [r for r in rows if str(r.get("pOptionType", "")).strip().lower() == opt_type]
    if not opt_rows:
        return None, "no_option_rows"

    by_expiry: dict = {}
    for r in opt_rows:
        try:
            exp = _parse_expiry(r["pExpiryDate"])
        except Exception:
            continue
        by_expiry.setdefault(exp, []).append(r)

    today = _ist_date()
    upcoming = [e for e in by_expiry if (e - today).days >= 0]
    if not upcoming:
        return None, "no_upcoming_expiry"
    chosen = classify_expiries_weekly_monthly(upcoming)[expiry_class]
    if chosen is None:
        return None, "no_matching_expiry_class"

    chain = by_expiry[chosen]
    scored = []
    for r in chain:
        strike = _to_float(r.get("dStrikePrice;"))
        if strike is None:
            continue
        scored.append((abs(strike / 100.0 - spot), strike / 100.0, r))
    if not scored:
        return None, "no_strike_data"
    _, atm_strike, atm_row = min(scored, key=lambda t: t[0])

    segment = _UNDERLYING_TO_SEGMENT[underlying.upper()]
    try:
        q = kotak_neo.quotes(
            [{"instrument_token": str(atm_row["pSymbol"]), "exchange_segment": segment}], quote_type="ltp",
        )
    except Exception as e:
        return None, f"quotes_error:{e}"
    premium = _extract_ltp(q)
    if premium is None or premium <= 0:
        return None, "no_live_premium"

    dte = (chosen - today).days
    return {
        "underlying": underlying, "right": right, "expiry": chosen.strftime("%Y-%m-%d"), "dte": dte,
        "expiry_class": expiry_class, "strike": atm_strike, "premium": round(premium, 2),
        "kotak_trading_symbol": atm_row["pTrdSymbol"], "instrument_token": str(atm_row["pSymbol"]),
        "exchange_segment": segment, "lot_size": int(atm_row["lLotSize"]),
    }, None


def list_nse_option_strike_chain(underlying: str, right: str, expiry_class: str):
    """Every live strike (not just the single ATM contract
    select_nse_option_contract_by_expiry_class picks) for `underlying`'s
    `right` at the given `expiry_class` ('weekly'/'monthly') - added
    2026-09-16, explicit user request to monitor "every strike" (e.g.
    24500, 24550, 24600...) rather than only the nearest-to-spot one.
    Returns (chain, None) or (None, reason_str). chain: list of dicts
    sorted by strike ascending, same field shape as
    select_nse_option_contract_by_expiry_class's single-contract dict
    MINUS 'premium' - this is contract-resolution only (strike/expiry/
    instrument-token/lot-size straight from Kotak's live scrip master, no
    network call beyond that one search_scrip). Fetching a live LTP for
    every strike in the chain (potentially dozens per underlying/expiry)
    is a separate, not-yet-built concern: kotak_neo.quotes()'s
    instrument_tokens param accepts a list, but this module has only ever
    confirmed it live with a single-instrument list (see every other
    quotes() call site here) - never assume multi-instrument batching
    works without confirming it live first, same discipline as
    everything else in this module."""
    if expiry_class not in ("weekly", "monthly"):
        return None, f"invalid_expiry_class:{expiry_class}"
    opt_type = "ce" if right == "call" else "pe"
    rows, err = _fo_rows(underlying, option_type=opt_type)
    if err:
        return None, err
    opt_rows = [r for r in rows if str(r.get("pOptionType", "")).strip().lower() == opt_type]
    if not opt_rows:
        return None, "no_option_rows"

    by_expiry: dict = {}
    for r in opt_rows:
        try:
            exp = _parse_expiry(r["pExpiryDate"])
        except Exception:
            continue
        by_expiry.setdefault(exp, []).append(r)

    today = _ist_date()
    upcoming = [e for e in by_expiry if (e - today).days >= 0]
    if not upcoming:
        return None, "no_upcoming_expiry"
    chosen = classify_expiries_weekly_monthly(upcoming)[expiry_class]
    if chosen is None:
        return None, "no_matching_expiry_class"

    segment = _UNDERLYING_TO_SEGMENT[underlying.upper()]
    dte = (chosen - today).days
    chain = []
    for r in by_expiry[chosen]:
        # dStrikePrice; is the real strike * 100 - see
        # select_nse_option_contract's own comment on this field.
        strike = _to_float(r.get("dStrikePrice;"))
        if strike is None:
            continue
        chain.append({
            "underlying": underlying, "right": right, "expiry": chosen.strftime("%Y-%m-%d"),
            "dte": dte, "expiry_class": expiry_class, "strike": strike / 100.0,
            "kotak_trading_symbol": r["pTrdSymbol"], "instrument_token": str(r["pSymbol"]),
            "exchange_segment": segment, "lot_size": int(r["lLotSize"]),
        })
    if not chain:
        return None, "no_strike_data"
    chain.sort(key=lambda c: c["strike"])
    return chain, None


# Explicit user instruction 2026-09-16: subscribe/trade a bounded ATM +/-
# N strike band, not every listed strike - live-confirmed capacity math
# against Kotak's WebSocket max_subscriptions=3000 cap (see
# kotak_live_feed.py for where this actually gets subscribed): N=15 means
# 15 strikes above + 15 below + ATM itself = 31 strikes x 2 rights (CE/PE)
# x 3 underlyings (NIFTY/BANKNIFTY/SENSEX) x 2 expiry classes (weekly/
# monthly) = 372 option contracts, plus ~6 futures - comfortably under
# the cap alongside the existing 206-symbol equity/index watchlist
# already on the same feed (206 + 372 + 6 ~= 584 of 3000).
DEFAULT_ATM_STRIKE_BAND = 15


def select_atm_banded_option_strikes(underlying: str, spot: float, right: str, expiry_class: str,
                                      band: int = DEFAULT_ATM_STRIKE_BAND):
    """The `band` strikes immediately above AND below the at-the-money
    strike (up to 2*band + 1 strikes total - fewer at either end of a
    short real chain) for `underlying`'s `right` at `expiry_class` -
    added 2026-09-16, explicit user instruction to subscribe/trade a
    bounded band around ATM rather than every listed strike (deep ITM/
    OTM strikes rarely have real liquidity, and Kotak's WebSocket feed
    has a hard subscription cap - see DEFAULT_ATM_STRIKE_BAND's own
    comment for the capacity math this band size was chosen against).
    Returns (chain, None) or (None, reason_str); chain is a sub-list of
    list_nse_option_strike_chain's own return value, unchanged field
    shape, still sorted by strike ascending."""
    if band <= 0:
        return None, f"invalid_band:{band}"
    chain, err = list_nse_option_strike_chain(underlying, right, expiry_class)
    if err:
        return None, err
    atm_idx = min(range(len(chain)), key=lambda i: abs(chain[i]["strike"] - spot))
    lo = max(0, atm_idx - band)
    hi = min(len(chain), atm_idx + band + 1)
    return chain[lo:hi], None


def _extract_ltp(quotes_response) -> float | None:
    """REAL, CONFIRMED response shape (2026-09-07, live GET
    /kotak-neo/quotes?exchange_segment=nse_fo&instrument_token=68407 against
    the real NIFTY future): a LIST of dicts, e.g.
    [{"exchange_token": "68407", "display_symbol": "NIFTY26SEPFUT",
    "exchange": "nse_fo", "ltp": "23866.1000"}] - same "assumed dict,
    got a list" mistake this module's search_scrip parsing had (see
    _fo_rows's own comment on that real bug) - fixed the same way here:
    treat a list as the real success shape directly, a dict as an error
    response (kotak_neo.quotes's own {"error": [...]} validation-failure
    shape), and never guess past that."""
    if isinstance(quotes_response, list):
        data = quotes_response[0] if quotes_response else None
    elif isinstance(quotes_response, dict):
        return None  # error response (e.g. {"error": [...]}) - never guess a price from it
    else:
        return None
    if not isinstance(data, dict):
        return None
    for key in ("ltp", "last_price", "lastPrice", "LTP"):
        if key in data:
            val = _to_float(data[key])
            if val is not None:
                return val
    return None


# ---------------------------------------------------------------------------
# B-418: stock-option liquidity / lot-size / premium screen (fail CLOSED).
# Conservative named constants; a stock option failing ANY check is never bought.
# select_nse_option_contract() only exposes premium (LTP), lot_size, strike,
# expiry and dte - bid/ask, open interest and volume come from
# fetch_option_liquidity() (extra kotak_neo.quotes call, response shape NOT yet
# confirmed live), and any value that cannot be read blocks the trade.
# ---------------------------------------------------------------------------
STOCK_OPT_MIN_PREMIUM_INR = 2.0          # below this the 0.05 tick is >2.5% of premium
STOCK_OPT_MAX_SPREAD_PCT = 5.0           # (ask-bid)/mid, in percent
STOCK_OPT_MIN_OPEN_INTEREST_LOTS = 100   # open interest, in lots
STOCK_OPT_MIN_VOLUME_LOTS = 20           # traded volume today, in lots
STOCK_OPT_MAX_LOT_NOTIONAL_INR = 200000.0  # premium x lot_size; one lot must stay a small bet


def _first_float(d: dict, keys):
    for k in keys:
        if k in d:
            v = _to_float(d[k])
            if v is not None:
                return v
    return None


def parse_option_liquidity(quotes_response) -> dict:
    """Pure parser: best bid/ask, open interest and volume from a Kotak quotes
    response (list of dicts). Any field not found is None (never guessed)."""
    out = {"bid": None, "ask": None, "open_interest": None, "volume": None}
    if not isinstance(quotes_response, list) or not quotes_response or not isinstance(quotes_response[0], dict):
        return out
    d = quotes_response[0]
    out["bid"] = _first_float(d, ("bp", "best_bid", "bid", "bid_price"))
    out["ask"] = _first_float(d, ("sp", "best_ask", "ask", "ask_price", "offer"))
    depth = d.get("depth")
    if isinstance(depth, dict):
        for side, key in (("buy", "bid"), ("sell", "ask")):
            lvl = depth.get(side)
            if out[key] is None and isinstance(lvl, list) and lvl and isinstance(lvl[0], dict):
                out[key] = _to_float(lvl[0].get("price"))
    out["open_interest"] = _first_float(d, ("open_int", "oi", "open_interest", "openInterest"))
    out["volume"] = _first_float(d, ("last_volume", "volume", "v", "total_traded_volume", "ttv"))
    return out


def fetch_option_liquidity(contract: dict) -> dict:
    """Live liquidity snapshot for a resolved contract; all-None on any failure."""
    try:
        q = kotak_neo.quotes(
            [{"instrument_token": str(contract["instrument_token"]), "exchange_segment": contract["exchange_segment"]}],
            quote_type="all",
        )
        return parse_option_liquidity(q)
    except Exception:
        return {"bid": None, "ask": None, "open_interest": None, "volume": None}


def stock_option_tradable(contract, liquidity=None):
    """Pure screen. Returns (True, 'ok') or (False, reason). Fails CLOSED: a missing
    or non-positive contract field or liquidity field is a rejection, never a pass."""
    if not isinstance(contract, dict):
        return False, "no_contract"
    prem = _to_float(contract.get("premium"))
    lot = _to_float(contract.get("lot_size"))
    if prem is None or prem <= 0:
        return False, "premium_missing"
    if lot is None or lot <= 0:
        return False, "lot_size_missing"
    if prem < STOCK_OPT_MIN_PREMIUM_INR:
        return False, f"premium_below_min:{prem}<{STOCK_OPT_MIN_PREMIUM_INR}"
    if prem * lot > STOCK_OPT_MAX_LOT_NOTIONAL_INR:
        return False, f"lot_notional_too_large:{prem * lot:.0f}>{STOCK_OPT_MAX_LOT_NOTIONAL_INR:.0f}"
    liq = liquidity or {}
    bid, ask = _to_float(liq.get("bid")), _to_float(liq.get("ask"))
    oi, vol = _to_float(liq.get("open_interest")), _to_float(liq.get("volume"))
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return False, "bid_ask_missing_or_crossed"
    spread_pct = (ask - bid) / ((ask + bid) / 2.0) * 100.0
    if spread_pct > STOCK_OPT_MAX_SPREAD_PCT:
        return False, f"spread_too_wide:{spread_pct:.1f}%>{STOCK_OPT_MAX_SPREAD_PCT}%"
    if oi is None or oi < STOCK_OPT_MIN_OPEN_INTEREST_LOTS * lot:
        return False, f"open_interest_missing_or_low:{oi}"
    if vol is None or vol < STOCK_OPT_MIN_VOLUME_LOTS * lot:
        return False, f"volume_missing_or_low:{vol}"
    return True, "ok"
