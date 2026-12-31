"""B-2265 (B-2022 daily discovery run 7, 30-Dec-2026): what NSE stock futures do after a broad fall or a broad rise (share of stocks down or up
on the day, share at a 20-day low or high, NIFTY move). sp.pkl = the prep step of expiry_drift_20261224.py; harness of month_turn_20261228.py.
Usage: python3 breadth_washout_20261230.py <sp.pkl> <cells.csv> <part> <parts>   the 189,750-cell sweep
       python3 breadth_washout_20261230.py <sp.pkl> days                         neighbours, stops, the wired (fresh) rule"""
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
EV={}
for t in(.75,.8,.85,.9): EV[f"down{int(t*100)}"]=dn>=t; EV[f"up{int(t*100)}"]=up>=t
for t in(.2,.3,.4): EV[f"lows{int(t*100)}"]=lo20>=t; EV[f"highs{int(t*100)}"]=hi20>=t
for t in(1,1.5,2): EV[f"nf-{t}"]=mk<=-t/100; EV[f"nf+{t}"]=mk>=t/100
for t in(.75,.85): EV[f"down{int(t*100)}_up200"]=(dn>=t)&sma; EV[f"down{int(t*100)}_dn200"]=(dn>=t)&~sma
EV["down2x70"]=(dn>=.7)&(dn.shift()>=.7); EV["every10th"]=pd.Series(np.arange(T)%10==0,cal)
COOL=10
def first(w):
    o=np.zeros(T,bool); last=-99
    for i in np.flatnonzero(np.asarray(w)&(ne.values>=60)):
        if i-last>=COOL: o[i]=1; last=i
    return o
SEL=[("all","-")]+[(n,s) for n in("px5","px20","resrev5","tug63","ivol63","hi52","day1") for s in("lo","hi")]
F["day1"]=R
if __name__=="__main__" and sys.argv[2]!="days":
    rows=[]; cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
    for q,(e,w) in enumerate(EV.items()):
        if q%npart!=part: continue
        w=first(w)
        for n,s in SEL:
            m=(elig.values&w[:,None]) if n=="all" else mask(F[n],s,w)
            for dr in(1,-1):
                pt=paths(m,dr)
                if len(pt[4])<100: continue
                ins=pt[5]<cut; ds=pd.Series(pt[5])
                for k in(.5,1,1.5,2.5,4):
                    for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                        for hd in(1,3,5,10,20):
                            r,d=sim(pt,k,ex,hd); x=r-.001; g=np.bincount(pt[5],x)[np.unique(pt[5])]/np.bincount(pt[5])[np.unique(pt[5])]
                            rows.append((e,n,s,"long" if dr>0 else "short",k,ex,hd,len(x),len(g),pf(x),pf(r-.0035),pf(x[ins]),pf(x[~ins]),g.mean()/g.std()*len(g)**.5,x.mean()*100,x.sum()/d.sum()*100))
    pd.DataFrame(rows,columns="event sel side dir k exit hold n days pf10 pf35 is oos t avg rpd".split()).to_csv(sys.argv[2],index=False); print(len(rows),f"{time.time()-T0:.0f}s")
if __name__=="__main__" and sys.argv[2]=="days":   # neighbours of the two wired cells, without the picking, by year, away from month end
    def cell(w,n,s,hd,k=4,ex="time",top=20,cool=10,dr=1):
        global TOP,COOL
        TOP,COOL=top,cool; w=first(w); m=(elig.values&w[:,None]) if n=="all" else mask(F[n],s,w)
        pt=paths(m,dr); r,d=sim(pt,k,ex,hd); return pd.Series(r-.001,index=cal[pt[5]]),d
    def show(nm,xd):
        x,d=xd; g=x.groupby(level=0).mean(); b=g.sort_values().index[:-5]; b5=x[x.index.isin(b)]
        print(f"{nm:44s} days {len(g):3d} n {len(x):5d} PF {pf(x):.2f} at.35 {pf(x-.0025):.2f} -5best {pf(b5):.2f} t {g.mean()/g.std()*len(g)**.5:.1f} win {100*(g>0).mean():.0f}% worst {100*g.min():.1f} rpd {100*x.sum()/d.sum():.2f} yr",x.groupby(x.index.year).apply(pf).round(2).tolist())
    two=lambda t:(dn>=t)&(dn.shift()>=t)
    for t in(.6,.65,.7,.75,.8):
        show(f"two days >= {t} down, lowest tug63, 3d",cell(two(t),"tug63","lo",3)); show("   all",cell(two(t),"all","-",3)); show("   highest tug63",cell(two(t),"tug63","hi",3))
    for tp in(10,30): show(f"two days .70, top {tp}",cell(two(.7),"tug63","lo",3,top=tp))
    for c in(3,5,20): show(f"two days .70, cool {c}",cell(two(.7),"tug63","lo",3,cool=c))
    for h in(2,4,5,7): show(f"two days .70, {h}d",cell(two(.7),"tug63","lo",h))
    for t in(.75,.8,.85,.875,.9,.925):
        show(f"up >= {t}, nearest 52w high, 10d",cell(up>=t,"hi52","hi",10)); show("   all",cell(up>=t,"all","-",10))
    for tp in(10,30): show(f"up .90 top {tp}",cell(up>=.9,"hi52","hi",10,top=tp))
    for h in(3,5,7,15): show(f"up .90 {h}d",cell(up>=.9,"hi52","hi",h))
    for c in(3,5,20): show(f"up .90 cool {c}",cell(up>=.9,"hi52","hi",10,cool=c))
    full=np.isin(cal,pd.Series(cal,cal).groupby(cal.to_period("M")).last().values); ps=np.flatnonzero(full); dist=np.array([np.abs(ps-i).min() for i in range(T)]); far=pd.Series(dist>4,cal)
    show("two days .70, >4 days from month end",cell(two(.7)&far,"tug63","lo",3)); show("up .90, >4 days from month end",cell((up>=.9)&far,"hi52","hi",10))
    print("last 6 trading days down share",dn.tail(6).round(2).to_dict())
    print("two-day dates 2026",[str(x.date()) for x in cal[first(two(.7))] if x.year==2026],"up90",[str(x.date()) for x in cal[first(up>=.9)] if x.year>=2025])
    for nm,w,n,s,hd in(("A",two(.7),"tug63","lo",3),("B",up>=.9,"hi52","hi",10)):
        x,_=cell(w,n,s,hd); print(nm,"at 0.8% (shares)",round(pf(x-.007),2))
        for k in(.5,1,1.5,2.5,4): print(nm,"stop",k,{ex:round(pf(cell(w,n,s,hd,k,ex)[0]),2) for ex in("time","1R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5")})
    def fresh(w,nn):   # the wired rule: true on the day and on none of the nn sessions before; needs no memory
        w=w.fillna(False).astype(bool); return w&~(w.astype(int).shift().rolling(nn,min_periods=1).max().fillna(0).astype(bool))
    for nn in(3,5,10):
        show(f"A fresh {nn}",cell(fresh(two(.7),nn),"tug63","lo",3,cool=1)); show("   all",cell(fresh(two(.7),nn),"all","-",3,cool=1))
        show(f"B fresh {nn}",cell(fresh(up>=.9,nn),"hi52","hi",10,cool=1)); show("   all",cell(fresh(up>=.9,nn),"all","-",10,cool=1))
