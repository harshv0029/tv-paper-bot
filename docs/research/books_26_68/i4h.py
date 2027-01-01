import sys,glob,json,time,numpy as np,pandas as pd,warnings,multiprocessing as mp; warnings.filterwarnings("ignore"); T0=time.time(); S,TF=sys.argv[1],"4h"; sys.path.insert(0,S+"/b26"); from sigb import sigs
C_="/home/user/tv-paper-bot/.market_data_cache/"; syms=set(json.load(open(S+"/ob/syms.json"))); f=[]
for p in sorted(glob.glob(f"{C_}1h__*.csv.gz")): d=pd.read_csv(p,usecols=["sym","ts","o","h","l","c","v"]); f.append(d[d.sym.isin(syms)])
d=pd.concat(f).drop_duplicates(["sym","ts"]).sort_values(["sym","ts"]); t=d.ts+19800; mm=(t%86400)//60; d["b"]=t//86400*86400+np.where(mm<795,555,795)*60-19800; d=d.groupby(["sym","b"],sort=False).agg(o=("o","first"),h=("h","max"),l=("l","min"),c=("c","last"),v=("v","sum")).reset_index().rename(columns={"b":"ts"}); t=d.ts+19800; m=(t%86400)//60-555; d=d[(m>=0)&(m<375)&(d.o>0)]; P=lambda k:d.pivot(index="ts",columns="sym",values=k)
O,H,L,C,V=(P(k).astype("float32" if TF=="5m" else float) for k in "ohlcv"); ok=C.notna().sum(axis=1)>len(C.columns)*.3; O,H,L,C,V=(x[ok] for x in(O,H,L,C,V)); cal=pd.to_datetime(C.index+19800,unit="s"); 
for x in(O,H,L,C,V): x.index=cal
# undo split jumps: scale by overnight jump beyond 30%
j=C/C.shift(); jj=(O/C.shift()); bad=(jj<.6)|(jj>1.7); fac=(1/jj.where(bad,1)).fillna(1)[::-1].cumprod()[::-1].shift(-1).fillna(1); fac=(jj.where(bad,1)).fillna(1)[::-1].cumprod()[::-1].shift(-1).fillna(1)
O,H,L,C=(x*fac for x in(O,H,L,C)); lg=np.log; GL=sigs(lg(O),lg(H),lg(L),lg(C),V,cal); GS=sigs(-lg(O),-lg(L),-lg(H),-lg(C),V,cal,-1)
pc=C.shift(); A=(np.maximum(H,pc)-np.minimum(L,pc)).rolling(14).mean(); day=(cal.normalize().asi8//86400_000_000_000); mn=(cal.hour*60+cal.minute-555).values; BM={"5m":5,"15m":15,"4h":240}[TF]; lastbar=mn>=780
E=C.ewm(span=50,adjust=False).mean(); up=E>E.shift(10); print(TF,C.shape,cal[0],cal[-1],f"{time.time()-T0:.0f}s",flush=True)
Oa,Ha,La,Ca,Aa=(x.values.astype(float) for x in(O,H,L,C,A)); T=len(cal); cut=T//2
def paths(m,dr,Hz,same):
    i,j=np.nonzero(m); k=(i+Hz+1<T)&(i>60); i,j=i[k],j[k]
    if same: k=(day[i+1]==day[i])&~lastbar[i+1]; i,j=i[k],j[k]
    if len(i)>40000: k=np.sort(np.random.default_rng(0).choice(len(i),40000,replace=False)); i,j=i[k],j[k]
    ix=i[:,None]+1+np.arange(Hz); jj=j[:,None]; o,h,l,c=(x[ix,jj] for x in(Oa,Ha,La,Ca)); e=o[:,0]; a=Aa[i,j]; v=(day[ix]==day[i][:,None])&~(np.maximum.accumulate(np.concatenate([np.zeros((len(i),1),bool),lastbar[ix][:,:-1]],1),1)) if same else np.ones_like(c,bool)
    ok=(e>0)&(a>0)&np.isfinite(np.where(v,c,0)).all(1)&np.isfinite(np.where(v,o,0)).all(1)&(np.abs(np.where(v,c/e[:,None]-1,0))<.5).all(1); q=e[:,None]; f=lambda x:(dr*(x/q-1))[ok]
    return f(o),f(h if dr>0 else l),f(l if dr>0 else h),f(c),(a/e)[ok],i[ok],v[ok]
def sim(p,k,ex):
    O,B,W,C,a,_,v=p;n=len(a);R=k*a;st=-R.copy();res=np.full(n,np.nan);best=np.zeros(n);cl=np.zeros(n);tg={"1R":1,"1.5R":1.5,"2R":2,"3R":3}.get(ex);d=np.zeros(n)
    for j in range(C.shape[1]):
        op=np.isnan(res)&v[:,j]; d[op]=j+1; h=op&(W[:,j]<=st); res[h]=np.minimum(st,O[:,j])[h] if j else st[h]
        if tg: h=np.isnan(res)&op&(B[:,j]>=tg*R); res[h]=(tg*R)[h]
        cl=np.where(op,C[:,j],cl); best=np.maximum(best,cl)
        if ex=="tr1R": st=np.where(best>=R,np.maximum(st,best-R),st)
        elif ex=="trA": st=np.maximum(st,best-R)
        elif ex=="be1": st=np.where(best>=R,np.maximum(st,0),st)
    h=np.isnan(res); res[h]=cl[h]; return res,d
def pf(x): l=-x[x<0].sum(); return x[x>0].sum()/l if l>0 else np.nan
NB=2
def job(a):
    nm,dr,f=a; m=(GL if dr>0 else GS)[nm]; m=m if f=="all" else m&(up if f=="up" else ~up); m=m.values; out=[]
    if m.sum()<100: return out
    for mode,Hz in((("3d",6),("10d",20),("20d",40))):
        p=paths(m,dr,Hz,mode=="day"); i=p[5]
        if len(i)<100: continue
        for k in(1,2.5,4):
            for ex in("time","1.5R","3R"):
                r,d=sim(p,k,ex); x=r-.001; out.append((nm,dr,f,mode,k,ex,len(x),pf(x),pf(r-.0035),pf(r-.008),pf(x[i<cut]),pf(x[i>=cut]),pf(np.sort(x)[:-max(3,len(x)//200)]),(x>0).mean(),100*x.mean(),d.mean(),len(np.unique(day[i]))))
    return out
J=[(nm,dr,f) for nm in GL for dr in(1,-1) for f in("all","up","down")]
with mp.get_context("fork").Pool(2) as po:
    Q=[]
    for o in po.imap_unordered(job,J,chunksize=3): Q+=o
q=pd.DataFrame(Q,columns="rule dr trend mode k ex n pf pf35 pf80 h1 h2 trim win avg bars days".split()); q.to_pickle(f"/dev/shm/b5/in_4h.pkl"); print(len(q),f"{time.time()-T0:.0f}s DONE")
