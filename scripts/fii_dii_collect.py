"""B-2176: FII / DII figures for the index-option commentary, read-only. Two NSE sources, each allowed to fail alone:
  participant OI  content/nsccl/fao_participant_oi_DDMMYYYY.csv  (open contracts by client type, one file per trading day)
  cash flows      www.nseindia.com/api/fiidiiTradeReact, then fiidiiTradeNse  (newest day only: it cannot be asked for later)
Output fii_dii_flows.json: the newest day on top, up to 90 earlier days in `history`, a proof line per source. Per day, for
{who} = fii, dii, pro, client: {who}_fut_idx_long / _short / _net, {who}_opt_idx_call_long / _call_short / _call_net and
{who}_opt_idx_put_long / _put_short / _put_net, all open contracts at that day's close; plus fii_cash_net_cr, dii_cash_net_cr.
A figure that was not published, or whose column is missing or renamed, is null with a proof line, never guessed.
Run before NSE publishes (evening): today's contract figures stay null and are filled by the next run. `date` can then be a day
that only has cash flows; `oi_date` / `oi_prev_date` name the two newest days with contract figures: compare those two.
Days not stored yet are fetched too, newest first, until 90 are there or the time budget ends; stored days are not asked again.
With --publish the file becomes a release asset of market-data-v1 (never a commit, so the live bot does not restart).
Usage: python3 scripts/fii_dii_collect.py [--publish] [--day YYYY-MM-DD] [--out F]"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scripts.market_history_collect import NSE_HOSTS, ReleaseStore, asof_day, http_get  # noqa: E402

ASSET = "fii_dii_flows.json"
KEEP_DAYS = 90
LOOK_BACK = 140  # calendar days that hold KEEP_DAYS + 1 trading days
BUDGET_S = 360  # of the job's 10 minutes; the next run resumes the backfill
NO_FILE_TRIES = 3  # a weekday with no file this many times is a holiday (a weekend day: once), not asked again
CASH_PAGES = ("https://www.nseindia.com/reports/fii-dii", "https://www.nseindia.com/")
CASH_APIS = ("https://www.nseindia.com/api/fiidiiTradeReact", "https://www.nseindia.com/api/fiidiiTradeNse")
WHO = {"fii": "FII", "dii": "DII", "pro": "PRO", "client": "CLIENT"}
COLUMNS = {"fut_idx_long": "future index long", "fut_idx_short": "future index short",
           "opt_idx_call_long": "option index call long", "opt_idx_call_short": "option index call short",
           "opt_idx_put_long": "option index put long", "opt_idx_put_short": "option index put short"}
NETS = {"fut_idx_net": ("fut_idx_long", "fut_idx_short"), "opt_idx_call_net": ("opt_idx_call_long", "opt_idx_call_short"),
        "opt_idx_put_net": ("opt_idx_put_long", "opt_idx_put_short")}
OI_FIELDS = tuple(f"{w}_{f}" for w in WHO for f in (*COLUMNS, *NETS))
FIELDS = (*OI_FIELDS, "fii_fut_idx_net_change", "fii_fut_idx_long_pct", "fii_cash_net_cr", "dii_cash_net_cr", "oi_file")


def _num(x):
    try:
        return float(re.sub(r"[,\s]", "", str(x)))
    except ValueError:
        return None


def _day(text):
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", text) or None
    if m:
        text = f"{int(m.group(2)):02d}-{m.group(1).title()}-{m.group(3)}"
    m = re.search(r"\d{1,2}-[A-Za-z]{3}-\d{4}", text)
    try:
        return dt.datetime.strptime(m.group(0).title(), "%d-%b-%Y").date() if m else None
    except ValueError:
        return None


def parse_participant(raw):
    """({field: contracts or None for every OI_FIELDS name}, date in the title or None, [what is missing or odd]).
    Raises when it is not this report at all."""
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw))]
    head = next((i for i, r in enumerate(rows) if r and r[0].lower() == "client type"), None)
    if head is None:
        raise ValueError("no 'Client Type' header row")
    cols = [re.sub(r"\s+", " ", c.lower()).strip() for c in rows[head]]
    data = {r[0].upper(): r for r in rows[head + 1:] if r and r[0]}
    out, odd = dict.fromkeys(OI_FIELDS), []
    for f, title in COLUMNS.items():
        if cols.count(title) != 1:
            odd.append(f"column '{title}' {'missing' if title not in cols else 'twice'}")
            continue
        i = cols.index(title)
        cell = lambda name: _num(data[name][i]) if name in data and len(data[name]) > i else None  # noqa: B023, E731
        for w, name in WHO.items():
            v = cell(name)
            out[f"{w}_{f}"] = None if v is None else int(v)
        got = [out[f"{w}_{f}"] for w in WHO]
        if None not in got and cell("TOTAL") is not None and sum(got) != cell("TOTAL"):
            odd.append(f"'{title}': the four types add to {sum(got)}, TOTAL says {int(cell('TOTAL'))}")
    odd += [f"no {name} row" for name in WHO.values() if name not in data]
    for w in WHO:
        for net, (lo, sh) in NETS.items():
            a, b = out[f"{w}_{lo}"], out[f"{w}_{sh}"]
            out[f"{w}_{net}"] = None if a is None or b is None else a - b
    if all(v is None for v in out.values()):
        raise ValueError("; ".join(odd)[:300] or "no figures")
    return out, _day(" ".join(c for r in rows[:head] for c in r)), odd


def parse_cash(raw):
    """{"date", "fii", "dii"}: net buy value in Rs crore. Raises when neither row is there or the two rows' days differ."""
    out = {"date": None, "fii": None, "dii": None}
    for r in json.loads(raw):
        cat = str(r.get("category", "")).upper()
        k = "fii" if cat.startswith("FII") else "dii" if cat.startswith("DII") else None
        if k is None:
            continue
        d = _day(str(r.get("date", "")))
        if out["date"] and d != out["date"]:
            raise ValueError("FII and DII rows are for different days")
        out["date"], out[k] = d, _num(r.get("netValue"))
    if out["date"] is None or (out["fii"] is None and out["dii"] is None):
        raise ValueError("no dated FII / DII row")
    return out


def fetch_participant(today, get=http_get, pause=1.0, have=(), no_file=None, deadline=float("inf"), look_back=None, keep=None):
    """Files for the days not in `have`, newest first: ({day: figures}, {day: tries with no file}, proof text)."""
    rows, tried, stored, hosts, refused = {}, dict(no_file or {}), set(have), list(NSE_HOSTS), 0
    notes, asked, stop = [], 0, "complete"
    for i in range((LOOK_BACK if look_back is None else look_back) + 1):
        d = today - dt.timedelta(days=i)
        key, tries = str(d), tried.get(str(d), 0)
        if key in stored or tries >= (1 if d.weekday() >= 5 else NO_FILE_TRIES):
            continue
        if sum(x > key for x in stored) > (KEEP_DAYS if keep is None else keep):  # enough newer days; an old full store never hides a new day
            break
        if time.time() > deadline:
            stop = f"time budget reached at {d}, the next run resumes"
            break
        codes = []
        for h in list(hosts):
            code, body = get(f"https://{h}/content/nsccl/fao_participant_oi_{d:%d%m%Y}.csv")
            asked += 1
            codes.append(code)
            time.sleep(pause)
            if code != 200:
                continue
            try:
                fig, title_day, odd = parse_participant(body)
            except ValueError as e:
                notes.append(f"{d} unreadable ({e})")
                continue
            if title_day not in (None, d):
                notes.append(f"{d} file is dated {title_day}, not used")
                continue
            if odd:
                notes.append(f"{d}: {'; '.join(odd)}")
            rows[key] = {**fig, "oi_file": "full" if None not in fig.values() else "partial"}
            stored.add(key)
            hosts.sort(key=lambda x: x != h)  # noqa: B023 - ask the host that answers first
            break
        if key in rows:
            refused = 0
            continue
        if 404 in codes:
            refused = 0
            if i >= 2:  # a file a day or two old can still come
                tried[key] = tries + 1
        elif 200 not in codes:
            refused += 1
            notes.append(f"{d} HTTP {'/'.join(map(str, codes))}")
            if refused >= 3:  # NSE is refusing us: do not hammer it
                stop = "stopped after 3 days refused in a row"
                break
        if i == 0:
            notes.append(f"{d} (today) not published yet, HTTP {'/'.join(map(str, codes))}")
    shown = "; ".join(dict.fromkeys(notes))
    return rows, tried, f"asked {asked}, stored {len(rows)} new day(s), {stop}" + (f" | {shown[:900]}" if shown else "")


def nse_session_get():
    """GET with the cookies the site hands out on its report page; the API refuses a bare request."""
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                    "Chrome/126.0 Safari/537.36", "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9",
                      "Referer": CASH_PAGES[0]})

    def get(url):
        try:
            r = s.get(url, timeout=25)
            return r.status_code, r.content
        except requests.RequestException:
            return 0, b""
    return get


def fetch_cash(get, pause=1.0):
    """(parsed or None, source url or None, proof text)."""
    tried = []
    for u in CASH_PAGES:
        code, _ = get(u)
        tried.append(f"page HTTP {code}")
        time.sleep(pause)
        if code == 200:
            break
    for u in CASH_APIS:
        code, body = get(u)
        tried.append(f"{u.rsplit('/', 1)[1]} HTTP {code}")
        time.sleep(pause)
        if code != 200:
            continue
        try:
            return parse_cash(body), u, "; ".join(tried)
        except (ValueError, TypeError, AttributeError) as e:
            tried[-1] += f" unreadable ({str(e)[:80]})"
    return None, None, "; ".join(tried)


def _stored_days(old):
    return {r["date"]: {k: r.get(k) for k in FIELDS} for r in [old or {}, *(old or {}).get("history", [])] if r.get("date")}


def collect(today, get=http_get, cash_get=None, pause=1.0, old=None, deadline=float("inf")):
    """{"rows": {iso day: {field: value}}, "sources": {...}, "no_oi_file": {...}}. A source that fails never stops the other."""
    rows, src, none = {}, {}, dict((old or {}).get("no_oi_file") or {})
    have = [d for d, r in _stored_days(old).items() if r.get("oi_file") == "full"]  # a partial day is asked again
    try:  # cash first: it is the one that cannot be asked for later
        c, url, proof = fetch_cash(cash_get or nse_session_get(), pause)
        if c:
            rows.setdefault(str(c["date"]), {}).update(fii_cash_net_cr=c["fii"], dii_cash_net_cr=c["dii"])
        src["cash"] = {"ok": bool(c), "newest": str(c["date"]) if c else None, "url": url, "proof": proof}
    except Exception as e:  # noqa: BLE001 - one source must never stop the other
        src["cash"] = {"ok": False, "newest": None, "url": None, "proof": f"{type(e).__name__}: {str(e)[:120]}"}
    try:
        got, none, proof = fetch_participant(today, get, pause, have, none, deadline)
        for d, fig in got.items():
            rows.setdefault(d, {}).update(fig)
        newest = max([*got, *have], default=None)
        src["participant_oi"] = {"ok": bool(got) or newest == str(today), "newest": newest, "proof": proof}
    except Exception as e:  # noqa: BLE001
        src["participant_oi"] = {"ok": False, "newest": max(have, default=None), "proof": f"{type(e).__name__}: {str(e)[:120]}"}
    return {"rows": rows, "sources": src, "no_oi_file": none}


def _derive(days, none):
    """FII long share, and net change from the trading day before; null while a day between the two is still unknown."""
    oi = sorted((d for d, r in days.items() if r.get("oi_file")), reverse=True)
    for d in oi:
        lo, sh = days[d]["fii_fut_idx_long"], days[d]["fii_fut_idx_short"]
        days[d]["fii_fut_idx_long_pct"] = round(100 * lo / (lo + sh), 1) if lo is not None and sh is not None and lo + sh else None
    for d, p in zip(oi, oi[1:]):
        gap = [str(dt.date.fromisoformat(p) + dt.timedelta(days=i)) for i in range(1, (dt.date.fromisoformat(d) - dt.date.fromisoformat(p)).days)]
        known = all(g in none or dt.date.fromisoformat(g).weekday() >= 5 for g in gap)
        a, b = days[d]["fii_fut_idx_net"], days[p]["fii_fut_idx_net"]
        days[d]["fii_fut_idx_net_change"] = a - b if known and a is not None and b is not None else None
    return oi


def payload(found, old, now=None):
    """Newest day on top, earlier days in `history`. A null never replaces a stored figure of the same day."""
    days, none = _stored_days(old), found.get("no_oi_file") or {}
    for d, r in found["rows"].items():
        cur = days.setdefault(d, dict.fromkeys(FIELDS))
        cur.update({k: v for k, v in r.items() if v is not None})
    order = sorted(days, reverse=True)[:KEEP_DAYS + 1]
    days = {d: days[d] for d in order}
    oi = _derive(days, none)
    top = {"date": order[0], **days[order[0]]} if order else {"date": None, **dict.fromkeys(FIELDS)}
    return {**top, "oi_date": oi[0] if oi else None, "oi_prev_date": oi[1] if len(oi) > 1 else None,
            "source": "NSE participant-wise OI (contracts); NSE FII/DII provisional cash (Rs crore)",
            "sources": found["sources"], "generated_utc": (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "no_oi_file": none, "history": [{"date": d, **days[d]} for d in order[1:]]}


def previous(store, dest):
    """The stored JSON; {} only when there is none yet. store.get raises on any other failure, so history is never lost."""
    if not store.get(ASSET, dest):
        return {}
    with open(dest) as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--out", default=ASSET)
    a = ap.parse_args(argv)
    store = ReleaseStore() if a.publish else None
    old = previous(store, os.path.abspath(a.out) + ".old") if store else {}
    found = collect(dt.date.fromisoformat(a.day) if a.day else asof_day(), old=old, deadline=time.time() + BUDGET_S)
    for name, s in found["sources"].items():
        print(f"{'' if s['ok'] else '::warning::'}{name}: {'WORKS' if s['ok'] else 'FAILED'}, newest {s['newest']} | {s['proof']}")
    p = payload(found, old)
    by_day = {r["date"]: r for r in [p, *p["history"]] if r["date"]}
    for d in (p["oi_date"], p["oi_prev_date"]):
        if d:
            print(d, json.dumps({k: by_day[d][k] for k in OI_FIELDS if k.endswith("_net")}))
    print(json.dumps({k: p[k] for k in ("date", "oi_date", "oi_prev_date", "fii_cash_net_cr", "dii_cash_net_cr")}),
          f"| days with contract figures: {sum(bool(r['oi_file']) for r in by_day.values())}")
    with open(a.out, "w") as f:
        json.dump(p, f)
    if not found["rows"]:
        print("::warning::no source answered: nothing published")
        return 0
    if store:
        store.put(os.path.abspath(a.out), ASSET)
        print("published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
