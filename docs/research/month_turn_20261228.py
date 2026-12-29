"""B-2240 (B-2022 daily discovery run 6, 28-Dec-2026): ranks across NSE stock futures (lottery stocks, own risk, reversal, overnight against
daytime gains, volume, season) and the turn of the month. Steps, kept as they were run; sp.pkl = the prep step of expiry_drift_20261224.py.
Usage: python3 month_turn_20261228.py <sp.pkl> <cells.csv> <part> <parts>   the 36,300-cell sweep
       python3 month_turn_20261228.py <sp.pkl> days                         every day around the month end, neighbours, both wired cells"""
import sys,pickle,time,warnings,numpy as np,pandas as pd
if sys.argv[2]=="days": sys.argv+=["0","1"]
warnings.filterwarnings("ignore")
T0=time.time(); SP=pickle.load(open(sys.argv[1],"rb")); part,npart=int(sys.argv[3]),int(sys.argv[4])
IX={"NIFTY","BANKNIFTY"}; stk=[s for s in SP if s not in IX]; H=20; TOP=20
cal=pd.DatetimeIndex(sorted(set(SP["RELIANCE"].ts)))
def P(k): return pd.DataFrame({s:SP[s].drop_duplicates("ts").set_index("ts")[k].reindex(cal) for s in stk})
O,Hi,L,C,V,ATR,OI,E1=(P(k) for k in("Ao","Ah","Al","Ac","v","atr","oi","e1"))
nf=SP["NIFTY"].drop_duplicates("ts").set_index("ts").Ac.reindex(cal).ffill(); mk=nf.pct_change()
R=C.pct_change(fill_method=None); R=R.where(R.abs()<.35); N=O/C.shift()-1; D=C/O-1; N=N.where(N.abs()<.35)
def resid(w):
    b=R.rolling(w,min_periods=w*3//4).cov(mk).div(mk.rolling(w).var(),axis=0); return R.sub(b.shift().mul(mk,axis=0))
RS=resid(126)
F={}
F["max5"]=pd.DataFrame(np.sort(np.stack([R.shift(i).values for i in range(21)]),axis=0)[-5:].mean(0),cal,stk)
F["ivol21"]=RS.rolling(21).std(); F["ivol63"]=RS.rolling(63,min_periods=50).std()
F["resrev5"]=RS.rolling(5).sum()/(F["ivol63"]*5**.5); F["resrev21"]=RS.rolling(21).sum()/(F["ivol63"]*21**.5)
F["resmom"]=RS.shift(21).rolling(105,min_periods=80).sum()/(RS.shift(21).rolling(105,min_periods=80).std())
F["night21"]=N.rolling(21).sum(); F["day21"]=D.rolling(21).sum(); F["tug21"]=F["night21"]-F["day21"]; F["tug63"]=N.rolling(63).sum()-D.rolling(63).sum()
F["skew63"]=R.rolling(63).skew(); F["hi52"]=C/Hi.rolling(250,min_periods=200).max()
F["volshk"]=V/V.shift().rolling(50).median(); F["volshk_flat"]=F["volshk"].where((R.abs()<ATR/C*.5))
F["px20"]=C/C.shift(20)-1; F["px5"]=C/C.shift(5)-1   # price-only controls
mm=C.resample("ME").last().pct_change(fill_method=None)
sea=pd.concat([mm.shift(k) for k in(11,23,35,47)]).groupby(level=0).mean() if False else sum(mm.shift(k).fillna(0) for k in(11,23,35,47))/sum(mm.shift(k).notna().astype(int) for k in(11,23,35,47)).replace(0,np.nan)
# at the last close of month m, the average return of calendar month m+1 in earlier years
S0=sea.reindex(cal,method=None); ml=pd.Series(cal,cal).groupby(cal.to_period("M")).last()
S0=pd.DataFrame(np.nan,cal,stk)
for per,d in ml.items():
    k=per.to_timestamp("M").normalize()
    if k in sea.index: S0.loc[d]=sea.loc[k].values
F["season"]=S0
elig=OI.notna()&(ATR>0)
dm=ml.values; full=np.isin(cal,dm); wk=np.zeros(len(cal),bool)
w=pd.Series(cal,cal).groupby(cal.to_period("W")).last(); wk=np.isin(cal,w.values)
Oa,Ha,La,Ca,Aa=(x.values for x in(O,Hi,L,C,ATR)); T=len(cal)
def paths(m,dr):
    i,j=np.nonzero(m); k=(i+H+1<T)&(i>20); i,j=i[k],j[k]
    ix=i[:,None]+1+np.arange(H); jj=j[:,None]
    o,h,l,c=Oa[ix,jj],Ha[ix,jj],La[ix,jj],Ca[ix,jj]; e=o[:,0]; a=Aa[i,j]
    ok=(e>0)&(a>0)&np.isfinite(c).all(1)&np.isfinite(o).all(1)&(np.abs(c/e[:,None]-1)<.6).all(1); q=e[:,None]
    return dr*(o/q-1)[ok],dr*((h if dr>0 else l)/q-1)[ok],dr*((l if dr>0 else h)/q-1)[ok],dr*(c/q-1)[ok],(a/e)[ok],i[ok]
def sim(pt,k,ex,hold):
    O,B,W,C,a,ts=pt;n=len(a);R=k*a;st=-R.copy();res=np.full(n,np.nan);best=np.zeros(n);d=np.full(n,hold); tgt={"1R":1,"1.5R":1.5,"2R":2,"3R":3}.get(ex)
    for j in range(hold):
        op=np.isnan(res); h=op&(W[:,j]<=st); res[h]=np.minimum(st,O[:,j])[h] if j else st[h]; d[h]=j+1
        if tgt: h=np.isnan(res)&(B[:,j]>=tgt*R); res[h]=np.maximum(tgt*R,O[:,j])[h];d[h]=j+1
        best=np.maximum(best,C[:,j])
        if ex=="trA": st=np.maximum(st,best-R)
        elif ex=="tr1R": st=np.where(best>=R,np.maximum(st,best-R),st)
        elif ex=="tr2": st=np.maximum(st,best-.02)
        elif ex=="tr5": st=np.maximum(st,best-.05)
        elif ex=="be.5": st=np.where(best>=.5*R,np.maximum(st,0),st)
        elif ex=="be1": st=np.where(best>=R,np.maximum(st,0),st)
    h=np.isnan(res);res[h]=C[h,hold-1];return res,d
def pf(x):
    l=-x[x<0].sum(); return x[x>0].sum()/l if l>0 else np.nan
def mask(f,side,when):
    x=f.where(elig)[when.astype(bool)] if False else f.where(elig).copy(); x[~when]=np.nan
    ok=x.notna().sum(axis=1)>=60; r=x.rank(axis=1,ascending=(side=="lo"),method="first"); return ((r<=TOP)&ok.values[:,None]).values
J=[(n,s,fr) for n in F for s in("hi","lo") for fr in("m","w") if not(n=="season" and fr=="w") and not(n=="volshk_flat" and s=="lo")]+[("all","-","m"),("all","-","w")]
if sys.argv[2]!="days":
    rows=[]; cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
    for q,(n,s,fr) in enumerate(J):
        if q%npart!=part: continue
        when=full if fr=="m" else wk
        m=(elig.values&when[:,None]) if n=="all" else mask(F[n],s,when)
        for dr in(1,-1):
            pt=paths(m,dr)
            if len(pt[4])<100: continue
            ins=pt[5]<cut
            for k in(.5,1,1.5,2.5,4):
                for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                    for hd in(1,3,5,10,20):
                        r,d=sim(pt,k,ex,hd); x=r-.001
                        rows.append((n,s,fr,"long" if dr>0 else "short",k,ex,hd,len(x),pf(x),pf(r-.0035),pf(x[ins]),pf(x[~ins]),x.mean()*100,x.sum()/d.sum()*100))
    pd.DataFrame(rows,columns="sig side freq dir k exit hold n pf10 pf35 is oos avg rpd".split()).to_csv(sys.argv[2],index=False); print(len(rows),f"{time.time()-T0:.0f}s")
if sys.argv[2]=="days":
    pos=np.flatnonzero(full)[:-1]
    def off(o):
        w=np.zeros(T,bool); w[[p+o for p in pos if 0<=p+o<T]]=1; return w
    def ev(m,dr,k,ex,hd):
        pt=paths(m,dr); r,d=sim(pt,k,ex,hd); return pd.Series(r-.001,index=cal[pt[5]]),d
    def show(nm,x):
        g=x.groupby(level=0).mean(); print(nm,"n",len(x),"PFnet",round(pf(x),3),"at 0.35%",round(pf(x-.0025),3),"months t",round(g.mean()/g.std()*len(g)**.5,1),"by year",x.groupby(x.index.year).apply(pf).round(2).tolist())
    for o in range(-15,4):
        a,_=ev(elig.values&off(o)[:,None],1,4,"time",3); show(f"day {o:+d}: buy every stock, 3 days",a)
        for dr,hd in((1,3),(-1,5)): show("   overnight leaders "+("bought" if dr>0 else "sold short")+f", {hd} days",ev(mask(F["tug63"],"hi",off(o)),dr,4,"time",hd)[0])
    for w0 in(42,63,84,126):
        G=N.rolling(w0).sum()-D.rolling(w0).sum()
        for TOP in(10,20,30): show(f"month end, {w0} days, top {TOP}",ev(mask(G,"hi",full),1,4,"time",3)[0])
