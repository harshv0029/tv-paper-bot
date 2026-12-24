import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from common import *
import main
syms=sorted(s for s in main.NSE_FULL_UNIVERSE if s.endswith(".NS"))
h=mh.load("1h",syms,"2024-01-01"); h["day"]=h.ts.dt.tz_localize(None).dt.normalize() if h.ts.dt.tz is not None else h.ts.dt.normalize(); h["k"]=h.groupby(["sym","day"]).cumcount()
print(h.groupby("k").size().to_dict())
# B-2137 market by hour
h["val"]=h.c*h.v; H={k:g.groupby("day").val.sum() for k,g in h.groupby("k") if k<7}; V=pd.DataFrame(H).dropna(); 
P={k:g.pivot(index="day",columns="sym",values="c") for k,g in h.groupby("k") if k<7}; O=h[h.k==0].pivot(index="day",columns="sym",values="o")
op=(P[0]/O-1).mean(axis=1); cl=(P[6 if 6 in P else 5]/P[4]-1).mean(axis=1); day=(P[6 if 6 in P else 5]/O-1).mean(axis=1)
ratio=(V/V.shift(1)); more=(ratio>1).sum(axis=1)
fl=pd.DataFrame({"openstrong_closeweak":(op>0)&(cl<0),"openweak_closestrong":(op<0)&(cl>0),"down_more_volume":(day<0)&(more>=5),"up_more_volume":(day>0)&(more>=5),"up_less_volume":(day>0)&(more<=2),"last_hour_heavy_down":(cl<0)&(V[6 if 6 in V else 5]>1.3*V[6 if 6 in V else 5].rolling(20).mean())}).astype(bool)
ix=mh.load("idx1d",["^NSEI"],"2023-06-01").set_index("ts").c
u=pd.read_pickle(L+"u1d.pkl"); u=u[u.ts>="2024-01-02"]
for tf in("4h","1h"):
    e=load("d",tf); e["net"]=e.g-.8; e["ts"]=(e.ts.dt.normalize()-pd.tseries.offsets.BDay(1)); e=e.groupby(["fam","sym","ts"],as_index=False).net.mean(); e["fam"]+="_"+tf; u=pd.concat([u[["fam","sym","ts","net"]],e])
print("B-2137 trades",len(u),pf(u.net)); 
for c in fl:
    on=fl[c].reindex(u.ts).fillna(False).to_numpy(bool); by=u.assign(on=on).groupby("fam").apply(lambda g:pf(g.net[g.on])-pf(g.net[~g.on]) if g.on.sum()>30 else np.nan).dropna(); a=u.ts<"2025-07-01"
    nx=(ix.shift(-6)/ix.shift(-1)-1).reindex(fl.index)*100
    print(f"{c:24} days {fl[c].sum():4} trades {on.sum():6} PF on {pf(u.net[on])} off {pf(u.net[~on])} | first half on {pf(u.net[on&a])} off {pf(u.net[~on&a])} | later on {pf(u.net[on&~a])} off {pf(u.net[~on&~a])} | families better {(by>0).sum()}/{len(by)} | NIFTY next 5 days {nx[fl[c]].mean():.2f}% vs {nx[~fl[c]].mean():.2f}%")
# B-2147 breakout-day reversal
d=mh.load("1d",syms,"2023-06-01","2026-12-21"); out=[]
D1={s:g.set_index("ts").sort_index() for s,g in d.groupby("sym")}
for s,g in h.groupby("sym"):
    x=D1.get(s); 
    if x is None: continue
    a14=pd.Series(np.maximum(x.h-x.l,np.maximum((x.h-x.c.shift()).abs(),(x.l-x.c.shift()).abs()))).rolling(14).mean()
    for n in(20,55):
        top=x.h.rolling(n).max().shift(1); fresh=x.c.shift(1)<=x.h.rolling(n).max().shift(2)
        for dd,b in g.groupby("day"):
            if dd not in top.index or not fresh.get(dd,False) or not np.isfinite(top[dd]): continue
            c=b.c.to_numpy(); o=b.o.to_numpy(); L_=top[dd]
            if len(c)<6: continue
            i=np.flatnonzero(c[:3]>L_)            # break by the 12:15 close
            if not len(i) or i[0]>2: continue
            i=i[0]; back=np.flatnonzero(c[i+1:4]<L_)   # back under the level at a 1h close up to 13:15
            if not len(back): continue
            j=i+1+back[0]
            if j+1>=len(o): continue
            e=c[i]; stop=e-1.5*a14.shift(1).get(dd,np.nan); lo=b.l.to_numpy()[i+1:]; 
            t=x.index.get_loc(dd); 
            hold=c[-1] if lo.min()>stop else stop
            fut=x.iloc[t+1:t+21]; q=None
            if lo.min()<=stop: q=stop
            else:
                for k in range(len(fut)):
                    if fut.l.iloc[k]<=stop: q=min(stop,fut.o.iloc[k]); break
                if q is None and len(fut): q=fut.c.iloc[-1]
            out.append((n,dd,100*(o[j+1]/e-1),100*(hold/e-1),100*(q/e-1) if q is not None else np.nan))
R=pd.DataFrame(out,columns="n day out_now to_close to_20d".split())
for n,g in R.groupby("n"):
    z=g.dropna(); print("B-2147 n",n,"trades",len(z),"exit at once avg",z.out_now.mean().round(3),"pf",pf(z.out_now-.8),"| to the close",z.to_close.mean().round(3),pf(z.to_close-.8),"| original stop, 20 days",z.to_20d.mean().round(3),pf(z.to_20d-.8),"| 24-25H1:",[pf(z[k][z.day<"2025-07-01"]-.8) for k in("out_now","to_close","to_20d")],"later:",[pf(z[k][z.day>="2025-07-01"]-.8) for k in("out_now","to_close","to_20d")])
