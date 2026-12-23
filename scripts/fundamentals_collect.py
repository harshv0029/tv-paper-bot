"""B-2170: weekly company results and ratios for the Nifty 200 from Yahoo, for View 10. With --publish uploads two release assets of
market-data-v1: the current file and a dated copy (so a later test can use only what was known on that date). Never a commit.
Refuses to publish when under 80% of the stocks have the basic numbers."""
import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fundamentals as F  # noqa: E402

MAX_AGE_D = 200  # an older "latest quarter" is not the latest quarter (HDFCBANK's list stopped at Jun-2025 in the probe)


def num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def cut(x, d=2):
    return None if x is None else round(x, d)


def yoy(new, old):
    """% change; no answer when the older number is zero or a loss (the % would be meaningless)."""
    return None if new is None or old is None or old <= 0 else 100 * (new / old - 1)


def quarter(q, today):
    """Latest quarter and the same quarter a year earlier from a yfinance quarterly income statement, or {}."""
    if q is None or getattr(q, "empty", True) or "Total Revenue" not in q.index:
        return {}
    by = {c.date() if hasattr(c, "date") else c: c for c in q.columns}
    days = [d for d in sorted(by, reverse=True) if num(q.at["Total Revenue", by[d]]) is not None]
    if not days or (today - days[0]).days > MAX_AGE_D:
        return {}
    new = days[0]
    old = next((d for d in days if 350 <= (new - d).days <= 380), None)
    out = {"quarter": str(new)}
    prof = "Net Income" if "Net Income" in q.index else None

    def cell(name, d):
        return num(q.at[name, by[d]]) if name and d else None
    s1, s0, p1, p0 = cell("Total Revenue", new), cell("Total Revenue", old), cell(prof, new), cell(prof, old)
    out.update(sales_yoy=yoy(s1, s0), profit_yoy=yoy(p1, p0), margin=100 * p1 / s1 if p1 is not None and s1 else None,
               margin_prev=100 * p0 / s0 if p0 is not None and s0 else None)
    return out


def row(sym, info, q, cal, today):
    """One stock. Ratios that divide a rupee price by reported numbers are left blank when the company reports in another currency."""
    price, cap = num(info.get("currentPrice")), num(info.get("marketCap"))
    if cap is None and price and num(info.get("sharesOutstanding")):
        cap = price * num(info["sharesOutstanding"])
    inr = (info.get("financialCurrency") or "INR") == "INR"
    fcf, de = num(info.get("freeCashflow")), num(info.get("debtToEquity"))
    Q = quarter(q, today)

    def pct(k):
        v = num(info.get(k))
        return None if v is None else 100 * v
    if not Q:  # Yahoo's own latest-quarter figures; no year-ago margin, so the weak screen has no answer
        Q = {"quarter": None, "sales_yoy": pct("revenueGrowth"), "profit_yoy": pct("earningsGrowth"), "margin": pct("profitMargins"),
             "margin_prev": None}
    nxt = sorted(str(d)[:10] for d in ((cal or {}).get("Earnings Date") or []) if str(d)[:10] >= str(today))
    return {"symbol": sym, "name": info.get("longName") or info.get("shortName") or sym, "sector": info.get("sector"),
            "industry": info.get("industry"), "price": price, "cap_cr": cut(cap / 1e7, 0) if cap else None, "currency": info.get("financialCurrency"),
            "pe": cut(num(info.get("trailingPE"))), "pb": cut(num(info.get("priceToBook"))) if inr else None,
            "fcf_yield": cut(100 * fcf / cap) if inr and cap and fcf is not None else None,
            "roe": cut(pct("returnOnEquity")), "debt_eq": cut(de / 100) if de is not None else None,
            "div_yield": cut(num(info.get("dividendYield"))), "quarter": Q["quarter"], "sales_yoy": cut(Q["sales_yoy"]),
            "profit_yoy": cut(Q["profit_yoy"]), "margin": cut(Q["margin"]), "margin_prev": cut(Q["margin_prev"]),
            "next_results": nxt[0] if nxt else None}


def fetch(sym, today, yf, tries=3):
    for i in range(tries):
        try:
            t = yf.Ticker(sym + ".NS")
            info = t.info or {}
            if not info.get("sector"):
                raise ValueError("no company data")
            extra = []
            for name in ("quarterly_income_stmt", "calendar"):
                try:
                    extra.append(getattr(t, name))
                except Exception:  # noqa: BLE001  the ratios are still useful without it
                    extra.append(None)
            return row(sym, info, extra[0], extra[1], today)
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"[:120]
            time.sleep(3 * (i + 1))
    print("MISSING", sym, err)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--out", default=F.ASSET)
    a = ap.parse_args(argv)
    import yfinance as yf
    with open(os.path.join(ROOT, "docs", "nifty200_universe.json")) as f:
        syms = [s.removesuffix(".NS") for s in json.load(f)["symbols"]]
    now = dt.datetime.now(dt.timezone.utc)
    with ThreadPoolExecutor(4) as ex:
        rows = [r for r in ex.map(lambda s: fetch(s, now.date(), yf), syms) if r]
    p = F.build(rows, len(syms), now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    with open(a.out, "w") as f:
        json.dump(p, f, separators=(",", ":"), allow_nan=False)
    print("stocks", len(rows), "of", len(syms), "| KB", os.path.getsize(a.out) // 1024)
    for k in ("pe", "pb", "fcf_yield", "roe", "debt_eq", "sales_yoy", "profit_yoy", "margin_prev", "next_results", "score"):
        print("  filled", k, sum(r.get(k) is not None for r in p["rows"]))
    for k in F.SCREENS:
        print("  screen", k, [r["symbol"] for r in p["rows"] if r["screens"][k]])
    print("  not in INR", [(r["symbol"], r["currency"], r["pe"]) for r in rows if r["currency"] not in (None, "INR")])
    good = sum(r["pe"] is not None or r["roe"] is not None for r in rows)
    if good < F.MIN_COVER * len(syms):
        print("::error::too few stocks have data: not published, the page keeps the last file")
        return 1
    if a.publish:
        dated = f"fundamentals_nifty200_{now:%Y%m%d}.json"
        with open(a.out) as f, open(dated, "w") as g:
            g.write(f.read())
        subprocess.run(["gh", "release", "upload", "market-data-v1", a.out, dated, "--clobber", "--repo", os.environ["MARKET_DATA_REPO"]], check=True)
        print("published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
