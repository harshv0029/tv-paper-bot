"""B-2170: does Yahoo serve usable company results and ratios for NSE stocks? Read-only probe, prints a coverage table."""
import json
import sys
import time

INFO = ("sector industry marketCap trailingPE forwardPE priceToBook enterpriseToEbitda returnOnEquity returnOnAssets "
        "debtToEquity revenueGrowth earningsGrowth operatingMargins profitMargins freeCashflow operatingCashflow "
        "dividendYield heldPercentInsiders currentPrice trailingEps bookValue financialCurrency").split()
SYMS = "RELIANCE TCS HDFCBANK SBIN BAJFINANCE MARUTI SUNPHARMA NTPC DLF PAYTM".split()


def frame(t, name):
    """Column dates (newest first) and the number of filled rows in the newest column of a yfinance statement."""
    df = getattr(t, name)
    if df is None or df.empty:
        return None
    return {"periods": [str(c)[:10] for c in df.columns], "rows": len(df), "newest_filled": int(df.iloc[:, 0].notna().sum()),
            "names": [str(x) for x in df.index]}


def probe(sym, yf):
    out = {"sym": sym, "errors": []}
    t = yf.Ticker(sym + ".NS")
    try:
        info = t.info or {}
        out["info"] = {k: info.get(k) for k in INFO}
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"info: {type(e).__name__}: {e}"[:160])
    for name in ("quarterly_income_stmt", "income_stmt", "balance_sheet", "cashflow"):
        try:
            out[name] = frame(t, name)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{name}: {type(e).__name__}: {e}"[:160])
    try:
        cal = t.calendar or {}
        out["next_results"] = [str(d) for d in (cal.get("Earnings Date") or [])]
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"calendar: {type(e).__name__}: {e}"[:160])
    return out


def main():
    import yfinance as yf
    res = []
    for s in SYMS:
        t0 = time.time()
        r = probe(s, yf)
        r["sec"] = round(time.time() - t0, 1)
        res.append(r)
    print("yfinance", yf.__version__)
    for r in res:
        print("INFO", r["sym"], json.dumps(r.get("info")), "sec", r["sec"])
        for name in ("quarterly_income_stmt", "income_stmt", "balance_sheet", "cashflow"):
            f = r.get(name)
            print("  ", name, "none" if not f else (f["periods"], f["rows"], f["newest_filled"]))
        print("   next_results", r.get("next_results"), "errors", r["errors"])
    print("COVERAGE of", len(res))
    for k in INFO:
        print("  ", k, sum(1 for r in res if (r.get("info") or {}).get(k) is not None))
    f = res[0].get("quarterly_income_stmt")
    print("FIELDS", f and f["names"])
    return 0 if any(r.get("info") for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
