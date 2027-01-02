"""Commodities, second pass: book rules + neighbouring lengths pooled over crude, gold, silver, gas, copper (2008-26, 0.08%), against 120 random rules put through the same choice."""
import sys; S=sys.argv[1]; sys.path.insert(0,S+"/b26"); from sigb import sigs; from lens import lens; import numpy as np,pandas as pd,warnings,time; from multiprocessing import get_context; warnings.filterwarnings("ignore"); T0=time.time()
I=pd.read_csv("/home/user/tv-paper-bot/.market_data_cache/idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I.date,errors="coerce"); pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9); U={"CL=F":"crude","GC=F":"gold","SI=F":"silver","NG=F":"gas","HG=F":"copper"}
D={}
for s in U:
    d=I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); d=d[(d.o>0)&(d.l>0)&(d.h>d.l)&(d.index>="2008-01-01")]; d["h"]=d[["o","h","c"]].max(axis=1); d["l"]=d[["o","l","c"]].min(axis=1); fr=lambda x:x.to_frame("x"); lg=np.log; cal=d.index; V=fr(d.v.replace(0,np.nan) if "v" in d and (d.v>0).mean()>.5 else pd.Series(1.,cal)); pc=d.c.shift(); A=(np.maximum(d.h,pc)-np.minimum(d.l,pc)).rolling(14).mean().values; S2=d.c.rolling(200).mean(); G={}
    for dr,a in((1,[lg(fr(d[k])) for k in"ohlc"]),(-1,[-lg(fr(d[k])) for k in"olhc"])):
        for src,F in(("d",sigs),("n",lens)):
            for r,m in F(*a,V,cal,dr).items(): G[src,r,dr]=m["x"].values.astype(bool)
    D[s]=(d.o.values,d.h.values,d.l.values,d.c.values,A,(d.c>S2).values,(d.c<S2).values,G,cal)
rng=np.random.default_rng(5); base={s:len(D[s][0]) for s in U}
for z in range(60):
    p=10**rng.uniform(-2.3,-1)
    for dr in(1,-1):
        for s in U: D[s][7]["RND",str(z),dr]=rng.random(base[s])<p
def sim1(P,q,dr,hd,k,tg):
    o,h,l,c,A=P[:5]; x=[];y=[];free=0
    for i in q:
        if i<free or not A[i]>0: continue
        e=o[i+1]; R=k*A[i]; st=e-dr*R; tp=e+dr*tg*R if tg else None; g=None
        for z in range(i+1,i+1+hd):
            if (l[z]<=st if dr>0 else h[z]>=st): g=dr*((st if z==i+1 else (min(st,o[z]) if dr>0 else max(st,o[z])))/e-1);break
            if tp and (h[z]>=tp if dr>0 else l[z]<=tp): g=dr*(tp/e-1);break
        if g is None: g=dr*(c[i+hd]/e-1);z=i+hd
        free=z; x.append(g-.0008); y.append(i)
    return x,y
def one(key):
    dr=key[2]; out=[]
    for f in("all","up","down"):
        Q={}
        for s in U:
            P=D[s]; m=P[7][key]; m=m if f=="all" else m&(P[5] if f=="up" else P[6]); q=np.flatnonzero(m); Q[s]=q[(q>210)&(q<len(P[0])-22)]
        if sum(map(len,Q.values()))<100: continue
        for hd in(1,5,10,20):
            for k in(1,2.5,4):
                for tg in(None,1.5):
                    X=[];Y=[];by=[]
                    for s in U:
                        x,y=sim1(D[s],Q[s],dr,hd,k,tg); X+=x; Y+=[i/base[s] for i in y]; by.append(pf(np.array(x)) if len(x)>=10 else np.nan)
                    x=np.array(X);y=np.array(Y)
                    if len(x)<80: continue
                    out.append((*key,f,hd,k,tg or 0,len(x),pf(x),pf(x[y<.5]),pf(x[y>=.5]),pf(np.sort(x)[:-5]),np.nansum(np.array(by)>1),100*x.mean(),x.mean()/x.std()*len(x)**.5,(x>0).mean(),*by))
    return out
if __name__=="__main__":
    K=list(D["CL=F"][7]); print(len(K),f"{time.time()-T0:.0f}s",flush=True)
    with get_context("fork").Pool(4) as p: Z=[x for o in p.imap_unordered(one,K,chunksize=4) for x in o]
    q=pd.DataFrame(Z,columns="src rule dr trend hold k tg n pf a b m5 up avg t win".split()+list(U.values())); q.to_pickle("mcx2.pkl"); print("cells",len(q),f"{time.time()-T0:.0f}s")
    g=q[(q.pf>1)&(q[["a","b","m5"]].min(axis=1)>1)]; b=g.sort_values("t",ascending=False).groupby(["src","rule","dr"]).head(1); R=b[b.src=="RND"]; print("random with a passing cell",len(R),"of 120; best t 50/80/95%",R.t.quantile([.5,.8,.95]).round(2).tolist(),"PF95",R.pf.quantile(.95).round(2)); h=b[(b.src!="RND")&(b.t>R.t.quantile(.95))&(b.up>=4)]; print("books passing",(b.src!="RND").sum(),"above random 95%",len(h)); print(h.drop(columns="src").round(2).head(30).to_string(index=False))
