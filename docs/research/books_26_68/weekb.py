"""Shares, long only, the 250 real-money symbols, daily 2016-2026 adjusted, 0.8% cost: entry next open, and 10:15 next day for 2024-26."""
import sys,glob,json,time,numpy as np,pandas as pd,warnings,multiprocessing as mp; warnings.filterwarnings("ignore"); T0=time.time(); S=sys.argv[1]; sys.path.insert(0,S+"/b26"); from sigb import sigs
C_="/home/user/tv-paper-bot/.market_data_cache/"; U=set(json.load(open(S+"/ob/syms.json"))); d=pd.concat([x[x.sym.isin(U)] for x in(pd.read_csv(f) for f in sorted(glob.glob(C_+"1d__*.csv.gz")))]); tc="ts" if "ts" in d else "date"
d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P=lambda k:(d[k]*r).groupby([d.ts,d.sym]).last().unstack(); O,H,L,C=(P(k) for k in"ohlc"); V=d.groupby(["ts","sym"]).v.last().unstack(); ok=C.notna().sum(axis=1)>100; O,H,L,C,V=(x[ok] for x in(O,H,L,C,V)); W=pd.Grouper(freq="W-FRI"); O,H,L,C,V=O.groupby(W).first(),H.groupby(W).max(),L.groupby(W).min(),C.groupby(W).last(),V.groupby(W).sum(); ok=C.notna().sum(axis=1)>100; O,H,L,C,V=(x[ok] for x in(O,H,L,C,V)); cal=C.index; pc=C.shift(); A=(np.fmax(H,pc)-np.fmin(L,pc)).rolling(14).mean(); lg=np.log; G=sigs(lg(O),lg(H),lg(L),lg(C),V,cal); S50=C.rolling(50).mean(); tu=((C>S50)&(S50>S50.shift(10))); td=((C<S50)&(S50<S50.shift(10))); print(C.shape,cal[0].date(),cal[-1].date(),f"{time.time()-T0:.0f}s",flush=True)
Oa,Ha,La,Ca,Aa=(x.values for x in(O,H,L,C,A)); T=len(cal); yr=cal.year.values
import re; src=open("/dev/shm/b5/base.py").read(); exec("H=20\n"+src[src.index("def sim("):src.index("def mask(")])
def paths(m):
    i,j=np.nonzero(m); k=(i+21<T)&(i>60); i,j=i[k],j[k]; ix=i[:,None]+1+np.arange(20); jj=j[:,None]; o,h,l,c=(x[ix,jj] for x in(Oa,Ha,La,Ca)); e=o[:,0]; a=Aa[i,j]; q=e[:,None]; ok=(e>0)&(a>0)&np.isfinite(c).all(1)&np.isfinite(o).all(1)&(np.abs(c/q-1)<.6).all(1)&(np.abs(o[:,0]/Ca[i,j]-1)<.2); f=lambda x:(x/q-1)[ok]; return f(o),f(h),f(l),f(c),(a/e)[ok],i[ok]
def job(a):
    nm,f=a; m=G[nm]; m=m if f=="all" else m&(tu if f=="up" else td); p=paths(m.values); i=p[5]; out=[]
    if len(i)<150: return out
    y=yr[i]
    for hd in(1,4,12):
        for k in(1.5,2.5,4):
            for ex in("time","1.5R","2R","3R","tr1R","be.5"):
                r,dd=sim(p,k,ex,hd); x=r-.008; by=[pf(x[y==z]) for z in range(2017,2027)]; out.append((nm,f,k,ex,hd,len(x),pf(x),pf(r-.0035),pf(x[y<2021]),pf(x[(y>2020)&(y<2024)]),pf(x[y>=2024]),pf(np.sort(x)[:-max(3,len(x)//200)]),sum(b>1 for b in by if b==b),(x>0).mean(),100*x.mean(),dd.mean()))
    return out
J=[(n,f) for n in G for f in("all","up","down")]+[("ALL",f) for f in("all","up","down")]; rng=np.random.default_rng(0); G["ALL"]=pd.DataFrame(rng.random(C.shape)<.06,cal,C.columns)&C.notna()
with mp.get_context("fork").Pool(2) as po: Q=[x for o in po.imap_unordered(job,J) for x in o]
q=pd.DataFrame(Q,columns="rule trend k ex hold n pf pf35 a1620 b2123 c2426 trim yrs win avg d".split()); q.to_pickle("/dev/shm/b5/weekb.pkl"); print(f"{time.time()-T0:.0f}s cells",len(q),"PF>1",(q.pf>1).mean()); print("any share:",q[q.rule=="ALL"].sort_values("pf").tail(4).round(2).to_string(index=False))
g=q[(q.pf>1)&(q[["a1620","b2123","c2426","trim"]].min(axis=1)>1)&(q.yrs>=6)&(q.rule!="ALL")].sort_values("pf",ascending=False).groupby("rule").head(1); print(g.round(2).head(40).to_string(index=False))
