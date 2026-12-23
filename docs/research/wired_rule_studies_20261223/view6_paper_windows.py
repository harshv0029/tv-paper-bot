import json,numpy as np,pandas as pd,sys
L=__import__("os").environ["STUDY_DIR"] + "/"; sys.path[:0]=["."]
r=json.load(open(L+"t_fno_momo_paper_trades.json"));d=pd.DataFrame(r["rows"] if isinstance(r,dict) else r)
d=d[d.status=="closed"].copy(); d["t"]=pd.to_datetime(d.opened_ts+19800,unit="s"); d["hr"]=d.t.dt.hour+d.t.dt.minute/60
d["net"]=d.observed_net_pct.fillna(d.net_pct); d["fam"]=np.where(d.tag.str.contains("pullback"),"pullback","momentum")
m=d.entry_meta.map(lambda s:(json.loads(s) if isinstance(s,str) else {}).get("metrics",{}) or {}); d["dte"]=m.map(lambda x:x.get("days_to_expiry")).astype(float); d["ipct"]=d.entry_meta.map(lambda s:(json.loads(s) if isinstance(s,str) else {}).get("index_pct")).astype(float).abs()
print(len(d),"closed",d.day.nunique(),"days"); d["k"]=d.contract+d.t.dt.floor("5min").astype(str)
u=d.groupby(["k","fam","day","underlying","option_type"],as_index=False).agg(net=("net","mean"),hr=("hr","first"),dte=("dte","first"),ipct=("ipct","first"),n=("net","size"))
def pf(x): l=-x[x<0].sum(); return round(x[x>0].sum()/l,2) if l>0 else np.nan
def show(n,g):
    if not len(g): return
    a,b=g[g.day<"2026-12-09"],g[g.day>="2026-12-09"]; dd=g.groupby("day").net.sum()
    print(f"{n:38} n {len(g):5} days {g.day.nunique():3} PF {pf(g.net)} (to 08-Dec {pf(a.net)}, after {pf(b.net)}) avg {g.net.mean():.2f}% days up {(dd>0).mean()*100:.0f}% without best day {pf(g[g.day!=dd.idxmax()].net)}")
for f in("pullback","momentum"):
    g=u[u.fam==f]; show(f,g)
    for a,b,n in((9,11,"09-11"),(11,13,"11-13"),(13,15.5,"13-15:30")): show(f+" "+n,g[(g.hr>=a)&(g.hr<b)])
    for s in g.underlying.value_counts().index[:5]: show(f+" "+s,g[g.underlying==s])
    for a,b in((0,1),(1,3),(3,40)): show(f+f" days to expiry {a}-{b}",g[(g.dte>=a)&(g.dte<b)])
    q=g.ipct.quantile([.33,.67]).values
    for a,b,n in((0,q[0],"small"),(q[0],q[1],"middle"),(q[1],99,"large")): show(f+f" index move {n} (<{b:.2f}%)",g[(g.ipct>=a)&(g.ipct<b)])
import market_history as mh
v=mh.load("idx1d",["^INDIAVIX"],"2025-01-01").set_index("ts").c; pr=v.shift(1)
day=pd.to_datetime(u.day); u["vix"]=v.reindex(day,method="ffill").values; u["vp"]=v.rolling(250,min_periods=100).rank(pct=True).reindex(day-pd.Timedelta(days=1),method="ffill").values
print(u.vix.describe()[["min","50%","max"]].to_dict())
for a,b in((0,11),(11,12),(12,13),(13,99)): show(f"all, VIX {a}-{b}",u[(u.vix>=a)&(u.vix<b)])
for a,b in((0,.33),(.33,.67),(.67,1.1)): show(f"all, VIX 1y rank {a}-{b}",u[(u.vp>=a)&(u.vp<b)])
