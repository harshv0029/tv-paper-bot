"""Times every trade view on Render as a browser loads it: the HTML page, then its data calls in parallel (6 at a
time, like a browser). Two rounds (the first can hit cold caches). Read-only GETs, no token. Writes docs/view_speed.json
and prints a table. Traffic: one run ~ the views' combined payload x 2 (a few MB; B-1902)."""
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.environ.get("BOT_URL", "https://tv-paper-bot-gdan.onrender.com")
AUTH = {"Authorization": "Bearer " + os.environ["KOTAK_NEO_API_TOKEN"]} if os.environ.get("KOTAK_NEO_API_TOKEN") else {}  # B-2108
VIEWS = {
    "View 1": ("/trade-view", ["/runtime-settings", "/category-labels", "/strategy-explorer", "/strategy-viable-stack"]),
    "View 2": ("/trade-view2", ["/strategy-symbol-matrix", "/strategy-symbol-cross?q=&cat=&wired=1"]),
    "View 3": ("/trade-view3", ["/strategy-symbol-matrix", "/strategy-symbol-cross?q=&cat=&wired=1"]),
    "View 4": ("/trade-view4", ["/algo-live-flow?window=120&before=8&after=40", "/category-labels", "/entry-funnel",
                                "/exit-timing-today", "/health", "/real-open-positions", "/real-order-log?days=1",
                                "/real-positions-sl-today", "/real-protection-status", "/restart-history?limit=100",
                                "/roc-kpis", "/scheduler-attempts", "/scheduler-pipeline?recent=12&next_n=1",
                                "/strategy-scan-activity", "/strategy-viable-stack", "/symbol-check-counts-today",
                                "/upstash-usage", "/viable-strategy-names"]),
    "View 5": ("/trade-view5", ["/news-monitor?days=30", "/market-rule-news"]),
    "View 6": ("/trade-view6", ["/fno-momo-paper", "/fno-most-active-by-index", "/fno-option-rejects",
                                "/fno-option-viability", "/fno-v6-real-today", "/india-vix-history"]),
    "View 7": ("/trade-view7", ["/fno-ml-paper?limit=200", "/fno-ml-viability", "/fno-option-rejects",
                                "/fno-v6-real-today"]),
    "View 8": ("/trade-view8", ["/fno-fut-paper?view=8"]),  # B-1930
    "View 9": ("/trade-view9", ["/fno-fut-paper?view=9"]),  # B-1930
    "View 10": ("/trade-view10", ["/fundamentals", "/real-open-positions"]),  # B-2170
    "View 11": ("/trade-view11", ["/indicator15/symbols", "/indicator15/chart?symbol=RELIANCE.NS"]),  # B-2297
}


def get(path, timeout=90):
    req = urllib.request.Request(BASE + path, headers={"Accept-Encoding": "gzip", "User-Agent": "view-speed", **AUTH})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return {"path": path, "code": r.status, "s": round(time.time() - t0, 2), "kb": round(len(body) / 1024, 1)}
    except urllib.error.HTTPError as e:
        return {"path": path, "code": e.code, "s": round(time.time() - t0, 2), "kb": 0}
    except Exception as e:  # noqa: BLE001
        return {"path": path, "code": str(e)[:40], "s": round(time.time() - t0, 2), "kb": 0}


def view(name, page, calls):
    t0 = time.time()
    p = get(page)
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(get, calls))
    return {"view": name, "page": p, "calls": res, "total_s": round(time.time() - t0, 2),
            "slowest": max(res, key=lambda r: r["s"]) if res else None}


def main():
    out = {"base": BASE, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rounds": []}
    for rnd in (1, 2):
        out["rounds"].append([view(n, *v) for n, v in VIEWS.items()])
    for v1, v2 in zip(*out["rounds"]):
        s = v2["slowest"]
        print(f"{v1['view']}: total {v1['total_s']}s / {v2['total_s']}s; page {v2['page']['s']}s; "
              f"slowest {s['path']} {s['s']}s {s['kb']}KB code {s['code']}")
        for c in sorted(v2["calls"], key=lambda r: -r["s"])[:4]:
            print(f"    {c['path']}: {c['s']}s {c['kb']}KB {c['code']}")
    with open("docs/view_speed.json", "w") as f:
        json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
