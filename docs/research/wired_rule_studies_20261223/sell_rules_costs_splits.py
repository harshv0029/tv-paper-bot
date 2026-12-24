import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from common import *
d=load("d","1d"); d["net"]=d.g-.8
syms=sorted(d.sym.unique()); p=mh.load("1d",syms,"2016-01-01","2026-12-21"); G={s:g.set_index("ts").sort_index() for s,g in p.groupby("sym")}
res=[]
# --- B-2138 sell rules, on the fixed-stop cells with the longest hold
f=d[d.tag.str.contains("exitfixed")&d.tag.str.contains("atr2d5|atr4d0")]; print("B-2138 trades",len(f))
new={k:[] for k in("newhigh_lowvol","bigfall","bigfall_under20","newhigh_from_below200")}
for s,g in f.groupby("sym"):
    x=G[s]; o,h,c,v=(x[k].to_numpy(float) for k in "ohcv"); idx=x.index; n=len(c)
    vm=D.rmean(v,50); hi=c>=D.rmax(c,50); ma20=D.rmean(c,20); ma200=D.rmean(c,200); r=np.r_[0,c[1:]/c[:-1]-1]
    worst=D.lag(D.rmin(r,40)); under=pd.Series((c<ma200).astype(float)).rolling(50).mean().to_numpy()
    R={"newhigh_lowvol":hi&(v<vm),"bigfall":r<np.minimum(worst,-.02),"bigfall_under20":(r<np.minimum(worst,-.02))&(c<ma20),"newhigh_from_below200":hi&(under>.5)}
    e=idx.searchsorted(g.ts)+1; q=idx.searchsorted(g.xt); old=g.g.to_numpy()
    for k,z in R.items():
        w=np.flatnonzero(z); j=np.searchsorted(w,e); j=np.where(j<len(w),w[np.minimum(j,len(w)-1)] if len(w) else 0,10**9)
        hit=(j<q)&(j+1<n); a=np.full(len(g),np.nan); a[hit]=100*(o[j[hit]+1]/o[e[hit]]-1)
        new[k].append(pd.DataFrame(dict(fam=g.fam.values,ts=g.ts.values,old=old,new=np.where(hit,a,old),hit=hit)))
for k,z in new.items():
    z=pd.concat(z); h=z[z.hit]; late=z.ts>="2022-01-01"
    by=z.groupby("fam").apply(lambda q:pf(q.new-.8)-pf(q.old-.8))
    print(f"{k:24} fires in {len(h)/len(z)*100:.0f}% | PF all old {pf(z.old-.8)} new {pf(z.new-.8)} | since 2022 old {pf(z.old[late]-.8)} new {pf(z.new[late]-.8)} | on the trades it cuts: old avg {h.old.mean():.2f} new {h.new.mean():.2f} | families better {(by>0).sum()}/{len(by)}")
# --- one observation per family, stock, day
u=d.groupby(["fam","sym","ts"],as_index=False).agg(net=("net","mean"),cr=("cr","first"),stop=("stop","mean"),held=("held","mean"))
print("base",len(u),pf(u.net),"since 2022",pf(u.net[u.ts>="2022"]))
sp=np.zeros(len(u),bool)
for s,g in u.groupby("sym"):
    x=G[s]; ex=np.flatnonzero(x["split"].to_numpy()>0); i=x.index.searchsorted(g.ts); 
    if len(ex): j=np.searchsorted(ex,i,side="right")-1; sp[g.index]=(j>=0)&(i-ex[np.maximum(j,0)]<=20)
print("within 20 days after a split:",sp.sum(),pf(u.net[sp]),"rest",pf(u.net[~sp]))
# --- B-2156
S=[];
for s,x in G.items():
    h,l,c,v=(x[k].to_numpy(float) for k in("h","l","c","v")); 
    b=np.log(h/l)**2; B=b[1:]+b[:-1]; H=np.maximum(h[1:],h[:-1]); Lw=np.minimum(l[1:],l[:-1]); gm=np.log(H/Lw)**2; k=3-2*2**.5
    a=(np.sqrt(2*B)-np.sqrt(B))/k-np.sqrt(gm/k); cs=2*(np.exp(a)-1)/(1+np.exp(a)); cs=np.clip(np.r_[0,cs],0,None)
    am=np.abs(np.r_[0,c[1:]/c[:-1]-1])/(c*v/1e7+1e-9)*100
    S.append(pd.DataFrame(dict(sym=s,ts=x.index,cs=pd.Series(cs).rolling(60,min_periods=30).mean().to_numpy()*100,am=pd.Series(am).rolling(60,min_periods=30).median().to_numpy())))
S=pd.concat(S); u=u.merge(S,on=["sym","ts"],how="left"); d=d.merge(S,on=["sym","ts"],how="left")
print("own spread estimate %, quantiles",u.cs.quantile([.1,.5,.9]).round(2).tolist())
d["net2"]=d.g-np.fmax(.8,d.cs.fillna(0)+.35)   # own spread (round trip) plus the fixed charges, never under 0.8
a=d.groupby("tag").agg(n=("net","size"),p=("net",pf),q=("net2",pf)); a=a[a.n>=30]; print("cells",len(a),"above 1.00 at 0.8%:",(a.p>1).sum(),"of these under 1.00 at the stock's own cost:",((a.p>1)&(a.q<=1)).sum(),"trades that cost more than 0.8%:",round((d.cs+.35>.8).mean()*100,1),"%")
u["q"]=u.groupby(u.ts.dt.year).am.transform(lambda x:pd.qcut(x,5,labels=False,duplicates="drop")); print("illiquidity fifth (0 = easiest to trade)",{int(k):(len(g),pf(g.net),pf(g.net[g.ts>="2022"])) for k,g in u.groupby("q")})
u.to_pickle(L+"u1d.pkl")
