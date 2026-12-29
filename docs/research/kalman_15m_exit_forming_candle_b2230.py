"""B-2230: 15m Kalman rules, exit judged on closed candles (mode 0) or also inside the forming candle as live (mode 1). Usage: run.py 2026-12 <out dir>."""
import sys,time,json,numpy as np,pandas as pd
from multiprocessing import Pool
sys.path.insert(0,".")
import market_history as mh
K=dict(ve=1e-3,d=1e-4)
def ks(c):
    y=np.log(c);vw=K['d']/(1-K['d']);b,P=y[0],1.0;n=len(y);pre=np.empty(n);sq=np.empty(n)
    for t in range(n):
        R=P+vw;Q=R+K['ve'];pre[t]=b;sq[t]=Q**.5;k=R/Q;b+=k*(y[t]-b);P=R-k*R
    return y-pre,sq,pre
def one(a):
    sym,ts,o,h,l,c,v=a
    b15=(ts//900)*900
    st=np.flatnonzero(np.r_[True,b15[1:]!=b15[:-1]]);en=np.r_[st[1:],len(ts)]
    if len(st)<150:return []
    O=o[st];C=c[en-1];H=np.maximum.reduceat(h,st);L=np.minimum.reduceat(l,st);T=b15[st]
    m=((T+19800)%86400)//60;day=(T+19800)//86400
    err,sq,pre=ks(C)
    pc=np.r_[C[0],C[:-1]];tr=np.maximum(H-L,np.maximum(abs(H-pc),abs(L-pc)))
    atr=pd.Series(tr).rolling(14).mean().to_numpy()
    to=pd.Series(C*np.add.reduceat(v,st)).rolling(100).mean().to_numpy()*25
    n=len(C);out=[]
    for sd,z in((1,1.),(1,2.),(-1,1.)):
      for mode in(0,1):
        i=100
        while i<n-1:
            if not(sd*err[i]< -z*sq[i]) or m[i]>=885 or not atr[i]>0 or day[i+1]!=day[i]: i+=1;continue
            e=O[i+1];stop=e-sd*4*atr[i];r=None;j=i+1
            while r is None:
                for q in range(st[j],en[j]):
                    lo=l[q] if sd>0 else h[q]
                    if sd*(lo-stop)<=0:
                        r=(stop if sd*(o[q]-stop)>0 or q==st[i+1] else o[q],'stop');break
                    last=q==en[j]-1
                    if (last or mode) and sd*(np.log(c[q])-pre[j])>=0: r=(c[q],'state');break
                    if (ts[q]+19800)%86400//60>=905 or q==len(ts)-1 or (ts[q+1]+19800)//86400!=day[j]: r=(c[q],'flat');break
                else: j+=1
            out.append((sym,int(T[i]),sd,z,mode,sd*(r[0]/e-1)*100,r[1],to[i]>=1e8,4*atr[i]/e*100))
            i=j
    return out
if __name__=="__main__":
    t=time.time();mon=sys.argv[1]
    d=mh.load("5m",start=f"{mon}-01",end=f"{mon}-31" if mon.endswith("12") else f"{mon}-30").sort_values(["sym","ts"])
    print("loaded",len(d),round(time.time()-t),flush=True)
    d=d.dropna(subset=["c"]);s=d.ts.dt.tz_convert("UTC").dt.tz_localize(None).astype("datetime64[s]").astype("int64").to_numpy()
    m=(s+19800)%86400//60;k=(m>=555)&(m<930);d=d[k];s=s[k]
    A=[d[x].to_numpy(float) for x in"ohlcv"];y=d.sym.astype(str).to_numpy();cut=np.flatnonzero(np.r_[True,y[1:]!=y[:-1]]);E=np.r_[cut[1:],len(y)]
    jobs=((y[a],s[a:b],*[q[a:b] for q in A]) for a,b in zip(cut,E))
    with Pool(2) as p: R=[r for x in p.imap_unordered(one,jobs,chunksize=20) for r in x]
    R=pd.DataFrame(R,columns="sym ts sd z mode g why liq stop".split());R.to_pickle(f"{sys.argv[2]}/{mon}.pkl");print(len(R),round(time.time()-t))
