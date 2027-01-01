"""Books' rules on commodities (world futures, daily, 2000-26) and USDINR; 0.08% cost; in at the next open; stop k ATR; holds 1 to 20 sessions."""
import sys; sys.path.insert(0,sys.argv[1]); from sigb import sigs; import numpy as np,pandas as pd,warnings; from multiprocessing import get_context; warnings.filterwarnings("ignore")
I=pd.read_csv("/home/user/tv-paper-bot/.market_data_cache/idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I.date,errors="coerce"); pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9); S_={"CL=F":"crude","GC=F":"gold","SI=F":"silver","NG=F":"gas","HG=F":"copper","INR=X":"usdinr"}
def one(s):
    d=I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); d=d[(d.o>0)&(d.l>0)&(d.h>d.l)]; d=d[d.index>="2008-01-01"]; d["h"]=d[["o","h","c"]].max(axis=1); d["l"]=d[["o","l","c"]].min(axis=1); lg=np.log; fr=lambda x:x.to_frame("x"); cal=d.index; V=fr(d.v.replace(0,np.nan) if "v" in d and (d.v>0).mean()>.5 else pd.Series(1.,cal)); P=[d[k].values for k in"ohlc"]; o,h,l,c=P; pc=d.c.shift(); A=(np.maximum(d.h,pc)-np.minimum(d.l,pc)).rolling(14).mean().values; S2=d.c.rolling(200).mean(); n=len(d); R=[]
    for dr,G in((1,sigs(*(lg(fr(d[k])) for k in"ohlc"),V,cal)),(-1,sigs(-lg(fr(d.o)),-lg(fr(d.l)),-lg(fr(d.h)),-lg(fr(d.c)),V,cal,-1))):
        G["ANY"]=fr(pd.Series(np.arange(n)%5==0,cal))
        for r,m in G.items():
            for tr in("all","up","down"):
                q=np.flatnonzero((m["x"] if tr=="all" else m["x"]&((d.c>S2) if tr=="up" else (d.c<S2))).values); q=q[(q>210)&(q<n-22)]
                if len(q)<25: continue
                for hd in(1,5,10,20):
                    for k in(1,2.5,4):
                        x=[];y=[];free=0
                        for i in q:
                            if i<free or not A[i]>0: continue
                            e=o[i+1]; st=e-dr*k*A[i]; g=None
                            for z in range(i+1,i+1+hd):
                                if (l[z]<=st if dr>0 else h[z]>=st): g=dr*((st if z==i+1 else (min(st,o[z]) if dr>0 else max(st,o[z])))/e-1);break
                            if g is None: g=dr*(c[i+hd]/e-1);z=i+hd
                            free=z;x.append(g-.0008);y.append(i)
                        x=np.array(x);y=np.array(y)
                        if len(x)>=25: mid=n//2+100; R.append((S_[s],r,dr,tr,hd,k,len(x),pf(x),pf(x[y<mid]),pf(x[y>=mid]),pf(np.sort(x)[:-3]),100*x.mean()))
    return R
if __name__=="__main__":
    with get_context("fork").Pool(3) as p: Q=sum(p.map(one,S_),[])
    q=pd.DataFrame(Q,columns="u rule dr trend hold k n pf a b m3 avg".split()); q.to_pickle("mcx.pkl"); print("cells",len(q),"PF>1",(q.pf>1).mean().round(2))
