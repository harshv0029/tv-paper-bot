"""Weekly and 4-hour book signals traded as stock futures (0.10%): in at the next morning's open, daily bars, F&O shares of that day only, same-day control."""
import sys; S=sys.argv[1]; sys.path.insert(0,S+"/b26"); from sigb import sigs; from lens import lens; exec(open("/dev/shm/b5/base.py").read().replace('"sp.pkl"','"/dev/shm/b5/sp.pkl"')); import glob,json,multiprocessing as mp; lg=np.log; C_="/home/user/tv-paper-bot/.market_data_cache/"; EL=elig.astype(bool); names=list(C.columns)
def both(o,h,l,c,v,ix): return {**{(r,1):m for r,m in sigs(lg(o),lg(h),lg(l),lg(c),v,ix).items()},**{(r,-1):m for r,m in sigs(-lg(o),-lg(l),-lg(h),-lg(c),v,ix,-1).items()}}
MS={}
# weekly, from 2016
d=pd.concat([x[x.sym.isin({n+".NS" for n in names}|set(names))] for x in(pd.read_csv(f) for f in sorted(glob.glob(C_+"1d__*.csv.gz")))]); d["sym"]=d.sym.str.replace(".NS","",regex=False); tc="ts" if "ts" in d else "date"
d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P=lambda k:(d[k]*r).groupby([d.ts,d.sym]).last().unstack(); o,h,l,c=(P(k) for k in"ohlc"); v=d.groupby(["ts","sym"]).v.last().unstack(); ok=c.notna().sum(axis=1)>90; o,h,l,c,v=(x[ok] for x in(o,h,l,c,v)); print("1d",c.shape,flush=True)
wk=c.index.to_period("W-FRI"); last=pd.Series(c.index,c.index).groupby(wk).last(); G_=lambda x,f:getattr(x.groupby(wk),f)(); w=[G_(o,"first"),G_(h,"max"),G_(l,"min"),G_(c,"last"),G_(v,"sum")]; ix=pd.DatetimeIndex(last.values)
for x in w: x.index=ix
for (r,dr),m in both(*w,ix).items(): MS["wk",r,dr]=m.reindex(index=cal,columns=names,fill_value=False).fillna(False).values.astype(bool)
# 4h, from 2024: the signals of the day's last (or first) candle are known at the close
f=[]
for p in sorted(glob.glob(C_+"1h__*.csv.gz")): x=pd.read_csv(p,usecols=["sym","ts","o","h","l","c","v"]); x["sym"]=x.sym.str.replace(".NS","",regex=False); f.append(x[x.sym.isin(names)])
x=pd.concat(f).drop_duplicates(["sym","ts"]).sort_values(["sym","ts"]); t=x.ts+19800; mm=(t%86400)//60; x=x[(mm>=555)&(mm<930)]; t=x.ts+19800; mm=(t%86400)//60; x["b"]=t//86400*86400+np.where(mm<795,555,795)*60; x=x.groupby(["sym","b"]).agg(o=("o","first"),h=("h","max"),l=("l","min"),c=("c","last"),v=("v","sum")).reset_index(); Q=lambda k:x.pivot(index="b",columns="sym",values=k); o,h,l,c,v=(Q(k).astype(float) for k in"ohlcv"); ok=c.notna().sum(axis=1)>c.shape[1]*.3; o,h,l,c,v=(z[ok] for z in(o,h,l,c,v)); jj=o/c.shift(); bad=(jj<.6)|(jj>1.7); fac=jj.where(bad,1).fillna(1)[::-1].cumprod()[::-1].shift(-1).fillna(1); o,h,l,c=(z*fac for z in(o,h,l,c)); ix=pd.to_datetime(c.index,unit="s"); print("4h",c.shape,ix[0],flush=True)
for z in(o,h,l,c,v): z.index=ix
dd=ix.normalize(); aft=ix.hour>=13
for (r,dr),m in both(o,h,l,c,v,ix).items():
    m=m.astype(bool)
    for nm,mm in(("4h",m[aft]),("4hAny",m)): a=mm.groupby(mm.index.normalize()).max(); MS[nm,r,dr]=a.reindex(index=cal,columns=names,fill_value=False).fillna(False).values.astype(bool)
S50=C.rolling(50).mean(); tu=((C>S50)&(S50>S50.shift(10))).values; td=((C<S50)&(S50<S50.shift(10))).values; E_=EL.values&(C>0).values; TR={"all":E_,"up":E_&tu,"down":E_&td}; yr=cal.year.values
def one(a):
    key,f=a; tf,r,dr=key; mm=MS[key]&TR[f]; out=[]
    if mm.sum()<60: return out
    if mm.sum()>20000: mm=mm&(np.random.default_rng(3).random(mm.shape)<20000/mm.sum())
    cnt=mm.sum(1); rng=np.random.default_rng(2); c=np.zeros_like(mm)
    for d in np.flatnonzero(cnt): w=np.flatnonzero(TR[f][d]&~mm[d]); c[d,rng.choice(w,min(len(w),max(20,cnt[d])),replace=False)]=True
    p=paths(mm,dr); q=paths(c,dr); i=p[5]
    if len(i)<60: return out
    T3=np.array_split(np.unique(i),3)
    for hd in(5,10,20):
        for k in(1,2.5,4):
            for ex in("time","1.5R","3R","be1"):
                x=sim(p,k,ex,hd)[0]-.001; y=sim(q,k,ex,hd)[0]-.001; s=pd.Series(x); b=s.groupby(i).sum().sort_values().index[-5:]; dx=s.groupby(i).mean(); e=(dx-pd.Series(y).groupby(q[5]).mean()).dropna(); out.append((tf,r,dr,f,hd,k,ex,len(x),pf(x),pf(y),*(pf(x[(i>=t[0])&(i<=t[-1])]) for t in T3),pf(x[~np.isin(i,b)]),pf(dx.values),e.mean()/e.std()*len(e)**.5,100*x.mean(),(x>0).mean()))
    return out
J=[(k,f) for k in MS for f in TR]
with mp.get_context("fork").Pool(4) as po: Z=[x for o_ in po.imap_unordered(one,J,chunksize=4) for x in o_]
q=pd.DataFrame(Z,columns="tf rule dr trend hold k ex n pf ctl p1 p2 p3 no5 one t avg win".split()); q.to_pickle("/dev/shm/b5/wk4f.pkl"); print(len(q),f"{time.time()-T0:.0f}s"); print(q.groupby(["tf","dr"]).pf.agg(["size","median",lambda x:(x>1).mean()]).round(2))
g=q[(q.pf>1.1)&(q[["p1","p2","p3","no5","one"]].min(axis=1)>1)&(q.pf>q.ctl)&(q.t>1.5)].sort_values("t",ascending=False).groupby(["tf","rule","dr"]).head(1); print(len(g)); print(g.round(2).head(70).to_string(index=False))
