"""B-1537: news add-on - market, sector and stock headline scores as an ADVISORY input for entry and exit.

Sources (RSS, no login, no API key): Moneycontrol, Economic Times Markets, Mint Markets for market/sector
headlines; Google News RSS (India edition) per stock, where Moneycontrol/ET/Mint/Business Standard/Reuters
items weigh 1.0 and every other publisher 0.6.

What it computes: each headline gets a lexicon score in [-1, 1] plus HARD event flags (fraud, SEBI action,
default, downgrade ... / order win, upgrade, buyback ...). Headlines are aggregated per scope (market, sector,
stock) with a 12-hour half-life recency decay and shrinkage, so a single headline can never read as +/-1.

SHADOW ONLY. entry_verdict()/exit_verdict() return what the add-on WOULD do; nothing in main.py's order paths
calls them. A rule that decides real-money entries or exits ships only after the user confirms it (CLAUDE.md
2026-11-06). Fail-open everywhere: no data, a blocked feed or a parse error returns "allow"/"hold".

State: the cache is a pure re-fetchable cache (in memory only, nothing to mirror to Upstash).
"""
import email.utils
import json
import os
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

import requests

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def _gn(query: str) -> str:
    return GOOGLE_NEWS_RSS.format(q=urllib.parse.quote_plus(query))


# Live probe 2026-11-10 09:45 IST (docs/news_probe.json): Moneycontrol's own RSS files return HTTP 200 but are frozen
# at Apr 2024, so Moneycontrol headlines are read through Google News site:moneycontrol.com (100 fresh items each).
MARKET_FEEDS = (
    ("moneycontrol", _gn("site:moneycontrol.com (nifty OR sensex OR stocks OR shares) when:1d")),
    ("moneycontrol", _gn("site:moneycontrol.com (banks OR pharma OR IT OR auto OR metal OR realty OR FMCG) stocks when:1d")),
    ("economictimes", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("economictimes", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"),
    ("livemint", "https://www.livemint.com/rss/markets"),
    ("livemint", "https://www.livemint.com/rss/companies"),
    ("business-standard", "https://www.business-standard.com/rss/markets-106.rss"),
    ("cnbctv18", "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/market.xml"),
    ("ndtv profit", "https://feeds.feedburner.com/ndtvprofit-latest"),
)
TRUSTED_PUBLISHERS = ("moneycontrol", "economictimes", "economic times", "livemint", "mint",
                      "business-standard", "business standard", "reuters", "cnbctv18", "cnbc tv18", "ndtv profit")
_PUBLISHER_ALIAS = {"moneycontrol": "moneycontrol", "economictimes": "economictimes", "economic times": "economictimes",
                    "livemint": "livemint", "mint": "livemint", "business-standard": "business-standard",
                    "business standard": "business-standard", "reuters": "reuters", "cnbctv18": "cnbctv18",
                    "cnbc tv18": "cnbctv18", "ndtv profit": "ndtvprofit"}
CONFIRM_MIN_PUBLISHERS = 2   # "confirmed": the same kind of hard event from at least 2 different trusted publishers
CONFIDENT_SCORE = 0.2        # "confident": overall stock score at least this far against the trade, no opposing hard event
UNTRUSTED_WEIGHT = 0.6
HALF_LIFE_HOURS = 12.0
MAX_AGE_HOURS = 48.0
CACHE_TTL_SECONDS = 600
MAX_FEED_BYTES = 2_000_000
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"

# Lexicon: phrase -> weight. Longer phrases are matched first and consumed, so "profit falls" is not also "profit".
POSITIVE = {
    "surge": 1, "surges": 1, "soar": 1, "soars": 1, "rally": 1, "rallies": 1, "jump": 1, "jumps": 1, "gain": 1,
    "gains": 1, "rise": 0.7, "rises": 0.7, "climbs": 0.7, "record high": 1.5, "all-time high": 1.5, "52-week high": 1.2,
    "upgrade": 1.5, "upgrades": 1.5, "upgraded": 1.5, "outperform": 1, "buy rating": 1.2, "target raised": 1.2,
    "raises target": 1.2, "beats estimates": 1.5, "beat estimates": 1.5, "profit rises": 1.2, "profit jumps": 1.5,
    "profit surges": 1.5, "profit up": 1, "strong results": 1.2, "order win": 1.5, "wins order": 1.5,
    "bags order": 1.5, "secures order": 1.5, "buyback": 1.2, "bonus issue": 1, "dividend": 0.5, "stake buy": 0.8,
    "approval": 0.8, "usfda nod": 1.2, "fii buying": 1, "fiis buy": 1, "rate cut": 1, "upper circuit": 1.5,
    "bullish": 1, "breakout": 0.8, "expansion": 0.5, "turnaround": 1,
}
NEGATIVE = {
    "plunge": 1, "plunges": 1, "crash": 1.5, "crashes": 1.5, "slump": 1, "slumps": 1, "tumble": 1, "tumbles": 1,
    "fall": 0.7, "falls": 0.7, "drops": 0.7, "slips": 0.7, "sinks": 1, "selloff": 1.2, "sell-off": 1.2,
    "52-week low": 1.2, "record low": 1.5, "downgrade": 1.5, "downgrades": 1.5, "downgraded": 1.5,
    "underperform": 1, "sell rating": 1.2, "target cut": 1.2, "cuts target": 1.2, "misses estimates": 1.5,
    "miss estimates": 1.5, "profit falls": 1.2, "profit drops": 1.2, "profit slumps": 1.5, "profit down": 1,
    "net loss": 1.2, "weak results": 1.2, "fraud": 2, "scam": 2, "probe": 1.2, "raid": 1.5, "raids": 1.5,
    "sebi bars": 2, "sebi ban": 2, "sebi order": 1.2, "penalty": 1, "fine": 0.6, "default": 2, "defaults": 2,
    "insolvency": 2, "bankruptcy": 2, "resigns": 1, "resignation": 1, "pledge": 1, "pledged": 1, "lawsuit": 1,
    "recall": 1, "usfda warning": 1.5, "warning letter": 1.5, "fii selling": 1, "fiis sell": 1, "rate hike": 1,
    "lower circuit": 1.5, "bearish": 1, "layoffs": 0.8, "block deal sale": 0.8, "stake sale": 0.6, "war": 1,
    "tariff": 0.8, "tariffs": 0.8,
    # B-2028 (user 2026-12-16, PSU bank sell-off on the Supreme Court pension ruling): soft words only, never hard.
    "falling": 0.7, "slide": 0.7, "slides": 0.7, "sliding": 0.7,
    "court ruling": 0.6, "adverse ruling": 1.2, "pension": 0.6, "pension burden": 1.2, "pension liability": 1.2,
    "headwind": 1, "headwinds": 1, "wiped out": 1.2, "wipes out": 1.2, "wiped off": 1.2, "wipes off": 1.2,
}
HARD_NEGATIVE = ("fraud", "scam", "sebi bars", "sebi ban", "default", "defaults", "insolvency", "bankruptcy",
                 "raid", "raids", "downgrade", "downgrades", "downgraded", "usfda warning", "warning letter",
                 "lower circuit", "misses estimates", "miss estimates")
HARD_POSITIVE = ("upgrade", "upgrades", "upgraded", "order win", "wins order", "bags order", "secures order",
                 "buyback", "beats estimates", "beat estimates", "upper circuit", "usfda nod")

# Headline keyword -> docs/sector_map.json sector name (yfinance sectors).
SECTOR_KEYWORDS = {
    # B-2028: PSU banks get their own news sector, so a PSU-only shock is not averaged away by private banks,
    # insurers and NBFCs. A PSU-bank headline counts for "PSU Banks" only, never for "Financial Services", so a
    # PSU-only shock never blocks private banks, insurers and NBFCs (market_and_sector_scores).
    "PSU Banks": ("psu bank", "psu banks", "psu banking", "psu lender", "psu lenders", "psb", "psbs", "public sector bank",
                  "public sector banks", "state-run bank", "state-run banks", "state-run lender", "state-run lenders",
                  "state-owned bank", "state-owned banks", "government bank", "government banks", "nifty psu bank"),
    "Financial Services": ("bank", "banks", "banking", "nbfc", "nbfcs", "lender", "lenders", "insurer", "insurers",
                           "insurance", "rbi", "bank nifty", "financials"),
    "Technology": ("it stocks", "it sector", "it firms", "software", "tech stocks", "nifty it", "it services"),
    "Healthcare": ("pharma", "pharmaceutical", "drugmaker", "drugmakers", "hospital", "hospitals", "healthcare",
                   "usfda"),
    "Consumer Cyclical": ("auto", "autos", "automobile", "automaker", "automakers", "two-wheeler", "ev makers",
                          "retail", "retailers", "hotel", "hotels", "nifty auto"),
    "Consumer Defensive": ("fmcg", "consumer staples", "nifty fmcg"),
    "Basic Materials": ("metal", "metals", "steel", "cement", "chemical", "chemicals", "aluminium", "copper",
                        "nifty metal", "mining"),
    "Energy": ("oil", "crude", "refiner", "refiners", "omc", "omcs", "gas", "coal", "energy stocks"),
    "Industrials": ("infra", "infrastructure", "capital goods", "defence", "defense", "railway", "railways",
                    "engineering", "shipbuilder", "shipbuilders", "logistics"),
    "Utilities": ("power", "utilities", "discom", "discoms", "renewable", "renewables"),
    "Real Estate": ("realty", "real estate", "developer", "developers", "housing"),
    "Communication Services": ("telecom", "telco", "telcos", "media", "5g"),
}
# B-2028: the news sector of these symbols is "PSU Banks" (docs/sector_map.json keeps "Financial Services" for the
# sector cap; this mapping is used by the news module only).
PSU_BANK_SYMBOLS = frozenset(s + ".NS" for s in ("SBIN", "PNB", "BANKBARODA", "CANBK", "UNIONBANK", "BANKINDIA",
                                                 "INDIANB", "IOB", "UCOBANK", "CENTRALBK", "MAHABANK", "PSB"))


def news_sector(symbol: str, base_sector: str = None):
    """B-2028: the news-module sector of a symbol: "PSU Banks" for a PSU bank, else its sector_map sector."""
    return "PSU Banks" if symbol in PSU_BANK_SYMBOLS else base_sector


MARKET_KEYWORDS = ("nifty", "sensex", "market", "markets", "d-street", "dalal street", "fii", "fiis", "dii",
                   "diis", "rupee", "gift nifty", "indices", "equities", "stocks")

_WORD = r"(?<![a-z0-9]){}(?![a-z0-9])"


def _compile(d):
    return [(re.compile(_WORD.format(re.escape(k))), k, w) for k, w in sorted(d.items(), key=lambda kv: -len(kv[0]))]


_POS, _NEG = _compile(POSITIVE), _compile(NEGATIVE)
_SECTOR_RE = {s: re.compile("|".join(_WORD.format(re.escape(k)) for k in sorted(ks, key=len, reverse=True)))
              for s, ks in SECTOR_KEYWORDS.items()}
_FOREIGN_RE = re.compile(r"(?<![a-z])(wall street|nasdaq|dow jones|s&p 500|asian (?:stocks|markets|shares)|european|us stocks|kospi|nikkei|hang seng)(?![a-z])")
_MARKET_RE = re.compile("|".join(_WORD.format(re.escape(k)) for k in sorted(MARKET_KEYWORDS, key=len, reverse=True)))


# B-1759 (user 2026-11-27 "avoid false positives in future"): "IRCTC scam case: Delhi HC upholds charges against
# Lalu Prasad..." is a court case against politicians that carries the company's name, not adverse company news.
# A scam/fraud word is read as a case name (weight 0.3, never a hard event) only when the headline is about court
# proceedings AND says nothing about the company itself (its shares, regulator, books, promoters or management).
CASE_NAME_WORDS = ("scam", "fraud")
CASE_NAME_WEIGHT = 0.3
_LEGAL_CASE_RE = re.compile(_WORD.format(r"(?:high court|supreme court|special court|cbi court|court|hc|sc|charges"
                                         r"|chargesheet|charge sheet|framing of charges|pleas?|bail|trial|accused"
                                         r"|hearing|verdict|acquitt?ed|convicted|discharge)"))
_COMPANY_IMPACT_RE = re.compile(_WORD.format(r"(?:shares?|stocks?|scrip|sebi|nse|bse|exchange|auditors?|audit"
                                             r"|accounts?|accounting|books|promoters?|management|ceo|md|cfo|cmd"
                                             r"|chairman|directors?|board|investors?|shareholders?|results|earnings"
                                             r"|probe into|raids? (?:on|at)|company|firm|ltd|limited)"))


def is_case_name_headline(title: str) -> bool:
    """B-1759: True when a scam/fraud word names a court case about people, not an event at the company."""
    t = " " + re.sub(r"\s+", " ", (title or "").lower()) + " "
    return bool(_LEGAL_CASE_RE.search(t)) and not _COMPANY_IMPACT_RE.search(t)


def score_headline(title: str) -> dict:
    """Lexicon score of one headline: {"score": -1..1, "hard_neg": [...], "hard_pos": [...], "hits": n}."""
    t = " " + re.sub(r"\s+", " ", (title or "").lower()) + " "
    case_name = is_case_name_headline(title)
    soft = set()  # B-1759: phrases read as a case name, never hard
    hits = []  # (phrase, signed weight)
    for rx_list, sign in ((_NEG, -1.0), (_POS, 1.0)):
        for rx, phrase, w in rx_list:
            if rx.search(t):
                if sign < 0 and case_name and phrase in CASE_NAME_WORDS:
                    w = CASE_NAME_WEIGHT
                    soft.add(phrase)
                hits.append((phrase, sign * w))
                t = rx.sub(" _ ", t)  # consume, so a shorter phrase inside it is not counted again
    pos = sum(w for _, w in hits if w > 0)
    neg = -sum(w for _, w in hits if w < 0)
    score = (pos - neg) / (pos + neg) if (pos + neg) > 0 else 0.0
    return {"score": round(score, 3), "hits": len(hits),
            "hard_neg": [p for p, w in hits if w < 0 and p in HARD_NEGATIVE and p not in soft],
            "hard_pos": [p for p, w in hits if w > 0 and p in HARD_POSITIVE]}


def parse_rss(xml_text: str, default_source: str = "") -> list:
    """RSS 2.0 -> [{"title", "ts" (epoch seconds or None), "source", "link"}]. Bad or hostile XML -> []."""
    if not xml_text or "<!ENTITY" in xml_text or len(xml_text) > MAX_FEED_BYTES:
        return []
    try:
        root = ET.fromstring(xml_text.strip())
    except Exception:
        return []
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        if not title:
            continue
        ts = None
        try:
            ts = email.utils.parsedate_to_datetime((it.findtext("pubDate") or "").strip()).timestamp()
        except Exception:
            pass
        src = it.find("source")
        source = ((src.text or "") + " " + (src.get("url") or "")).strip() if src is not None else default_source
        out.append({"title": title, "ts": ts, "source": source or default_source, "link": (it.findtext("link") or "").strip()})
    return out


def _source_weight(source: str) -> float:
    s = (source or "").lower()
    return 1.0 if any(p in s for p in TRUSTED_PUBLISHERS) else UNTRUSTED_WEIGHT


def publisher_of(source: str):
    """Canonical trusted publisher name for a source string, or None for an untrusted one."""
    s = (source or "").lower()
    return next((v for k, v in _PUBLISHER_ALIAS.items() if k in s), None)


def confirmation(stock: dict, direction: str) -> dict:
    """Is the stock news against a trade in `direction` CONFIRMED (>= CONFIRM_MIN_PUBLISHERS different trusted
    publishers report a hard event against it) and CONFIDENT (score at least CONFIDENT_SCORE against it and no hard
    event in the trade's favour)? Only actionable=True may ever change a real order."""
    short = direction == "short"
    against = (stock.get("hard_pos") if short else stock.get("hard_neg")) or []
    favour = (stock.get("hard_neg") if short else stock.get("hard_pos")) or []
    pubs = sorted({h[2] for h in against if len(h) > 2 and h[2]})
    confirmed = len(pubs) >= CONFIRM_MIN_PUBLISHERS
    confident = bool(against) and not favour and (1.0 if short else -1.0) * float(stock.get("score") or 0) >= CONFIDENT_SCORE
    return {"confirmed": confirmed, "confident": confident, "actionable": confirmed and confident, "publishers": pubs,
            "event": against[0][0] if against else None, "headline": against[0][1] if against else None}


def aggregate(items: list, now: float = None) -> dict:
    """Recency-weighted score over headlines. Undated items count as 6h old; items older than MAX_AGE_HOURS drop.
    Shrinkage (+1 in the denominator) keeps one lone headline from reading as +/-1."""
    now = time.time() if now is None else now
    num = den = 0.0
    n = 0
    hard_neg, hard_pos, top = [], [], []
    neg_pubs, pos_pubs = set(), set()
    for it in items:
        age_h = 6.0 if it.get("ts") is None else max(0.0, (now - it["ts"]) / 3600.0)
        if age_h > MAX_AGE_HOURS:
            continue
        sc = score_headline(it["title"])
        w = _source_weight(it.get("source")) * 0.5 ** (age_h / HALF_LIFE_HOURS)
        n += 1
        num += w * sc["score"]
        den += w
        if sc["hits"]:
            top.append((abs(w * sc["score"]) + (10 if (sc["hard_neg"] or sc["hard_pos"]) and _source_weight(it.get("source")) >= 1.0 else 0),
                        {"title": it["title"], "score": sc["score"], "age_h": round(age_h, 1), "ts": it.get("ts"),
                         "source": (it.get("source") or "")[:40], "link": (it.get("link") or "")[:300],
                         "hard": (sc["hard_neg"] + sc["hard_pos"])[:2]}))
        if _source_weight(it.get("source")) >= 1.0:  # a hard event counts only from a trusted publisher
            pub = publisher_of(it.get("source"))
            if sc["score"] < 0 and pub:
                neg_pubs.add(pub)  # B-2028: trusted publishers carrying a negative headline (sector signal)
            elif sc["score"] > 0 and pub:
                pos_pubs.add(pub)
            if it.get("subject"):  # B-1928: multi-company headline -> only this stock's own clause carries hard events
                sc = score_headline(it["subject"])
            hard_neg += [(p, it["title"], pub) for p in sc["hard_neg"]]
            hard_pos += [(p, it["title"], pub) for p in sc["hard_pos"]]
    top.sort(key=lambda x: -x[0])
    return {"score": round(num / (den + 1.0), 3) if n else 0.0, "n": n,
            "hard_neg": hard_neg[:12], "hard_pos": hard_pos[:12], "top": [t for _, t in top[:6]],
            "neg_pubs": sorted(neg_pubs), "pos_pubs": sorted(pos_pubs)}


_cache: dict = {}
_lock = threading.Lock()


def _fetch(url: str) -> str:
    try:
        r = requests.get(url, headers={"User-Agent": _UA}, timeout=10, stream=True)
        if r.status_code != 200:
            return ""
        return r.raw.read(MAX_FEED_BYTES + 1, decode_content=True).decode(r.encoding or "utf-8", "replace")
    except Exception:
        return ""


def _cached(key, loader):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]
    val = loader()
    with _lock:
        _cache[key] = (now, val)
    return val


_warming: set = set()


def warm_in_background(key, fn) -> bool:
    """B-1918: refresh a cached feed on its own thread when it is missing or older than the cache time; one at a time per key."""
    with _lock:
        hit = _cache.get(key)
        if key in _warming or (hit and time.time() - hit[0] < CACHE_TTL_SECONDS):
            return False
        _warming.add(key)

    def run():
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            print(f"[NEWS] background read of {key} failed: {e}")
        finally:
            with _lock:
                _warming.discard(key)
    threading.Thread(target=run, daemon=True, name=f"news-warm-{key}").start()
    return True


def market_items() -> list:
    def load():
        seen, out = set(), []
        for src, url in MARKET_FEEDS:
            for it in parse_rss(_fetch(url), src):
                k = it["title"].lower()
                if k not in seen:
                    seen.add(k)
                    out.append(it)
        return out
    return _cached("market", load)


_names_cache = None
_NAME_NOISE = re.compile(r"\b(limited|ltd\.?|the|company|co\.?|corporation|corp\.?|\(india\)|india|industries|enterprises|holdings)\b", re.I)
# B-2112: a one-word short name (or ticker) that is also a plain English word says nothing about the company ("Oil prices
# jump" is not Oil India): the short name keeps its second word, and such a ticker counts only in capitals.
_PLAIN_WORDS = frozenset((
    "oil coal solar future standard engineers cements deep man urban premier supreme global delta max empire excel coastal "
    "pacific amber page wheels graphite pesticides insecticides platinum dollar rain sail odyssey singer responsive").split())


def _full_name(raw: str) -> str:
    """The listed name without a leading "The" and a trailing "Limited" / "Ltd"."""
    return re.sub(r"\s+", " ", re.sub(r"\s*\b(limited|ltd\.?)\s*$", "", re.sub(r"^the\s+", "", raw.strip(), flags=re.I), flags=re.I)).strip()


def company_name(symbol: str):
    """Short company name from docs/company_names.json (NSE EQUITY_L.csv, built by scripts/build_company_names.py);
    None when the file or the symbol is missing (the ticker alone is then used)."""
    global _names_cache
    if _names_cache is None:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "company_names.json")) as fh:
                _names_cache = json.load(fh).get("names", {})
        except Exception:
            _names_cache = {}
    raw = _names_cache.get(symbol)
    if not raw:
        return None
    short = re.sub(r"\s+", " ", re.sub(r"\(\s*\)", " ", _NAME_NOISE.sub(" ", raw))).strip(" .,&-")  # B-1928: "( )" left by "(India)"
    full = _full_name(raw)
    if short.lower().endswith(" of"):  # B-2112: "Bank of" (Bank of India) matched every "Bank of ..." headline
        return full
    if short.lower() in _PLAIN_WORDS and " " in full:  # B-2112: "Oil" -> "Oil India"
        return " ".join(full.split()[:2])
    return short or raw


def stock_query(symbol: str, name: str = None) -> str:
    base = symbol.split(".")[0]
    who = f'("{name}" OR "{base}")' if name and name.lower() != base.lower() else f'"{base}"'
    return f"{who} (share OR stock OR shares) when:2d"


_other_names_cache: dict = {}


def _other_names_with_word(symbol: str, word: str) -> list:
    """B-1828: short names of OTHER listed companies that contain `word` as a whole word (INDIGO -> "indigo paints")."""
    if (symbol, word) not in _other_names_cache:
        company_name(symbol)  # loads _names_cache
        rx = re.compile(_WORD.format(re.escape(word)))
        out = []
        for sym in (_names_cache or {}):
            if sym == symbol:
                continue
            n = (company_name(sym) or "").lower()
            if n and n != word and rx.search(n):
                out.append(n)
        _other_names_cache[(symbol, word)] = out
    return _other_names_cache[(symbol, word)]


# B-2112: well-known bodies that are not listed but hold a listed company's name ("Reserve Bank of India" is not Bank of India).
_UNLISTED_LOOKALIKES = ("reserve bank of india", "development bank of india", "import bank of india", "exim bank of india")
_longer_names_cache: dict = {}
_name_forms = None  # [(symbol, {short name, full name})], lower case, built once


def _all_name_forms() -> list:
    global _name_forms
    if _name_forms is None:
        company_name("_")  # loads _names_cache
        _name_forms = [(sym, {(company_name(sym) or "").lower(), _full_name(raw).lower()})
                       for sym, raw in (_names_cache or {}).items()]
    return _name_forms


def _longer_names(symbol: str, word: str) -> list:
    """B-2112 (2026-12-22, BANKINDIA shorted on Bank of Maharashtra's fraud news): phrases that hold `word` but name ANOTHER
    company: `word` plus the next word of that company's name ("adani energy", so the usual shortened form is caught too), or
    the word before it ("aditya birla"). A phrase that is also part of this stock's own full name is replaced by the other
    company's whole name."""
    if (symbol, word) not in _longer_names_cache:
        company_name(symbol)  # loads _names_cache
        own = _full_name((_names_cache or {}).get(symbol) or "").lower()
        rx = re.compile(_WORD.format(re.escape(word)))
        out = {x for x in _UNLISTED_LOOKALIKES if x != word and rx.search(x)}
        for sym, forms in _all_name_forms():
            if sym == symbol:
                continue
            for full in forms:
                m = rx.search(full) if word in full else None
                if not m or full in (word, own):
                    continue
                near = (re.search(r"([a-z0-9][a-z0-9.\-]*)\s+$", full[:m.start()]) if m.start() else
                        re.match(r"\s+([a-z0-9][a-z0-9.\-]*)", full[m.end():]))
                phrase = full
                if near and near.group(1) not in ("and", "of", "the"):
                    phrase = f"{near.group(1)} {word}" if m.start() else f"{word} {near.group(1)}"
                    if re.search(_WORD.format(re.escape(phrase)), own):
                        phrase = full
                out.add(phrase)
        _longer_names_cache[(symbol, word)] = sorted(out, key=len, reverse=True)
    return _longer_names_cache[(symbol, word)]


def _own_mentions(title: str, symbol: str, name: str = None):
    """B-2112: (own, other). own = (start, end) of every place where `title` names THIS stock by short name or ticker;
    other = the places where the same words are part of another company's name."""
    title = title or ""
    low = title.lower()
    tick = symbol.split(".")[0].lower()
    own, other = [], []
    for word in dict.fromkeys(((name or "").lower(), tick)):
        if len(word) < 3:
            continue
        spans = [(m.start(), m.end()) for m in re.finditer(_WORD.format(re.escape(word)), low)]
        if word == tick and word != (name or "").lower() and word in _PLAIN_WORDS:
            spans = [(x, y) for x, y in spans if title[x:y].isupper()]
        if not spans:
            continue
        longer = [(m.start(), m.end()) for ph in _longer_names(symbol, word)
                  for m in re.finditer(_WORD.format(re.escape(ph)), low)]
        other += longer
        spans = [(x, y) for x, y in spans if not any(lx <= x and y <= ly for lx, ly in longer)]
        # B-1828: a ticker-only match never counts when the headline also names another company that contains the ticker word.
        if word == tick and not own and any(re.search(_WORD.format(re.escape(o)), low) for o in _other_names_with_word(symbol, tick)):
            continue
        own += spans
    return own, other


def is_relevant(title: str, symbol: str, name: str = None) -> bool:
    """A stock headline counts only if it names the stock: the ticker as a whole word, or the short company name, and not
    as part of another company's name (B-1828 for the ticker, B-2112 for both)."""
    return bool(_own_mentions(title, symbol, name)[0])


_all_names_rx = None
_SEP_ONLY = re.compile(r"^(?:[\s,&/]|and)*$")


def _company_mentions(title: str):
    """B-1928: (start, end, lowercase name) of every listed company named in `title`. A one-word name counts only
    when the title capitalises it (so "future" or "skipper" as plain words do not split a headline)."""
    global _all_names_rx
    if _all_names_rx is None:
        company_name("_")  # loads _names_cache
        names = sorted({(company_name(s) or "").lower() for s in (_names_cache or {})} - {""}, key=len, reverse=True)
        names = [x for x in names if len(x) >= 4]
        _all_names_rx = re.compile(_WORD.format("(?:" + "|".join(re.escape(x) for x in names) + ")")) if names else False
    if not _all_names_rx:
        return []
    low = title.lower()
    out = []
    for m in _all_names_rx.finditer(low):
        nm = m.group(0)
        if " " not in nm and not title[m.start()].isupper():
            continue
        out.append((m.start(), m.end(), nm))
    return out


def subject_text(title: str, symbol: str, name: str = None) -> str:
    """B-1928 (2026-12-08, BHARATFORG short covered on "Data Patterns hits 10% upper circuit, Bharat Forge, BEML rally
    on ... project win"): the part of a multi-company headline that is about THIS stock. The headline is cut at every
    company named in it; names joined only by commas / "and" / "&" share one clause (a list of companies), and a clause
    runs to the next company that is not in its list. Returns the clauses holding this stock's name or ticker, or the
    whole title when only this stock (or no other listed company) is named. Hard events are read from this text only,
    so an event of another company in the same headline never opens or exits this stock."""
    title = title or ""
    name = (name or company_name(symbol) or "").lower()
    low = title.lower()
    own, other = _own_mentions(title, symbol, name)  # B-2112: "Adani Energy" is not Adani Enterprises' own mention
    if not own:
        return title
    ments = [(a, b, True) for a, b in own] + [(a, b, False) for a, b in other]
    for a, b, nm in _company_mentions(title):
        if not any(a < ob and oa < b for oa, ob in own) and not (name and nm in name):
            ments.append((a, b, False))
    if all(m[2] for m in ments):
        return title
    ments.sort()
    groups = []  # [start, end, has_own]
    for a, b, mine in ments:
        if groups and (a <= groups[-1][1] or _SEP_ONLY.match(low[groups[-1][1]:a])):
            groups[-1][1] = max(groups[-1][1], b)
            groups[-1][2] = groups[-1][2] or mine
        else:
            groups.append([a, b, mine])
    parts = []
    for i, (a, _b, mine) in enumerate(groups):
        if mine:
            start = 0 if i == 0 else a
            end = groups[i + 1][0] if i + 1 < len(groups) else len(title)
            parts.append(title[start:end].strip(" ,;:-"))
    return " ... ".join(p for p in parts if p) or title


def stock_items(symbol: str, name: str = None) -> list:
    name = name or company_name(symbol)

    def load():
        out = []
        for it in parse_rss(_fetch(_gn(stock_query(symbol, name))), "google-news"):
            if is_relevant(it["title"], symbol, name):
                sub = subject_text(it["title"], symbol, name)
                if sub != it["title"]:
                    it["subject"] = sub  # B-1928: hard events are read from this stock's own clause only
                out.append(it)
        return out
    return _cached(("stock", symbol), load)


def feed(limit: int = 80, now: float = None) -> list:
    """The market headlines currently in the cache, newest first, each with its own score, hard events and the
    scopes it counted towards (market / sector names). For display: shows exactly what the module read."""
    now = time.time() if now is None else now
    out = []
    for it in market_items():
        if it.get("ts") is None or now - it["ts"] > MAX_AGE_HOURS * 3600:
            continue
        t = " " + it["title"].lower() + " "
        sc = score_headline(it["title"])
        scopes = (["market"] if _MARKET_RE.search(t) else []) + (
            [] if _FOREIGN_RE.search(t) else [s_ for s_, rx in _SECTOR_RE.items() if rx.search(t)
                                              and not (s_ == "Financial Services" and _SECTOR_RE["PSU Banks"].search(t))])  # B-2028
        out.append({"title": it["title"], "ts": it["ts"], "age_h": round((now - it["ts"]) / 3600, 1),
                    "source": (it.get("source") or "")[:40], "link": (it.get("link") or "")[:300], "score": sc["score"],
                    "hard": (sc["hard_neg"] + sc["hard_pos"])[:2], "scopes": scopes})
    out.sort(key=lambda x: -x["ts"])
    return out[:limit]


def market_and_sector_scores(items: list = None, now: float = None) -> dict:
    items = market_items() if items is None else items
    mk = [it for it in items if _MARKET_RE.search(" " + it["title"].lower() + " ")]
    sectors = {}
    for sec, rx in _SECTOR_RE.items():
        sub = [it for it in items if rx.search(" " + it["title"].lower() + " ")
               and not _FOREIGN_RE.search(it["title"].lower())  # overseas headlines never score an Indian sector
               and not (sec == "Financial Services" and _SECTOR_RE["PSU Banks"].search(" " + it["title"].lower() + " "))]
        if sub:
            sectors[sec] = aggregate(sub, now)
    return {"market": aggregate(mk, now), "sectors": sectors, "headlines": len(items)}


SECTOR_BLOCK_SCORE = 0.4      # B-2028: sector score at or beyond +/-this ...
SECTOR_BLOCK_MIN_N = 3        # ... over at least this many sector headlines ...
SECTOR_BLOCK_MIN_PUBS = 2     # ... with headlines that way from at least this many different trusted publishers


def sector_signal(sec: dict, sector: str = ""):
    """B-2028 (user 2026-12-16): confirmed sector news -> {"direction": "bear"|"bull", "reason"} or None.
    bear: score <= -SECTOR_BLOCK_SCORE over >= SECTOR_BLOCK_MIN_N headlines with negative headlines from
    >= SECTOR_BLOCK_MIN_PUBS different trusted publishers; bull: the mirror. The bot then (main.py) exits its own
    intraday and swing positions in that sector against the news, blocks new entries against it for the IST day,
    and lets triggers in the news direction trade as normal."""
    if not sec or int(sec.get("n") or 0) < SECTOR_BLOCK_MIN_N:
        return None
    score = float(sec.get("score") or 0)
    for direction, ok, pubs in (("bear", score <= -SECTOR_BLOCK_SCORE, sec.get("neg_pubs") or []),
                                ("bull", score >= SECTOR_BLOCK_SCORE, sec.get("pos_pubs") or [])):
        if ok and len(pubs) >= SECTOR_BLOCK_MIN_PUBS:
            sign = -1 if direction == "bear" else 1
            top = next((t["title"] for t in (sec.get("top") or []) if sign * float(t.get("score") or 0) > 0), "")
            return {"direction": direction,
                    "reason": (f"confirmed {'negative' if sign < 0 else 'positive'} sector news ({sector}): score "
                               f"{sec['score']} over {sec['n']} headlines, {', '.join(pubs[:4])} - {top[:90]}")}
    return None


def sector_block(sec: dict, sector: str = ""):
    """B-2028: the reason when the sector news is confirmed NEGATIVE (blocks new longs), else None."""
    sig = sector_signal(sec, sector)
    return sig["reason"] if sig and sig["direction"] == "bear" else None


STOCK_AVOID_SCORE = 0.5   # |stock score| at or beyond this, against the trade direction, with >= 2 headlines
STOCK_AVOID_MIN_N = 2


def entry_verdict(symbol: str, direction: str, sector: str = None, stock: dict = None, ms: dict = None) -> dict:
    """SHADOW verdict for a NEW entry. action: "allow" | "avoid" (stock-level news against the direction) |
    "caution" (sector or market against it; never an avoid on its own). No data -> "allow"."""
    try:
        stock = aggregate(stock_items(symbol)) if stock is None else stock
        ms = market_and_sector_scores() if ms is None else ms
    except Exception as e:
        return {"action": "allow", "reason": f"news unavailable ({e}); fail-open"}
    sign = -1.0 if direction == "short" else 1.0
    against = stock["hard_neg"] if sign > 0 else stock["hard_pos"]
    sec = (ms.get("sectors") or {}).get(sector) if sector else None
    out = {"action": "allow", "reason": "no adverse news", "stock": stock, "sector": sec, "market": ms.get("market")}
    if against:
        out.update(action="avoid", reason=f"hard {'negative' if sign > 0 else 'positive'} stock news: {against[0][0]!r} - {against[0][1][:90]}")
    elif stock["n"] >= STOCK_AVOID_MIN_N and sign * stock["score"] <= -STOCK_AVOID_SCORE:
        out.update(action="avoid", reason=f"stock news score {stock['score']} over {stock['n']} headlines is against a {direction}")
    elif sec and sec["n"] >= 3 and sign * sec["score"] <= -0.4:
        out.update(action="caution", reason=f"sector {sector!r} news score {sec['score']} over {sec['n']} headlines")
    elif out["market"] and out["market"]["n"] >= 5 and sign * out["market"]["score"] <= -0.4:
        out.update(action="caution", reason=f"market news score {out['market']['score']} over {out['market']['n']} headlines")
    return out


def exit_verdict(symbol: str, direction: str, stock: dict = None) -> dict:
    """SHADOW verdict for an OPEN position. action: "hold" | "tighten" (hard adverse stock event: raise the
    stop / book profit sooner). Never loosens a stop and never exits by itself. No data -> "hold"."""
    try:
        stock = aggregate(stock_items(symbol)) if stock is None else stock
    except Exception as e:
        return {"action": "hold", "reason": f"news unavailable ({e}); fail-open"}
    against = stock["hard_pos"] if direction == "short" else stock["hard_neg"]
    if against:
        return {"action": "tighten", "reason": f"hard adverse stock news: {against[0][0]!r} - {against[0][1][:90]}", "stock": stock}
    return {"action": "hold", "reason": "no hard adverse news", "stock": stock}


if __name__ == "__main__":  # live probe: python3 news_signals.py RELIANCE.NS TCS.NS
    import json
    import sys
    for src, url in MARKET_FEEDS:
        print(f"feed {src:14s} items={len(parse_rss(_fetch(url), src)):3d} {url}")
    ms_ = market_and_sector_scores()
    print(json.dumps({"market": ms_["market"], "sectors": {k: (v["score"], v["n"]) for k, v in ms_["sectors"].items()}}, indent=1))
    for sym in sys.argv[1:]:
        print(sym, json.dumps(entry_verdict(sym, "long", ms=ms_), indent=1)[:1500])


# B-1864 (user 2026-12-03: NSE's revised closing auction from 07-Dec-2026 "should come to you from view 5. Why has it
# not reached you?"). View 5 scored only the newest market headlines (48 h) for sentiment; an exchange or regulator
# RULE change (session timings, closing auction, expiry, lot size, margin, charges, holidays) announced weeks ahead
# was never looked for, kept, or handed on. These feeds look for it directly, keep 45 days, and /market-rule-news
# flags each headline not yet reviewed (docs/market_rule_news_seen.json) so the daily review must act on it.
RULE_FEEDS = tuple(("google", _gn(q)) for q in (
    '(NSE OR BSE OR SEBI) (circular OR "new rules" OR "rule change" OR revises OR "with effect from") '
    '(trading OR timings OR "closing auction" OR "F&O" OR derivatives OR expiry OR margin OR settlement) when:30d',
    '("closing auction" OR "pre-open session" OR "market timings" OR "trading hours" OR "trading session") '
    '(NSE OR BSE OR SEBI) when:30d',
    '(SEBI OR NSE OR BSE) ("lot size" OR "weekly expiry" OR "expiry day" OR "position limit" OR "peak margin" OR '
    '"price band" OR "circuit filter" OR "intraday leverage") when:30d',
    '(STT OR "securities transaction tax" OR "transaction charges" OR "stamp duty" OR "exchange charges") '
    '(F&O OR equity OR delivery OR intraday) (hike OR change OR revised) when:30d',
    'MCX ("trading hours" OR timings OR circular OR "new rules" OR "lot size" OR expiry) when:30d',
    '("market holiday" OR "trading holiday" OR "special trading session" OR "mock trading" OR "muhurat trading") '
    '(NSE OR BSE OR MCX) when:30d',
    # B-1882 (user 2026-12-07 "u did not consider the mock drill of Saturday ... why not captured in news section"):
    # the 05-Dec-2026 NSE mock session (closing auction + NEAT 7.9.2 test) was headlined as a "mock session" / drill,
    # never "mock trading"; neither the query nor the topic words matched it.
    '("mock session" OR "mock drill" OR "mock test" OR "contingency drill" OR "DR drill" OR "disaster recovery" OR '
    '"live trading session" OR "DR site") (NSE OR BSE OR MCX) when:30d',
))
_RULE_BODY_RE = re.compile(r"(?<![a-z])(nse|bse|sebi|mcx|exchange|exchanges|regulator|kotak|f&o|derivatives|stt|securities transaction tax)(?![a-z])")
RULE_TOPICS = {
    "session_timings": ("closing auction", "pre-open", "pre open", "market timings", "trading hours", "trading timings",
                        "trading session", "session timings", "extends trading", "trading time", "post-close",
                        "close at", "3:30", "3:45", "3:15", "9:15"),
    "expiry_settlement": ("expiry", "settlement", "vwap", "t+0", "t+1"),
    "contract_specs": ("lot size", "position limit", "contract size", "strike interval", "weekly options",
                       "weekly expiry", "derivatives framework", "f&o rules", "f&o framework", "new f&o"),
    "margin_leverage": ("margin", "leverage", "mtf", "pledge", "upfront"),
    "orders_bands": ("price band", "circuit", "stop loss order", "stop-loss order", "sl order", "order types",
                     "algo", "api trading", "order-to-trade"),
    "charges": ("stt", "securities transaction tax", "transaction charge", "stamp duty", "brokerage", "gst on"),
    "holidays": ("holiday", "special trading session", "special session", "mock trading", "muhurat",
                 "mock session", "mock drill", "mock test", "contingency drill", "dr drill", "disaster recovery",
                 "live trading session", "dr site"),  # B-1882
}
_RULE_TOPIC_RE = {k: re.compile("|".join(_WORD.format(re.escape(w)) for w in sorted(ws, key=len, reverse=True)))
                  for k, ws in RULE_TOPICS.items()}
_RULE_CHANGE_RE = re.compile(r"(?<![a-z])(circular|new rules?|rule changes?|revis\w*|changes?|changing|extends?|extended|"
                             r"effective|from (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d)|w\.?e\.?f|"
                             r"introduc\w*|launch\w*|implement\w*|scrap\w*|hike[sd]?|cut|raises?|reduc\w*|"
                             r"proposes?|approves?|mandat\w*|announc\w*|conduct\w*|schedul\w*|framework|to start|to begin|will|"
                             r"to hold|holds|on saturday|on sunday|mock|drills?)(?![a-z])")  # B-1882: mock/special sessions
RULE_MAX_AGE_DAYS = 45


def rule_topics(title: str) -> list:
    """Rule-change topics a headline is about; [] when it is not about an exchange/regulator rule change."""
    t = " " + (title or "").lower() + " "
    if not _RULE_BODY_RE.search(t) or not _RULE_CHANGE_RE.search(t):
        return []
    return [k for k, rx in _RULE_TOPIC_RE.items() if rx.search(t)]


def rule_key(title: str) -> str:
    """Stable dedupe key for a rule headline (publisher suffix and punctuation dropped)."""
    t = re.sub(r"\s+-\s+[^-]{2,40}$", "", (title or "").strip().lower())
    return re.sub(r"[^a-z0-9&+:]+", " ", t).strip()[:140]


def rule_items(now: float = None, stale_ok: bool = False) -> list:
    """Exchange/regulator rule-change headlines from RULE_FEEDS plus the market feeds, newest first, at most
    RULE_MAX_AGE_DAYS old: [{"title", "key", "ts", "age_d", "source", "link", "topics"}]. Read-only, cached."""
    now = time.time() if now is None else now

    def load():
        seen, out = set(), []
        for src, url in RULE_FEEDS:
            for it in parse_rss(_fetch(url), src):
                k = rule_key(it["title"])
                if k and k not in seen:
                    seen.add(k)
                    out.append(it)
        return out
    with _lock:
        old = _cache.get("rules"), _cache.get("market")
    if stale_ok and all(old):  # B-1918: an older copy answers at once, the feeds are read again behind it
        warm_in_background("rules", rule_items)
        raw, market = list(old[0][1]), list(old[1][1])
    else:
        raw, market = list(_cached("rules", load)), market_items()
    have = {rule_key(i["title"]) for i in raw}
    raw += [i for i in market if rule_key(i["title"]) not in have]
    out, keys = [], set()
    for it in raw:
        topics = rule_topics(it["title"])
        k = rule_key(it["title"])
        if not topics or k in keys or it.get("ts") is None or now - it["ts"] > RULE_MAX_AGE_DAYS * 86400:
            continue
        keys.add(k)
        out.append({"title": it["title"], "key": k, "ts": it["ts"], "age_d": round((now - it["ts"]) / 86400, 1),
                    "source": (it.get("source") or "")[:40], "link": (it.get("link") or "")[:300], "topics": topics})
    out.sort(key=lambda x: -x["ts"])
    return out
