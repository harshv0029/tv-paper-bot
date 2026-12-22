# B-2165 share version, step 3: only trades the account can size (1% of half of free cash, Rs4,720 minimum). usage: <same dir>, with this folder on PYTHONPATH
import sys; S=sys.argv[1]; sys.path.insert(0,S); import b2165_share_sweep_20261222 as w,numpy as np,pandas as pd,itertools
CAP=43611
def f(a):
  nm,hd,s,t,g=a; pt=w.D[nm,hd]; r,d,R=w.sim(pt,s,t,g,hd); x=r-.008; ii=np.flatnonzero(.01*CAP/2/R>=4720)
  if len(ii)<50: return None
  ts=pd.to_datetime(pt[5]); bi=np.busday_count(ts.min().date(),ts.values.astype("M8[D]")); ins=np.asarray(ts<"2024-01-01"); rng=np.random.default_rng(1); q={}
  for N,M in((2,2),(3,3)):
    v=[]
    for _ in range(12):
      o=rng.permutation(ii); o=o[np.argsort(bi[o],kind="stable")]; op=[];c={};tk=[]
      for i in o:
        op=[e for e in op if e>=bi[i]+1]
        if c.get(bi[i],0)<N and len(op)<M: c[bi[i]]=c.get(bi[i],0)+1; op.append(bi[i]+d[i]); tk.append(i)
      v.append(w.pf(x[tk]))
    q[f"acct{M}"]=np.median(v)
  m=np.zeros(len(x),bool); m[ii]=1
  return dict(sig=nm,hold=hd,stop=s[0]+str(s[1]),trail=f"{t[0]}{t[1]}@{t[2]}R",tgt=g or 0,n=len(ii),pf=w.pf(x[ii]),h1=w.pf(x[m&ins]),h2=w.pf(x[m&~ins]),**q)
if __name__=="__main__":
  L=[(nm,hd,s,t,g) for nm in("brk55","brk20","wash") for hd in(3,5,10,20) for s in[("atr",k) for k in(.5,.75,1,1.25,1.5,2)]+[("pct",p) for p in(2,3,4,4.5)] for t in w.TR for g in(None,1,2,3)]
  with w.Pool(3) as p: Q=pd.DataFrame([z for z in p.map(f,L,chunksize=20) if z])
  Q.to_pickle(S+"/acctall.pkl"); pd.set_option("display.width",200)
  for nm,g in Q.groupby("sig",sort=False):
    print("##",nm,len(g),"PF>1",(g.pf>1).sum(),"both halves",((g.h1>1)&(g.h2>1)).sum(),"acct2>1",(g.acct2>1).sum(),"acct3>1",(g.acct3>1).sum(),"all",((g.h1>1)&(g.h2>1)&(g.acct2>1)&(g.acct3>1)).sum())
    print(g.sort_values("acct3",ascending=False).head(4).round(2).to_string(index=False)); print(g.sort_values("pf",ascending=False).head(3).round(2).to_string(index=False))
