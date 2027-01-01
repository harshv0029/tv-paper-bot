"""B-2314 (B-2022 daily discovery of 31-Dec-2026, also for 18, 23 and 29-Dec): what NSE stock futures do after world and market events (S&P 500, US VIX, crude,
copper, gold, gas, rupee, US yields, India VIX, new lows / highs, NIFTY streaks, holidays, weekdays), per sector and rank. sp.pkl = prep step of
expiry_drift_20261224.py. Usage: event_days_20261231.py <sp.pkl> <cells.csv> <part> <parts> = the 23,232-cell sweep; ... <sp.pkl> wired 0 1 = the chosen rules."""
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

ix=pd.read_csv("/home/user/tv-paper-bot/.market_data_cache/idx1d__all.csv.gz",usecols=["sym","date","o","h","l","c"]); ix["date"]=pd.to_datetime(ix.date)
def G(sym,col="c"):   # the last value known by the close of NSE day d (a US session of the same date ends before the next NSE open)
    x=ix[ix.sym==sym].drop_duplicates("date").set_index("date")[col]; return x.reindex(x.index.union(cal)).ffill().reindex(cal)
def ch(sym,n):        # own sessions, not NSE sessions
    x=ix[ix.sym==sym].drop_duplicates("date").set_index("date").c; r=x.pct_change(n); return r.reindex(r.index.union(cal)).ffill(limit=2).reindex(cal)
EV={}
u,uv=ch("^GSPC",1),G("^VIX")
for t in(1,1.5,2): EV[f"us-{t}"]=u<=-t/100; EV[f"us+{t}"]=u>=t/100
for t in(20,25,30): EV[f"usvix{t}"]=uv>=t
EV["usvix+15"]=ch("^VIX",1)>=.15; EV["usvix-10"]=ch("^VIX",1)<=-.10
for nm,sy,a,b in(("crude","CL=F",(4,7),(8,12)),("copper","HG=F",(2,3),(4,6)),("gold","GC=F",(1.5,2.5),(3,5)),("inr","INR=X",(.5,.8),(1,1.5)),("tnx","^TNX",(3,5),(6,10)),("gas","NG=F",(6,10),(12,20))):
    for n,ts in((1,a),(5,b)):
        x=ch(sy,n)
        for t in ts: EV[f"{nm}{n}-{t}"]=x<=-t/100; EV[f"{nm}{n}+{t}"]=x>=t/100
iv=G("^INDIAVIX"); ivr=iv.pct_change()
EV["ivx-8"]=ivr<=-.08; EV["ivx+8"]=ivr>=.08; EV["ivx+15"]=ivr>=.15
lo250=((L<=L.rolling(250,min_periods=200).min()*1.0001)&elig).sum(axis=1)/ne; hi250=((Hi>=Hi.rolling(250,min_periods=200).max()*.9999)&elig).sum(axis=1)/ne
for t in(.05,.1,.15): EV[f"newlow{int(t*100)}"]=lo250>=t; EV[f"newhigh{int(t*100)}"]=hi250>=t
EV["newlow5_nfup"]=(lo250>=.05)&(mk>0); EV["newhigh5_nfdn"]=(hi250>=.05)&(mk<0); EV["nfup_brdn"]=(mk>.003)&(dn>.55); EV["nfdn_brup"]=(mk<-.003)&(up>.55)
for n in(3,4,5): EV[f"nfdown{n}"]=(mk<0).rolling(n).sum()==n; EV[f"nfup{n}"]=(mk>0).rolling(n).sum()==n
rg=(nf.rolling(10).max()/nf.rolling(10).min()-1); q=rg.rolling(120).rank(pct=True); EV["nfsqueeze"]=q<=.05
gap=pd.Series([(cal[i+1]-cal[i]).days if i+1<T else 1 for i in range(T)],cal); wd=pd.Series(cal.dayofweek,cal)
hol_next=((wd<=3)&(gap>1))|((wd==4)&(gap>3)); EV["prehol_eve"]=hol_next.shift(-1,fill_value=False)   # signal two closes before: hold over the last day before a holiday
EV["prehol"]=hol_next; EV["posthol"]=hol_next.shift(1,fill_value=False)
for k,nm in enumerate(("mon","tue","wed","thu","fri")): EV["wd_"+nm]=wd==k
EV={k:pd.Series(np.asarray(v,dtype=bool) if not isinstance(v,pd.Series) else v.fillna(False).astype(bool).values,cal) for k,v in EV.items()}
SEC=dict(it="TCS INFY HCLTECH WIPRO TECHM LTIM LTTS PERSISTENT COFORGE MPHASIS OFSS KPITTECH TATAELXSI",metal="TATASTEEL JSWSTEEL HINDALCO VEDL SAIL NMDC JINDALSTEL NATIONALUM HINDZINC HINDCOPPER APLAPOLLO",
 omc="BPCL HINDPETRO IOC ASIANPAINT BERGEPAINT PIDILITIND INDIGO MRF APOLLOTYRE BALKRISIND",oilprod="ONGC OIL GAIL PETRONET COALINDIA RELIANCE",bank="HDFCBANK ICICIBANK SBIN AXISBANK KOTAKBANK INDUSINDBK BANKBARODA PNB CANBK FEDERALBNK IDFCFIRSTB AUBANK BANDHANBNK UNIONBANK INDIANB",
 pharma="SUNPHARMA DRREDDY CIPLA LUPIN AUROPHARMA DIVISLAB BIOCON TORNTPHARM ALKEM GLENMARK ZYDUSLIFE LAURUSLABS MANKIND",auto="MARUTI M&M TATAMOTORS BAJAJ-AUTO HEROMOTOCO EICHERMOT TVSMOTOR ASHOKLEY BHARATFORG MOTHERSON BOSCHLTD",
 gold="TITAN MUTHOOTFIN MANAPPURAM KALYANKJIL",realty="DLF GODREJPROP OBEROIRLTY PRESTIGE LODHA PHOENIXLTD",fmcg="HINDUNILVR ITC NESTLEIND BRITANNIA DABUR MARICO COLPAL TATACONSUM GODREJCP")
SECM={k:np.array([s in v.split() or s+".NS" in v.split() or s.replace(".NS","") in v.split() for s in stk]) for k,v in SEC.items()}
COOL=5
def first(w):
    o=np.zeros(T,bool); last=-99
    for i in np.flatnonzero(np.asarray(w)&(ne.values>=60)):
        if i-last>=COOL: o[i]=1; last=i
    return o

nr=nf.values
def hedge(pt,dr,hd):  # NIFTY over the same days, close of the signal day's next open approximated by the signal close
    i=pt[5]; return dr*(nr[np.minimum(i+hd,T-1)]/nr[i]-1)

NSEL=[("all","-")]+[(n,s) for n in("px5","tug63","hi52","ivol63","resmom") for s in("lo","hi")]+[("sec",k) for k in SECM]
F["resmom"]=F["resmom"]
if sys.argv[2]!="wired":
    rows=[]; cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
    for q,(e,w) in enumerate(EV.items()):
        if q%npart!=part: continue
        w=first(w) if not e.startswith("wd_") else (w.values&(ne.values>=60))
        for n,s in NSEL:
            m=(elig.values&w[:,None]) if n=="all" else (elig.values&w[:,None]&SECM[s][None,:]) if n=="sec" else mask(F[n],s,w)
            for dr in(1,-1):
                pt=paths(m,dr)
                if len(pt[4])<100: continue
                ud,inv=np.unique(pt[5],return_inverse=True); nd=np.bincount(inv); ins=pt[5]<cut
                if len(ud)<20: continue
                for k in(1.5,4):
                    for hd in(1,3,5,10):
                        r,d=sim(pt,k,"time",hd); x=r-.001; g=np.bincount(inv,x)/nd; hx=x-hedge(pt,dr,hd)-.0005
                        rows.append((e,n,s,"long" if dr>0 else "short",k,hd,len(x),len(ud),pf(x),pf(r-.0035),pf(hx),pf(x[ins]),pf(x[~ins]),g.mean()/g.std()*len(g)**.5,(g>0).mean(),x.mean()*100,x.sum()/d.sum()*100))
    pd.DataFrame(rows,columns="event sel side dir k hold n days pf10 pf35 pfhedge is oos t dwin avg rpd".split()).to_csv(sys.argv[2],index=False); print(len(EV),len(rows),f"{time.time()-T0:.0f}s")
if sys.argv[2]=="wired":
    nO=SP["NIFTY"].drop_duplicates("ts").set_index("ts").Ao.reindex(cal).values; cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
    def fresh(w,nn=5):
        w=pd.Series(np.asarray(w.fillna(False) if hasattr(w,"fillna") else w).astype(bool),cal); return (w&~(w.astype(int).shift().rolling(nn,min_periods=1).max().fillna(0).astype(bool))).values&(ne.values>=60)
    def M(w,n,s): return (elig.values&w[:,None]) if n=="all" else (elig.values&w[:,None]&SECM[s][None,:]) if n=="sec" else mask(F[n],s,w)
    W_={"us15_auto":(u<=-.015,"sec","auto",1,10),"us15_bank":(u<=-.015,"sec","bank",1,10),"copper4_metal":(ch("HG=F",5)<=-.04,"sec","metal",-1,1),"crude4_oil":(ch("CL=F",1)<=-.04,"sec","oilprod",-1,1),"crude4_oil3d":(ch("CL=F",1)<=-.04,"sec","oilprod",-1,3),
    "vix8_it":(ivr<=-.08,"sec","it",1,5),"vix8_pharma":(ivr<=-.08,"sec","pharma",1,10),"newlow5_far":(lo250>=.05,"hi52","lo",1,10),"up3_fuel":((mk>0).rolling(3).sum()==3,"sec","omc",1,5),"up4_bank":((mk>0).rolling(4).sum()==4,"sec","bank",1,5)}
    out=[]
    for nm,(w,n,s_,dr,hd) in W_.items():
        f=fresh(w); pt=paths(M(f,n,s_),dr); pa=paths(M(f,"all","-"),dr); r,d=sim(pt,4,"time",hd); x=r-.001; idx=pt[5]; g=pd.Series(x).groupby(idx).mean(); b=g.sort_values().index[:-5]
        ra,_=sim(pa,4,"time",hd)
        print(f"{nm:14s} n {len(x)} days {len(g)} PF {pf(x):.2f} at.8 {pf(x-.007):.2f} 21-23 {pf(x[idx<cut]):.2f} 24-26 {pf(x[idx>=cut]):.2f} -5best {pf(x[np.isin(idx,b)]):.2f} allstk {pf(ra-.001):.2f} days+ {(g>0).mean():.2f} win {(x>0).mean():.2f} avg {100*x.mean():.2f}% rpd {100*x.sum()/d.sum():.3f} t {g.mean()/g.std()*len(g)**.5:.1f} worst {100*g.min():.1f} | yrs",{int(y):round(pf(x[cal[idx].year==y]),2) for y in np.unique(cal[idx].year)})
        med=[]
        for k in(.5,1,1.5,2.5,4):
            for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                for h in(1,2,3,5,7,10,20):
                    q,dd=sim(pt,k,ex,h); y=q-.001; med.append(pf(y)); out.append((nm,k,ex,h,len(y),len(g),pf(y),pf(y[idx<cut]),pf(y[idx>=cut]),100*y.mean(),100*y.sum()/dd.sum(),(y>0).mean()))
        print("     all 385 exits: median",round(float(np.nanmedian(med)),2),"share>1",round(float((np.array(med)>1).mean()),2)," late entry (next close):",end=" ")
        i=idx; # one session later: from the close of the entry day to the close of the exit day
        if hd>1:
            e=pt[0][:,0]; late=((1+dr*pt[3][:,hd-1])/(1+dr*pt[3][:,0])-1)*dr; print(round(pf(late-.001),2))
        else: print("-")
    pd.DataFrame(out,columns="rule k exit hold n days pf is oos avg rpd win".split()).to_csv("wired_cells.csv",index=False)
    # hourly check of the two same-day rules
    h=pd.read_pickle("h1.pkl"); last=h[h.m==855].set_index(["sym","day"]).c
    for nm in("copper4_metal","crude4_oil"):
        w,n,s_,dr,hd=W_[nm]; f=fresh(w); days=set(cal[i+1] for i in np.flatnonzero(f) if i+1<T); names={x+".NS" for x,mm in zip(stk,SECM[s_]) if mm}
        for m_ in(555,615,675):
            o=h[(h.m==m_)&h.sym.isin(names)].set_index(["sym","day"]).o; r=(-(last.reindex(o.index)/o-1)).dropna(); r=r[r.abs()<.2]; i=r.index.get_level_values(1).isin(days); print(nm,m_//60,m_%60,"n",i.sum(),"PF",round(pf(r[i].values-.001),2),"other days",round(pf(r[~i].values-.001),2))
