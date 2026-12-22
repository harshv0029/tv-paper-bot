# B-2165 share version, step 2: 7,820 stop / trail / target / hold cells per signal at 0.8% cost. usage: <dir with paths2165.pkl>

import sys,pickle,numpy as np,pandas as pd,itertools
from multiprocessing import Pool
S=sys.argv[1]; D=pickle.load(open(S+"/paths2165.pkl","rb")); COST=.008
STOPS=[("atr",k) for k in(.5,.75,1,1.25,1.5,2,2.5,3,4,5)]+[("pct",p) for p in(2,3,4,5,6,8,10)]
TR=[("none",0,0),("be",0,.5),("be",0,1)]+[("atr",m,a) for m in(1,1.5,2,3) for a in(0,.5,1)]+[("pct",p,a) for p in(2,3,5,8) for a in(0,1)]
TG=[None,1,1.5,2,3]
def pf(x):
  l=-x[x<0].sum(); return x[x>0].sum()/l if l>0 else np.nan
def sim(pt,stp,tr,tg,hold):
  O,B,W,C,a,ts=pt;n=len(a);R=stp[1]*a if stp[0]=="atr" else np.full(n,stp[1]/100.)
  st=-R.copy();res=np.full(n,np.nan);best=np.zeros(n);d=np.full(n,hold)
  dist=tr[1]*a if tr[0]=="atr" else tr[1]/100.
  for j in range(hold):
    h=np.isnan(res)&(W[:,j]<=st); res[h]=(np.minimum(st,O[:,j]) if j else st)[h]; d[h]=j+1
    if tg:
      h=np.isnan(res)&(B[:,j]>=tg*R); res[h]=np.maximum(tg*R,O[:,j])[h] if j else (tg*R)[h]; d[h]=j+1
    best=np.maximum(best,C[:,j]); arm=best>=tr[2]*R
    if tr[0]=="be": st=np.where(arm,np.maximum(st,0),st)
    elif tr[0]!="none": st=np.where(arm,np.maximum(st,(1+best)*(1-dist)-1 if tr[0]=="pct" else best-dist),st)
  h=np.isnan(res);res[h]=C[h,hold-1];return res,d,R
def job(key):
  nm,hd=key;pt=D[key];ins=pt[5]<np.datetime64("2024-01-01");yr=pd.to_datetime(pt[5]).year;dd=pd.Series(pt[5]);out=[]
  for s,t,g in itertools.product(STOPS,TR,TG):
    r,d,R=sim(pt,s,t,g,hd);x=r-COST
    day=pd.Series(x).groupby(dd.values).mean().values
    out.append(dict(sig=nm,stop=s[0]+str(s[1]),trail=f"{t[0]}{t[1]}@{t[2]}R",tgt=g or 0,hold=hd,n=len(x),pf=pf(x),h1=pf(x[ins]),h2=pf(x[~ins]),day=pf(day),rpd=x.sum()/d.sum()*100,rpd1=x[ins].sum()/d[ins].sum()*100,avg=x.mean()*100,win=(x>0).mean()*100,rR=(x/R).mean(),risk=np.median(R)*100,bad=sum(pf(x[yr==y])<1 for y in set(yr))))
  return out
if __name__=="__main__":
  with Pool(3) as p: R=pd.DataFrame(sum(p.map(job,list(D),chunksize=1),[]))
  R.to_pickle(S+"/sweep2165.pkl")
  pd.set_option("display.width",220,"display.max_columns",30)
  for nm,g in R.groupby("sig",sort=False):
    print("##",nm,"cells",len(g),"pf>1",(g.pf>1).sum(),"both halves",((g.h1>1)&(g.h2>1)).sum(),"+day-weighted",((g.h1>1)&(g.h2>1)&(g.day>1)).sum())
    ok=g[(g.h1>1)&(g.h2>1)&(g.day>1)]
    print(ok.sort_values("rpd",ascending=False).head(10).round(3).drop(columns="sig").to_string(index=False))
    b=g.sort_values("rpd1",ascending=False).head(20); print("picked on 21-23 only (top20): median pf in 24-26",round(b.h2.median(),2))
    for c in("stop","trail","tgt","hold"): print(c,g.groupby(c,sort=False).pf.median().round(2).to_dict())
