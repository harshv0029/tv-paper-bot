"""Research market-data store: no write can lose a stored row, both F&O file formats parse, the loader falls back, and
the workflow never touches the live services. No network."""
import datetime as dt
import io
import json
import os
import shutil
import sys
import zipfile

import pandas as pd
import pytest
import yaml

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import market_history as mh  # noqa: E402
import market_history_collect as c  # noqa: E402

WF = os.path.join(ROOT, ".github", "workflows", "market-history.yml")
TODAY = dt.date(2026, 12, 22)


class DirStore:
    """Release stand-in: a directory."""

    def __init__(self, d):
        self.d, self.puts = str(d), []
        os.makedirs(self.d, exist_ok=True)

    def get(self, name, dest):
        src = os.path.join(self.d, name)
        if not os.path.exists(src):
            return False
        shutil.copy(src, dest)
        return True

    def put(self, path, name):
        self.puts.append(name)
        shutil.copy(path, os.path.join(self.d, name))


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(c, "asof_day", lambda: TODAY)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    monkeypatch.setattr(mh, "CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(mh, "_fetched", set())
    monkeypatch.setattr(mh, "_download", lambda name, dest: False)


def _book(store, tmp_path, ds, n=[0]):
    n[0] += 1
    return c.Book(ds, store, str(tmp_path / f"work{n[0]}"))


def _daily(days, close=100.0, adj=None, split=0.0):
    i = pd.DatetimeIndex(days)
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Adj Close": adj or close,
                         "Volume": 10, "Dividends": 0.0, "Stock Splits": split}, index=i)


def _bars(ts, close=100.0):
    i = pd.DatetimeIndex(ts).tz_localize("Asia/Kolkata")
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 5}, index=i)


def _publish(store, monkeypatch):
    def dl(name, dest):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        return store.get(name, dest)
    monkeypatch.setattr(mh, "_download", dl)


def test_merge_unions_dedupes_newest_wins():
    a = c.normalise(_daily(["2026-12-01", "2026-12-02"], 10.0), "A.NS", "1d", TODAY)
    b = c.normalise(_daily(["2026-12-02", "2026-12-03"], 11.0), "A.NS", "1d", TODAY)
    m = mh.merge(a, b, "1d")
    assert list(m["date"]) == ["2026-12-01", "2026-12-02", "2026-12-03"] and list(m["c"]) == [10.0, 11.0, 11.0]
    assert len(mh.merge(a, None, "1d")) == 2 and len(mh.merge(a, b.iloc[:0], "1d")) == 2
    with pytest.raises(ValueError):  # a stored file that would come out shorter is never written
        mh.merge(pd.concat([a, a]), b.iloc[:0], "1d")


def test_failed_or_empty_fetch_keeps_stored_rows(tmp_path):
    st = DirStore(tmp_path / "rel")
    b = _book(st, tmp_path, "5m")
    good = lambda syms, iv, **w: {s: _bars(["2026-12-21 09:15", "2026-12-21 09:20"]) for s in syms}  # noqa: E731
    assert c.collect_yahoo(b, ["A.NS", "B.NS"], good) == "ok"
    name = "5m__2026-12.csv.gz"
    before = open(os.path.join(st.d, name), "rb").read()
    b = _book(st, tmp_path, "5m")
    c.collect_yahoo(b, ["A.NS", "B.NS"], lambda syms, iv, **w: {})
    assert open(os.path.join(st.d, name), "rb").read() == before
    assert b.m["progress"]["A.NS"]["ok"] == str(TODAY) and b.m["parts"]["2026-12"]["rows"] == 4


@pytest.mark.parametrize("damage", ["truncate", "missing", "fewer_rows"])
def test_damaged_stored_file_is_never_overwritten(tmp_path, damage):
    st = DirStore(tmp_path / "rel")
    b = _book(st, tmp_path, "5m")
    fetch = lambda syms, iv, **w: {s: _bars([f"2026-12-21 {h:02d}:15" for h in range(9, 15)]) for s in syms}  # noqa: E731
    c.collect_yahoo(b, ["A.NS"], fetch)
    p = os.path.join(st.d, "5m__2026-12.csv.gz")
    if damage == "truncate":
        open(p, "r+b").truncate(os.path.getsize(p) // 2)
    elif damage == "missing":
        os.remove(p)
    else:
        mh.write_part(p, mh.read_part(p, "5m").iloc[:2])
    st.puts.clear()
    b = _book(st, tmp_path, "5m")
    c.collect_yahoo(b, ["A.NS", "NEW.NS"], fetch)
    assert b.errors and "5m__2026-12.csv.gz" not in st.puts
    assert "NEW.NS" not in b.m["progress"]  # not marked done, so the next run asks again


def test_outage_stops_and_is_not_held_against_symbols(tmp_path):
    b = _book(DirStore(tmp_path / "rel"), tmp_path, "5m")
    st = c.collect_yahoo(b, [f"S{i}.NS" for i in range(500)], lambda *a, **w: {})
    assert st.startswith("failed") and b.m["progress"] == {}


def test_resume_plan():
    pr = {"new": {"ok": "2026-12-21"}, "gap": {"ok": "2026-10-01"}, "dead": {"fails": 9}}
    inc, full, _ = c.plan("5m", ["new", "gap", "dead", "never"], pr, TODAY)
    assert inc == ["new"] and full == ["gap", "never"]
    assert c.recent_period("5m", ["new"], pr, TODAY) == "5d" and c.recent_period("1d", ["new"], pr, TODAY) == "3mo"


def test_daily_split_refetches_history_or_holds(tmp_path):
    st = DirStore(tmp_path / "rel")
    old = ["2026-11-30", "2026-12-01", "2026-12-02"]
    c.collect_yahoo(_book(st, tmp_path, "1d"), ["A.NS"], lambda s, iv, **w: {"A.NS": _daily(old, 100.0)})

    def inc_only(s, iv, **w):  # the full refetch fails: the old-scale series must stay untouched
        return {"A.NS": _daily(["2026-12-02", "2026-12-03"], 50.0)} if "period" in w else {}
    b = _book(st, tmp_path, "1d")
    c.collect_yahoo(b, ["A.NS"], inc_only)
    assert b.m["report"]["rebase_pending"] == ["A.NS"]
    assert set(mh.read_part(os.path.join(st.d, "1d__2026.csv.gz"), "1d")["c"]) == {100.0}

    def both(s, iv, **w):
        return {"A.NS": _daily((["2026-12-02"] if "period" in w else old) + ["2026-12-03"], 50.0)}
    b = _book(st, tmp_path, "1d")
    c.collect_yahoo(b, ["A.NS"], both)
    d = mh.read_part(os.path.join(st.d, "1d__2026.csv.gz"), "1d")
    assert len(d) == 4 and set(d["c"]) == {50.0}


OLD = ("INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,"
       "CHG_IN_OI,TIMESTAMP,\n"
       "FUTIDX,NIFTY,25-Jan-2023,0,XX,18150,18200,18100,18180,18181,100,1,500,5,02-JAN-2023,\n"
       "OPTIDX,NIFTY,05-Jan-2023,18200,CE,90,110,80,95.5,95.6,2000,1,9000,50,02-JAN-2023,\n"
       "FUTSTK,RELIANCE,25-Jan-2023,0,XX,2550,2570,2540,2560,2561,10,1,70,1,02-JAN-2023,\n"
       "OPTSTK,RELIANCE,25-Jan-2023,2600,PE,1,1,1,1,1,1,1,1,1,02-JAN-2023,\n")
NEW = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,"
       "FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
       "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty\n"
       "2024-07-08,2024-07-08,FO,NSE,IDO,1,,BANKNIFTY,,2024-07-10,2024-07-10,52500.00,PE,X,200,250,180,210,211,190,"
       "52400,210.5,3000,30,700,1,1,F1,15\n"
       "2024-07-08,2024-07-08,FO,NSE,STF,2,,TCS,,2024-07-25,2024-07-25,,,X,3990,4000,3980,3995,3995,3990,3990,3996,"
       "100,1,20,1,1,F1,175\n"
       "2024-07-08,2024-07-08,FO,NSE,STO,3,,TCS,,2024-07-25,2024-07-25,4000,CE,X,1,1,1,1,1,1,1,1,1,1,1,1,1,F1,175\n")


def _zip(txt):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", txt)
    return b.getvalue()


def test_both_fno_formats_parse_to_one_schema():
    o, n = c.parse_fno(_zip(OLD)), c.parse_fno(_zip(NEW))
    assert list(o.columns) == list(n.columns) == mh.DATASETS["fno_nse"]["cols"]
    assert list(o["typ"]) == ["IDF", "IDO", "STF"] and list(n["typ"]) == ["IDO", "STF"]  # stock options left out
    r = o[o["typ"] == "IDO"].iloc[0]
    assert (r["date"], r["exp"], r["strike"], r["cp"], r["settle"], r["oi"]) == (
        "2023-01-02", "2023-01-05", 18200.0, "CE", 95.6, 9000)
    r = n.iloc[0]
    assert (r["sym"], r["exp"], r["strike"], r["settle"], r["und"], r["lot"]) == (
        "BANKNIFTY", "2024-07-10", 52500.0, 210.5, 52400, 15)
    assert (n.iloc[1]["strike"], n.iloc[1]["cp"]) == (0.0, "")
    with pytest.raises(ValueError):
        c.parse_fno(b"<html>Access Denied</html>")


def test_fno_urls_by_date():
    assert c.fno_paths("fno_nse", dt.date(2023, 1, 2))[0][1].endswith("/DERIVATIVES/2023/JAN/fo02JAN2023bhav.csv.zip")
    assert c.fno_paths("fno_nse", dt.date(2025, 1, 2))[0][1].endswith("BhavCopy_NSE_FO_0_0_0_20250102_F_0000.csv.zip")
    assert len(c.fno_paths("fno_nse", dt.date(2024, 3, 1))) == 2


def test_fno_collect_resume_and_reload(tmp_path, monkeypatch):
    st, calls = DirStore(tmp_path / "rel"), []

    def get(url):
        calls.append(url)
        return (200, _zip(NEW)) if "20240708" in url else (404, b"")
    kw = {"get": get, "today": dt.date(2024, 7, 25), "start": "2024-07-05"}
    assert c.collect_fno(_book(st, tmp_path, "fno_nse"), **kw) == "ok"
    n = len(calls)
    b = _book(st, tmp_path, "fno_nse")
    c.collect_fno(b, **kw)
    assert len(calls) - n < n and not any("20240708" in u for u in calls[n:])  # only recent misses are asked again
    assert b.m["parts"]["2024"]["rows"] == 2 and b.m["stock_futures"] == ["TCS"]
    b.write("2024", c.parse_fno(_zip(NEW)))  # blank strike / cp of futures must still match after a reload
    assert b.m["parts"]["2024"]["rows"] == 2
    _publish(st, monkeypatch)
    d = mh.load("fno_nse", "BANKNIFTY", "2024-07-01", "2024-07-31")
    assert len(d) == 1 and d.iloc[0]["settle"] == 210.5


@pytest.mark.parametrize("code", [403, 0])
def test_fno_blocked_hosts_are_reported_and_dates_stay_open(tmp_path, code):
    b = _book(DirStore(tmp_path / "rel"), tmp_path, "fno_nse")
    calls = []
    st = c.collect_fno(b, get=lambda u: (calls.append(u), (code, b""))[1], today=TODAY, start="2024-08-01")
    assert st.startswith("blocked") and len(calls) == 10 and b.m["progress"] == {}
    assert b.m["hosts_last_run"]["nsearchives.nseindia.com"] == {str(code): 5}


def test_release_swap_never_drops_the_old_asset_first(tmp_path):
    f = tmp_path / "a.csv.gz"
    f.write_bytes(b"12345")
    state, log = {"a.csv.gz": ("1", 3)}, []

    def gh(*a, **k):
        log.append(a[0] if a[0] != "api" else " ".join(a))
        if "/tags/" in a[-3]:
            return "9\n"
        if a[:2] == ("release", "upload"):
            assert "a.csv.gz" in state
            state["a.csv.gz.tmp"] = ("2", os.path.getsize(a[3]))
        elif "DELETE" in a:
            assert "a.csv.gz.tmp" in state
            del state["a.csv.gz"]
        elif "PATCH" in a:
            state["a.csv.gz"] = state.pop("a.csv.gz.tmp")
        elif "--paginate" in a:
            return "".join(f"{i}\t{s}\t{n}\n" for n, (i, s) in state.items())
        return ""
    s = c.ReleaseStore("o/r", gh=gh)
    s.put(str(f), "a.csv.gz")
    assert state == {"a.csv.gz": ("2", 5)}
    state = {"a.csv.gz.tmp": ("2", 5)}  # died after the delete: the next run restores it
    with pytest.raises(FileNotFoundError):  # the stub writes no file; the rename has happened by then
        s.get("a.csv.gz", str(tmp_path / "none"))
    assert "a.csv.gz" in state


def test_loader_falls_back_to_committed_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(mh, "ARCHIVE", str(tmp_path / "arch"))
    os.makedirs(tmp_path / "arch" / "5m")
    os.makedirs(tmp_path / "arch" / "proxy" / "5m")
    pd.DataFrame({"sym": ["TCS.NS", "INFY.NS"], "ts": "2026-08-03T09:15", "o": 1.0, "h": 1.0, "l": 1.0, "c": [5.0, 6.0],
                  "v": 1}).to_csv(tmp_path / "arch" / "5m" / "2026-08-03.csv.gz", index=False)
    pd.DataFrame({"ts": ["2026-09-21T03:45:00Z"], "o": 1.0, "h": 1.0, "l": 1.0, "c": 9.0, "v": 0}).to_csv(
        tmp_path / "arch" / "proxy" / "5m" / "_NSEI.csv.gz", index=False)
    d = mh.load("5m", "TCS")
    assert list(d["c"]) == [5.0] and str(d["ts"].iloc[0]) == "2026-08-03 09:15:00+05:30"
    assert list(mh.load("5m", "^NSEI")["c"]) == [9.0]
    assert mh.load("5m", "TCS", start="2026-08-04").empty and mh.load("1d", "TCS").empty


def test_loader_joins_store_and_archive_and_rescales_splits(tmp_path, monkeypatch):
    monkeypatch.setattr(mh, "ARCHIVE", str(tmp_path / "arch"))
    os.makedirs(tmp_path / "arch" / "5m")
    pd.DataFrame({"sym": "A.NS", "ts": ["2026-12-01T09:15", "2026-12-21T09:15"], "o": 100.0, "h": 100.0, "l": 100.0,
                  "c": 100.0, "v": 5}).to_csv(tmp_path / "arch" / "5m" / "2026-12-01.csv.gz", index=False)
    st = DirStore(tmp_path / "rel")
    c.collect_yahoo(_book(st, tmp_path, "5m"), ["A.NS"], lambda s, iv, **w: {"A.NS": _bars(["2026-12-21 09:15"], 50.0)})
    c.collect_yahoo(_book(st, tmp_path, "1d"), ["A.NS"],
                    lambda s, iv, **w: {"A.NS": _daily(["2026-12-18"], 50.0, split=2.0)})
    _publish(st, monkeypatch)
    d = mh.load("5m", "A")
    assert list(d["c"]) == [50.0, 50.0] and list(d["v"]) == [10, 5]
    cov = mh.coverage().set_index("dataset")
    assert cov.loc["5m", "rows"] == 1 and cov.loc["1h", "status"] == "not stored yet"


def test_workflow_is_isolated_from_the_live_bot():
    raw = open(WF).read()
    doc = yaml.safe_load(raw)
    on = doc[True]
    for f in (raw, open(os.path.join(ROOT, "scripts", "market_history_collect.py")).read()):
        assert not any(w in f.lower() for w in ("render", "upstash", "kotak"))
    assert "git push" not in raw and "secrets." not in raw
    assert on["push"]["paths"] == ["docs/market_history_request.json"]
    m, h = on["schedule"][0]["cron"].split()[:2]
    ist = (int(h) * 60 + int(m) + 330) % 1440
    assert not 8 * 60 <= ist <= 16 * 60 and int(m) % 5
    assert all(j["timeout-minutes"] < 360 for j in doc["jobs"].values())
    assert all(f'"{d}"' in raw for d in mh.DATASETS)
    assert json.load(open(os.path.join(ROOT, "docs", "market_history_request.json")))["datasets"] == "all"
    assert ".market_data_cache/" in open(os.path.join(ROOT, ".gitignore")).read()


def test_stock_options_are_their_own_dataset(tmp_path, monkeypatch):
    """B-2252: two nearest expiries, strikes within 25% of the stock's nearest future, traded or open; nothing else."""
    head = "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP\n"
    rows = [("FUTSTK", "TCS", "25-Jan-2023", 0, "XX", 3300, 10, 10), ("OPTIDX", "NIFTY", "25-Jan-2023", 18000, "CE", 90, 9, 9)]
    rows += [("OPTSTK", "TCS", e, k, "CE", 5, v, oi) for e, k, v, oi in (
        ("25-Jan-2023", 3400, 7, 0), ("23-Feb-2023", 3500, 0, 50), ("29-Mar-2023", 3400, 7, 7),  # third expiry
        ("25-Jan-2023", 4500, 7, 7), ("25-Jan-2023", 3300, 0, 0))]                                 # too far; dead
    rows += [("OPTSTK", "NOFUT", "25-Jan-2023", 100, "PE", 5, 7, 7)]
    txt = head + "".join(f"{i},{s},{e},{k},{t},{p},{p},{p},{p},{p},{v},1,{oi},0,02-JAN-2023\n" for i, s, e, k, t, p, v, oi in rows)
    d = c.parse_fno(_zip(txt), "sto_nse")
    assert set(d["typ"]) == {"STO"} and list(d.columns) == mh.DATASETS["sto_nse"]["cols"]
    assert list(zip(d["exp"], d["strike"])) == [("2023-01-25", 3400.0), ("2023-02-23", 3500.0)]
    assert set(c.parse_fno(_zip(txt))["typ"]) == {"STF", "IDO"}  # the index dataset is unchanged
    st = DirStore(tmp_path / "rel")
    b = _book(st, tmp_path, "sto_nse")
    kw = {"get": lambda u: (200, _zip(txt)) if "02JAN2023" in u else (404, b""), "today": dt.date(2023, 1, 5), "start": "2023-01-01"}
    assert c.collect_fno(b, **kw) == "ok" and b.m["parts"]["2023-01"]["rows"] == 2
    _publish(st, monkeypatch)
    assert len(mh.load("sto_nse", "TCS", "2023-01-01", "2023-01-31")) == 2
