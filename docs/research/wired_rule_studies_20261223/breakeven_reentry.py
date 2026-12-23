import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from common import *
# B-1705 breakeven after +x%
d=load("d","1d"); syms=sorted(d.sym.unique()); p=mh.load("1d",syms,"2016-01-01","2026-12-21"); G={s:g.set_index("ts").sort_index() for s,g in p.groupby("sym")}
f=d[d.tag.str.contains("exitfixed|exittrail_|exittrail5pct")]; f=f.assign(kind=np.where(f.tag.str.contains("exitfixed"),"fixed stop","trailing stop")); print("trades",len(f))
Z={}
for s,g in f.groupby("sym"):
    x=G[s]; o,h,l,c=(x[k].to_numpy(float) for k in "ohlc"); n=len(c); e=x.index.searchsorted(g.ts)+1; q=x.index.searchsorted(g.xt); old=g.g.to_numpy(); H=int((q-e).max())+1
    j=np.minimum(e[:,None]+np.arange(H),n-1); inn=(e[:,None]+np.arange(H))<=q[:,None]; ep=o[e][:,None]; Cx=np.maximum.accumulate(np.where(inn,c[j],0),axis=1)
    for t in(1,2,3,4):
        armed=np.c_[np.zeros(len(e),bool),(Cx>=ep*(1+t/100))[:,:-1]]&inn; st=ep*1.0085
        hit=armed&(l[j]<=st); any_=hit.any(1); k=hit.argmax(1); r=np.arange(len(e)); px=np.minimum(o[j[r,k]],st[:,0]); new=np.where(any_,100*(px/ep[:,0]-1),old)
        Z.setdefault(t,[]).append(pd.DataFrame(dict(fam=g.fam.values,kind=g.kind.values,ts=g.ts.values,old=old,new=new,hit=any_,d0=q-e+1,d1=np.where(any_,k+1,q-e+1))))
for t,z in Z.items():
    z=pd.concat(z)
    for kd,y in z.groupby("kind"):
        late=y.ts>="2022-01-01"; by=y.groupby("fam")[["old","new"]].apply(lambda q:pf(q.new-.8)-pf(q.old-.8)); print(f"B-1705 +{t}% {kd:14} n {len(y)} moved to breakeven and hit {y.hit.mean()*100:.0f}% | PF old {pf(y.old-.8)} new {pf(y.new-.8)} | since 2022 {pf(y.old[late]-.8)} -> {pf(y.new[late]-.8)} | %/day {(y.old-.8).sum()/y.d0.sum():.4f} -> {(y.new-.8).sum()/y.d1.sum():.4f} | families better {(by>0).sum()}/{len(by)}")
# grid: breakeven exits against the fixed stop, same rule and stop width
d["base"]=d.tag.str.replace(r"exit[a-z0-9]+","exitX",regex=True); d["ex"]=d.tag.str.extract(r"exit([a-z0-9]+)")[0]
a=d.groupby(["base","ex"]).g.agg(lambda q:pf(q-.8)).unstack(); 
for e in("be05r","be1r"):
    if e in a: q=a.dropna(subset=["fixed",e]); print("grid",e,len(q),"better than fixed",(q[e]>q.fixed).sum(),"median",q[e].median(),"vs",q.fixed.median())
# B-2041 re-entry after a losing stop
for tf in("1d","4h","1h"):
  for pre in("d","ds"):
    e=load(pre,tf); e["net"]=e.g-.8; e=e.sort_values(["tag","sym","ts"]); same=(e.tag==e.tag.shift())&(e.sym==e.sym.shift()); gap=(e.ts-e.xt.shift()).where(same); lost=(e.g.shift()<=-.95*e.stop.shift())&same
    dd=(e.ts.dt.normalize()-e.xt.shift().dt.normalize()).dt.days.where(same)
    r=[(n,int(m.sum()),pf(e.net[m])) for n,m in(("first / after no stop",~lost),("same day",lost&(dd==0)),("1-3 days",lost&dd.between(1,3)),("4-10 days",lost&dd.between(4,10)),("11-30",lost&dd.between(11,30)),("over 30",lost&(dd>30)))]
    print("B-2041",tf,"long" if pre=="d" else "short",r)
