"""B-2164: dated history of CEO / MD / CFO / statutory-auditor exits from NSE's corporate announcements, read-only, research only.
Source: www.nseindia.com/api/corporate-announcements?index=equities&from_date=..&to_date=..  (cookies from the site's own page).
Keeps only announcements about one of these roles leaving, with role, kind and NSE's time. kind: `named` = retirement, end of
term, death, or a successor named in the same text; `sudden` = every other exit. The split is by words, so `text` is kept.
Asks 3 days at a time, newest first, only days not covered yet, inside a time budget; the next run resumes. A window that fails
stays open and is asked again. With --publish the result is release asset officer_exits.json.gz of market-data-v1, no commit.
--what results (B-437) keeps the dates of quarterly results instead (role and kind `results`, no text), as results_dates.json.gz.
Usage: python3 scripts/officer_exits_collect.py [--publish] [--what officers|results] [--start 2021-01-01] [--out F]"""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scripts.fii_dii_collect import nse_session_get  # noqa: E402
from scripts.market_history_collect import ReleaseStore, asof_day  # noqa: E402

ASSET = "officer_exits.json.gz"
RESULTS_ASSET = "results_dates.json.gz"
PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
API = "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}"
WINDOW, BUDGET_S, MAX_FAILS = 3, 480, 4
EXIT = re.compile(r"\b(resign\w*|step(?:ped|ping|s)? down|ceas(?:ed|es|ing|e) to be|cessation|relinquish\w*|quit(?:s|ting)?|vacat\w*|remov(?:ed|al))\b", re.I)
ROLES = (("auditor", r"statutory auditors?|auditors? of the company|resignation of (?:the )?auditors?"),
         ("cfo", r"\bcfo\b|chief financial officer"), ("ceo", r"\bceo\b|chief executive"), ("md", r"managing director|\bmd\b"))
OTHER_AUDITOR = re.compile(r"(internal|secretarial|cost) auditors?", re.I)
NAMED = re.compile(r"retire\w*|superannuat\w*|(?:completion|expiry|end) of (?:his|her|their|the)?\s*(?:term|tenure)|demise|passed away|death|"
                   r"in (?:his|her|their) place|successor|appoint\w* .{0,80}(?:in place|as (?:the )?(?:new )?(?:ceo|cfo|chief|managing|statutory))", re.I)


def classify(text):
    """(role, kind) or None. The most specific role named near the exit word wins; a non-executive or company-secretary exit is None."""
    m = EXIT.search(text or "")
    if not m:
        return None
    near = text[max(0, m.start() - 160):m.end() + 200]
    for role, pat in ROLES:
        if re.search(pat, OTHER_AUDITOR.sub("", near) if role == "auditor" else near, re.I):
            return role, "named" if NAMED.search(text) else "sudden"
    return None


RESULTS = re.compile(r"(?:un-?audited|audited|quarterly|annual|standalone|consolidated)?\s*financial results?\b", re.I)
NOT_YET = re.compile(r"intimation|will be held|is scheduled|to be held|to consider|trading window|newspaper|advertisement|clarification|conference call|"
                     r"earnings call|investor (?:meet|presentation)|transcript", re.I)


def results(text):
    """("results", "results") when the announcement gives out financial results; an invitation to the meeting, a newspaper copy or a
    call transcript is None."""
    return ("results", "results") if RESULTS.search(text or "") and not NOT_YET.search(text) else None


def parse(raw, pick=classify, keep_text=True):
    """Officer exits (or what `pick` finds) in one API answer. Raises when the answer is not NSE's list."""
    data = json.loads(raw)
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("not a list")
    out = []
    for r in rows:
        text = " ".join(str(r.get(k) or "") for k in ("desc", "attchmntText"))
        hit = pick(text)
        when = str(r.get("an_dt") or r.get("sort_date") or r.get("dt") or "")
        if hit and r.get("symbol"):
            for f in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                try:
                    out.append({"symbol": r["symbol"], "ist": dt.datetime.strptime(when, f).strftime("%Y-%m-%d %H:%M:%S"),
                                "role": hit[0], "kind": hit[1], "text": re.sub(r"\s+", " ", text)[:400] if keep_text else ""})
                    break
                except ValueError:
                    continue
    return out, len(rows)


def collect(old, today, start, get, pause=1.5, deadline=float("inf"), pick=classify):
    items = {(r["symbol"], r["ist"], r["role"]): r for r in old.get("items", [])}
    done, fails, note, day, seen = set(old.get("days", [])), 0, "complete", today, 0
    done -= {str(today - dt.timedelta(days=i)) for i in range(2)}  # today and yesterday can still grow
    get(PAGE)
    while day >= start:
        days = [day - dt.timedelta(days=i) for i in range(WINDOW) if day - dt.timedelta(days=i) >= start]
        day -= dt.timedelta(days=WINDOW)
        if all(str(d) in done for d in days):
            continue
        if time.time() > deadline:
            note = f"time budget reached at {days[0]}, the next run resumes"
            break
        code, body = get(API.format(a=days[-1], b=days[0]))
        time.sleep(pause)
        try:
            if code != 200:
                raise ValueError(f"HTTP {code}")
            got, n = parse(body, pick, pick is classify)
        except ValueError as e:
            fails += 1
            note = f"{days[-1]} to {days[0]}: {str(e)[:80]}"
            if fails >= MAX_FAILS:
                note += f"; stopped after {fails} failures"
                break
            continue
        seen += n
        items.update({(r["symbol"], r["ist"], r["role"]): r for r in got})
        done |= {str(d) for d in days} if n else set()  # an empty answer for 3 days may be a refusal: ask again
    return {"items": sorted(items.values(), key=lambda r: r["ist"]), "days": sorted(done), "proof": f"read {seen} announcements, failures {fails}, {note}"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2021-01-01")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--what", choices=("officers", "results"), default="officers")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    asset, pick = (ASSET, classify) if a.what == "officers" else (RESULTS_ASSET, results)
    a.out = a.out or asset
    store, old = ReleaseStore() if a.publish else None, {}
    if store and store.get(asset, a.out + ".old"):  # raises on anything but "not there yet"
        old = json.load(gzip.open(a.out + ".old", "rt"))
    p = collect(old, asof_day(), dt.date.fromisoformat(a.start), nse_session_get(), deadline=time.time() + BUDGET_S, pick=pick)
    count = {}
    for r in p["items"]:
        count[f"{r['role']} {r['kind']}"] = count.get(f"{r['role']} {r['kind']}", 0) + 1
    ok = len(p["days"]) > len(old.get("days", [])) or len(p["items"]) > len(old.get("items", []))
    print(f"{'' if ok else '::warning::'}{a.what}: {'WORKS' if ok else 'NOTHING NEW'} | {p['proof']} | days covered {len(p['days'])} | {count}")
    for r in p["items"][-5:]:
        print(" ", r["ist"], r["symbol"], r["role"], r["kind"], "|", r["text"][:140])
    with gzip.open(a.out, "wt") as f:
        json.dump(p, f)
    if store and ok:
        store.put(os.path.abspath(a.out), asset)
        print("published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
