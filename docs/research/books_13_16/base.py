import sys,pickle,time,warnings,numpy as np,pandas as pd
warnings.filterwarnings("ignore")
T0=time.time(); SP=pickle.load(open("sp.pkl","rb")); pass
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
elig=OI.notna()&(ATR>0)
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
ne=elig.astype(bool).sum(axis=1).astype(float).replace(0,np.nan); dn=((R<0)&elig).sum(axis=1)/ne; up=((R>0)&elig).sum(axis=1)/ne
lo20=((C<=L.rolling(20).min()*1.005)&elig).sum(axis=1)/ne; hi20=((C>=Hi.rolling(20).max()*.995)&elig).sum(axis=1)/ne
sma=nf>nf.rolling(200).mean()

COOL=5
def first(w):
    o=np.zeros(T,bool); last=-99
    for i in np.flatnonzero(np.asarray(w)&(ne.values>=60)):
        if i-last>=COOL: o[i]=1; last=i
    return o
