"""B-2368: the six book candle rules on the 250 real-money shares with the live list functions of oi_washout.py, stored adjusted daily candles,
entry at the next open and at 10:15 the next day (1h candles, 2024-26). Out at the stop, the target, or the open after the last session."""
import sys,glob,json,numpy as np,pandas as pd,warnings,time; warnings.filterwarnings("ignore"); T0=time.time()
sys.path.insert(0,sys.argv[1]); import oi_washout as W
from sig24 import setups
C="/home/user/tv-paper-bot/.market_data_cache/"; U=json.load(open(sys.argv[2]))
d=pd.concat([x[x.sym.isin(U)] for x in (pd.read_csv(f) for f in sorted(glob.glob(C+"1d__*.csv.gz")))]); tc="ts" if "ts" in d else "date"; d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize()
d=d.drop_duplicates(["sym","ts"],keep="last"); d=d[d.ts>="2020-06-01"]; r=d.adj/d.c; 
P=lambda k:(d[k]*r).groupby([d.ts,d.sym]).last().unstack()
O,H,L,Cl=(P(k) for k in "ohlc"); ok=Cl.notna().sum(axis=1)>100; O,H,L,Cl=(x[ok] for x in(O,H,L,Cl)); pc=Cl.shift(); tr=np.fmax(H-L,np.fmax((H-pc).abs(),(L-pc).abs())); A=tr.rolling(14).mean(); R0=d.assign(r=r).groupby(["ts","sym"]).r.last().unstack().reindex(Cl.index)
print(Cl.shape,Cl.index[0].date(),Cl.index[-1].date(),f"{time.time()-T0:.0f}s")
GL=setups(O,H,L,Cl);GS=setups(-O,-L,-H,-Cl); S50=Cl.rolling(50).mean(); td=(Cl<S50)&(S50<S50.shift(10)); s=lambda x,n=1:x.shift(n); rg=H-L; br=rg.rolling(20).mean(); bo=Cl-O
tw=(-s(bo)>.55*s(rg))&(bo>.55*rg)&(s(rg)>1.1*br)&(Cl>s(O)-.25*s(rg))&(L.rolling(3).min()<=1.003*s(L.rolling(5).min(),3))&(Cl>s(L.rolling(5).min(),3))
sp=((H-np.maximum(O,Cl))>.6*rg)&(rg>1.1*br)&(H.rolling(3).max()>=.997*s(H.rolling(5).max(),3))&(Cl<s(H.rolling(5).max(),3))
M={"rejection_long":(GL["doji80"][0],1,4,20,None),"newlow_long":(GL["failednewlow"][0]&td,1,4,20,None),"newlow_long_1.5R":(GL["failednewlow"][0]&td,1,4,20,1.5),"twobar_long":(tw,1,4,20,None),"spike_short":(sp,-1,.5,10,3),"rejection_short":(GS["doji80"][0]&td,-1,.5,5,3),"popgun_short":(GS["popgun"][0]&td,-1,.5,20,3)}
h1=[]
for f in sorted(glob.glob(C+"1h__*.csv.gz")):
    x=pd.read_csv(f,usecols=["sym","ts","o"]); x=x[x.sym.isin(U)]; t=x.ts+19800; x=x[(t%86400)//60==615]; h1.append(x.assign(day=pd.to_datetime((x.ts+19800)//86400,unit="D")))
h1=pd.concat(h1).drop_duplicates(["sym","day"]); E=h1.set_index(["day","sym"]).o.unstack().reindex(index=Cl.index,columns=Cl.columns)*R0.reindex(columns=Cl.columns)
o,h,l,c,a,e10=(x.reindex(columns=Cl.columns).values for x in(O,H,L,Cl,A,E)); T=len(Cl); yr=Cl.index.year
pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9); out={}
def run(m,sd,k,hold,tg,late):
    R=[];Y=[];D=[]
    for i,j in zip(*np.nonzero(m.reindex(columns=Cl.columns).fillna(False).values.astype(bool)&(a>0))):
        if i+hold+1>=T or i<70: continue
        e=e10[i+1,j] if late else o[i+1,j]
        if not e>0 or abs(e/o[i+1,j]-1)>.2: continue
        rk=k*a[i,j]; st=e-sd*rk; g=None
        W_=slice(i+1,i+1+hold); 
        if not np.isfinite(c[W_,j]).all() or (np.abs(c[W_,j]/e-1)>.6).any(): continue
        for q in range(i+1,i+1+hold):
            first=q==i+1
            lo=l[q,j] if sd>0 else h[q,j]; hi=h[q,j] if sd>0 else l[q,j]
            if first and late: lo=hi=c[q,j]      # the day's range before 10:15 is not ours: only the close is judged
            if (lo-st)*sd<=0: g=(st if first else (min(st,o[q,j]) if sd>0 else max(st,o[q,j])));break
            if tg and (hi-(e+sd*tg*rk))*sd>=0: g=e+sd*tg*rk if first else (max(e+tg*rk,o[q,j]) if sd>0 else min(e-tg*rk,o[q,j]));break
        if g is None: g=o[i+1+hold,j]; q=i+1+hold
        R.append(sd*(g/e-1));Y.append(yr[i]);D.append(q-i)
    return np.array(R),np.array(Y),np.array(D)
for nm,(m,sd,k,hold,tg) in M.items():
    for late in(0,1):
        x,y,dd=run(m,sd,k,hold,tg,late); print(f"{nm:17s} {'10:15 (2024-26)' if late else 'open (2021-26)':16s} n {len(x)} PF 0.10% {pf(x-.001):.2f} 0.35% {pf(x-.0035):.2f} 0.80% {pf(x-.008):.2f} win {(x>.008).mean():.2f} hold {dd.mean():.1f}", {int(z):round(float(pf(x[y==z]-.008)),2) for z in sorted(set(y))})
        out[f"{nm}|{late}"]=dict(n=len(x),pf10=pf(x-.001),pf35=pf(x-.0035),pf80=pf(x-.008),win80=float((x>.008).mean()),win35=float((x>.0035).mean()),win10=float((x>.001).mean()),hold=float(dd.mean()),avg80=100*float((x-.008).mean()),avg10=100*float((x-.001).mean()),by_year={int(z):round(float(pf(x[y==z]-.008)),2) for z in sorted(set(y))})
json.dump(out,open("/dev/shm/b2/sharerep.json","w"))
