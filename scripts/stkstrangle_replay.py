"""B-2259: the shipped fno_stkstrangle_paper.py replayed on daily NSE stock-option prices.
    PYTHONPATH=.:<strg dir> python3 scripts/stkstrangle_replay.py <strg dir> <out.json> [stock ...]
<strg dir> holds docs/research/b2259_stock_strangle_{prep,sim}.py's working files (g3/*.npy, liq.pkl) and sim.py.
Each day the module's own tick() sees the opening prices, then each leg at its day's high (the other leg at the last close; a stop is
filled at its level + 5%, or at a worse open), then the closing prices at 15:05 and 15:11. No order, no network."""
import contextlib
import datetime as dt
import glob
import io
import json
import os
import re
import sqlite3
import sys
import types
from multiprocessing import Pool

import numpy as np
import pandas as pd

SRC, OUT = sys.argv[1], sys.argv[2]
os.chdir(SRC)
sys.argv = sys.argv[:1]
import stk3sim as X  # noqa: E402  (the research loader)

import fno_multileg as fml  # noqa: E402
import fno_stkstrangle_paper as P  # noqa: E402
import fno_strangle_paper as S  # noqa: E402

TAG = P.variants()[0]["tag"]
REPO = os.path.dirname(os.path.abspath(P.__file__))


def engine(state):
    """`m` with the real table and the real open/close functions of main.py (their source, run in a small namespace)."""
    src = open(os.path.join(REPO, "main.py")).read()
    ns = dict(json=json, _fml=fml, _FNO_ML_HEALTH={"entries": 0, "exits": 0, "last_error": None}, _fno_ml_skip=lambda *a: state["skips"].append(a[1]),
              _fno_ml_name=lambda t: t)
    for f in ("_fno_ml_open", "_fno_ml_close"):
        exec(re.search(rf"^def {f}\(.*?(?=^def |^#|^[A-Z_@])", src, re.S | re.M).group(0), ns)
    ddl = re.search(r"CREATE TABLE IF NOT EXISTS fno_ml_paper_trades.*?\)\s*(?=\"\"\"|;)", src, re.S).group(0)
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(ddl)
    m = types.SimpleNamespace(**{k: ns[k] for k in ("_fml", "_fno_ml_open", "_fno_ml_close", "_FNO_ML_HEALTH", "_fno_ml_name", "_fno_ml_skip")},
                              _FNO_ML_TABLE="t", sync_generic_tables_external=lambda **k: None, _news_blocks_entry=lambda *a, **k: None,
                              _nse_regular_trading_day=lambda d: (d.date() if isinstance(d, dt.datetime) else d) in state["cal"],
                              _news_live_ltp=lambda s: state["spot"], _fno_label=lambda r: f"{r['underlying']} {r['strikePrice']} {r['optionType']} {r['expiryDate']}",
                              _fno_kotak_contracts=lambda u: ([(e,) for e in state["exps"]], None),
                              _fno_kotak_quote_rows=lambda toks, seg: {t: {"ltp": state["px"](t), "last_volume": state["vol"](t)} for t in toks})
    return m, conn


def one(s):
    X.F, X.IX = F, IX
    g = X_frame(s)
    D = X.load(g)
    _, days, di, spot, ch, ex, oh, lot = D
    st = {"cal": CAL, "skips": [], "exps": [], "spot": 0.0}
    m, conn = engine(st)
    P.NAMES, P.PASS_BUDGET_S = (s,), 1e9
    jump = np.abs(np.diff(np.log(spot))) > .22
    iso = dt.date.fromisoformat

    def cell(t, i):
        e, k, cp = t.split("|")
        a, ks, M, V = ch[(e, cp)]
        j = int(np.searchsorted(ks, float(k)))
        return e, float(k), cp, a, j, M, V, oh[(e, cp)]

    def close_px(t, i):
        e, k, cp, *_ = cell(t, i)
        return (X.mark(D, (cp, e, k), i) or 0.0) if i >= cell(t, i)[3] else 0.0

    def ready(u, exp):
        e = str(exp)
        P._ST["ready"][u] = [(exp, float(k), cp, f"{e}|{float(k)}|{cp}", 1) for cp in ("CE", "PE") for k in ch[(e, cp)][1]]
        return True
    P._load = ready
    out, buf = [], io.StringIO()
    with contextlib.redirect_stdout(buf):
        for e in ex:
            t1 = di[e]
            t0 = t1 - P.SESSIONS_IN
            if t0 < 0 or S.sessions_between(m, iso(days[t0]), iso(e)) != P.SESSIONS_IN or jump[t0:t1].any():
                continue
            st["exps"] = [iso(e)]
            for i in range(t0, t1 + 1):
                d = iso(days[i])

                def look(h, mi, px):
                    st["px"] = px
                    P.tick(m, conn, now=dt.datetime(d.year, d.month, d.day, h, mi), now_ts=1e9 + i * 86400 + h * 3600 + mi * 60, force=True)
                st["vol"] = lambda t, i=i: (lambda c: float(c[6][i - c[3], c[4]]) if 0 <= i - c[3] < len(c[5]) else 0.0)(cell(t, i))
                st["spot"] = float(spot[i])
                if i > t0:
                    row = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open'").fetchone()
                    if row is None:
                        break
                    prev = {lg["token"]: lg["last"] for lg in S.live_legs(json.loads(row["legs"]))}

                    def bar(t, w):
                        c = cell(t, i)
                        r = i - c[3]
                        return float(c[7][w][r, c[4]]) if 0 <= r < len(c[5]) and c[6][r, c[4]] > 0 else 0.0
                    look(9, 20, lambda t: bar(t, 0) or prev.get(t, 0.0))
                    row = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open'").fetchone()
                    for x in prev:                                                    # each leg at its high, the other unchanged
                        if row is None:
                            break
                        legs = json.loads(row["legs"])
                        for lg in S.live_legs(legs):
                            lg["last"] = prev[lg["token"]]
                        credit = json.loads(row["entry_meta"])["credit"]
                        level = prev[x] + max(fml.mark(legs) - fml.mark(legs, "entry") + P.STOP_X_CREDIT * credit, 0.05 * prev[x])
                        if bar(x, 1) >= level:
                            look(12, 0, lambda t, x=x, level=level: 1.05 * level if t == x else prev.get(t, 0.0))
                            row = conn.execute("SELECT * FROM fno_ml_paper_trades WHERE status = 'open'").fetchone()
                look(15, 5, lambda t, i=i: close_px(t, i))
                if i > t0:
                    look(15, 11, lambda t, i=i: close_px(t, i))
            r = conn.execute("SELECT * FROM fno_ml_paper_trades ORDER BY id DESC LIMIT 1").fetchone()
            if r is not None and r["day"] == days[t0]:
                sp = json.loads(r["entry_meta"])["spot"]
                out.append((s, r["day"], e, r["status"], r["close_reason"], (r["net_pts"] or 0) / sp * 100, json.loads(r["entry_meta"])["adjusts"], m._FNO_ML_HEALTH["last_error"]))
    return out


def X_frame(s):
    g = []
    for f in F:
        a = np.load(f, mmap_mode="r")
        i, j = IX[f].get(s, (0, 0))
        if j > i:
            g.append(np.array(a[i:j]))
    g = np.concatenate(g)

    def t(k):
        return np.datetime_as_string(g[k].astype("i8").astype("datetime64[D]"))
    return pd.DataFrame({"date": t("date"), "exp": t("exp"), "cp": np.where(g["ce"], "CE", "PE"), **{k: g[k] for k in ("strike", "o", "h", "px", "vol", "spot", "lot")}})


def pf(v):
    return round(float(v[v > 0].sum() / -v[v < 0].sum()), 2) if (v < 0).any() else None


if __name__ == "__main__":
    F, IX, CAL = sorted(glob.glob("g3/*.npy")), {}, set()
    for f in F:
        a = np.load(f, mmap_mode="r")
        u, i, n = np.unique(a["s"], return_index=True, return_counts=True)
        IX[f] = {x: (b, b + c) for x, b, c in zip(u, i, n)}
        CAL |= {dt.date(1970, 1, 1) + dt.timedelta(days=int(x)) for x in np.unique(a["date"])}
    names = sorted({s for f in F for s in IX[f]})
    with Pool(4, maxtasksperchild=8) as p:
        L = [x for r in p.imap_unordered(one, names, 1) for x in r]
    d = pd.DataFrame(L, columns="s day exp status why net adj err".split())
    d["y"] = d.day.str[:4].astype(int)
    q = pd.read_pickle("liq.pkl")
    q["y"] = q.m.str[:4].astype(int)
    q = q.groupby(["y", "s"]).v.sum().reset_index()
    q["rk"] = q.groupby("y").v.rank(ascending=False)
    d = d.merge(q.assign(y=q.y + 1)[["y", "s", "rk"]], on=["y", "s"], how="left")
    d.to_pickle("replay.pkl")
    rng, res = np.random.default_rng(1), {}
    for nm, g in (("all", d), ("top60_prev_year", d[d.rk <= 60]), ("list_2026_in_all_years", d[d.s.isin(P.NAMES)])):
        g = g[g.status == "closed"]
        v, M = g.net.values, g.exp.str[:7].values
        by = [v[M == x] for x in np.unique(M)]
        b = [pf(np.concatenate([by[j] for j in rng.integers(0, len(by), len(by))])) for _ in range(300)]
        res[nm] = dict(trades=len(v), pfnet=pf(v), ci95=[float(np.quantile(b, .025)), float(np.quantile(b, .975))], win_pct=round(100 * float((v > 0).mean())),
                       worst_pct=round(float(v.min()), 1), by_year={int(y): pf(x.net.values) for y, x in g.groupby("y")}, exits={k.split(":")[0]: int(c) for k, c in g.why.value_counts().items()},
                       adjusted=int((g.adj > 0).sum()))
    res["not_closed"], res["errors"] = int((d.status != "closed").sum()), sorted({str(x) for x in d.err if x})[:3]
    json.dump(res, open(OUT, "w"), indent=1)
    print(json.dumps(res))
