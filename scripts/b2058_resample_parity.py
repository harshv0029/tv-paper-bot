"""B-2058 parity check (read-only): Yahoo's own 5d/15m bars vs the 15m bars main.py now builds from 5d/5m
(data_fetch.resample_from_5m). Completed bars only (the forming bar is skipped). Prints one line per symbol and a total."""
import sys

import pandas as pd
import yfinance as yf

sys.path.insert(0, ".")
import data_fetch  # noqa: E402

SYMS = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS", "SBIN.NS", "BHARTIARTL.NS", "ITC.NS",
        "LT.NS", "AXISBANK.NS", "KOTAKBANK.NS", "MARUTI.NS", "SUNPHARMA.NS", "TATASTEEL.NS", "NTPC.NS", "ONGC.NS",
        "BANKINDIA.NS", "HAL.NS", "ADANIENT.NS", "MAHABANK.NS", "NHPC.NS", "DABUR.NS", "IRFC.NS", "YESBANK.NS",
        "SUZLON.NS", "IDEA.NS", "PNB.NS", "CANBK.NS", "BEL.NS", "COALINDIA.NS", "^NSEI"]


def _get(sym, iv):
    df = yf.download(sym, period="5d", interval=iv, progress=False, threads=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.reset_index()
    return df.rename(columns={("Date" if "Date" in df.columns else "Datetime"): "Date"}).dropna(
        subset=["Open", "High", "Low", "Close"])


tot = same = 0
worst = 0.0
for s in SYMS:
    try:
        y = _get(s, "15m").set_index("Date")
        d = data_fetch.resample_from_5m(_get(s, "5m"), "15m").set_index("Date")
    except Exception as e:  # noqa: BLE001
        print(f"{s} ERROR {e}")
        continue
    common = y.index.intersection(d.index)[:-1]
    if len(common) == 0:
        print(f"{s} no common bars (yahoo {len(y)}, derived {len(d)})")
        continue
    diff = (y.loc[common, ["Open", "High", "Low", "Close"]] - d.loc[common, ["Open", "High", "Low", "Close"]]).abs()
    rel = (diff.div(y.loc[common, "Close"], axis=0) * 100).max(axis=1)
    ok = int((rel < 0.01).sum())
    tot += len(common)
    same += ok
    worst = max(worst, float(rel.max()))
    only_y, only_d = len(y.index.difference(d.index)), len(d.index.difference(y.index))
    print(f"{s} bars {len(common)} match {ok} ({100*ok/len(common):.1f}%) max_rel_diff {rel.max():.4f}% "
          f"only_yahoo {only_y} only_derived {only_d}")
print(f"TOTAL bars {tot} match {same} ({100*same/max(tot,1):.2f}%) worst_rel_diff {worst:.4f}%")
