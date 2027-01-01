"""Books 13 (Fontanills), 15 (Jordan), 16 (Gallacher): option structures on NSE index options, exchange daily settlement prices 2021-2026.
Entry at the day's settlement for every leg (each leg traded that day), marks at each later settlement, expiry at the index close. P&L in % of the index.
Cost: 0.8% of the premium of every leg, 0.05% for a future. Usage: ob.py <SYM>"""
import sys,numpy as np,pandas as pd,time,warnings
warnings.filterwarnings("ignore"); T0=time.time(); SYM=sys.argv[1]; C="/home/user/tv-paper-bot/.market_data_cache/"
IDX={"NIFTY":"^NSEI","BANKNIFTY":"^NSEBANK","FINNIFTY":"NIFTY_FIN_SERVICE.NS","MIDCPNIFTY":"NIFTY_MID_SELECT.NS"}[SYM]
D=[]
for y in range(2021,2027):
    d=pd.read_csv(f"{C}fno_nse__{y}.csv.gz",usecols="date sym typ exp strike cp settle c vol".split()); D.append(d[(d.sym==SYM)&(d.typ=="IDO")])
D=pd.concat(D); D["cp"]=D.cp.str[0]; D["p"]=D.settle.where(D.settle>0,D.c)
ix=pd.read_csv(C+"idx1d__all.csv.gz",usecols=["sym","date","c"]); SP=ix[ix.sym==IDX].drop_duplicates("date").set_index("date").c
if len(SP)<900:   # the store has too few index closes: near future's settlement instead
    f=[]
    for y in range(2021,2027):
        d=pd.read_csv(f"{C}fno_nse__{y}.csv.gz",usecols="date sym typ exp settle".split()); f.append(d[(d.sym==SYM)&(d.typ=="IDF")])
    SP=pd.concat(f).sort_values(["date","exp"]).drop_duplicates("date").set_index("date").settle; print("spot = near future",len(SP))
days=np.array(sorted(set(D.date)&set(SP.index))); di={d:i for i,d in enumerate(days)}; spot=SP.reindex(days).values.astype(float); N=len(days)
D=D[D.date.isin(di)]; D["i"]=D.date.map(di)
B={}   # exp -> (strikes, call marks, put marks, call vol, put vol) on the days axis
for e,g in D.groupby("exp"):
    K=np.sort(g.strike.unique()); ks={k:j for j,k in enumerate(K)}; j=g.strike.map(ks).values; i=g.i.values; o=[]
    for cp in "CP":
        m=(g.cp==cp).values; P=np.full((N,len(K)),np.nan,np.float32); V=np.zeros((N,len(K)),np.float32); P[i[m],j[m]]=g.p.values[m]; V[i[m],j[m]]=g.vol.values[m]; o+= [P,V]
    B[e]=(K,o[0],o[2],o[1],o[3])
exps=np.array(sorted(B)); ed=pd.to_datetime(exps); dd=pd.to_datetime(days)
ei=np.searchsorted(days,exps,side="right")-1   # last trading day on or before the expiry
print(SYM,N,len(exps),f"{time.time()-T0:.0f}s",flush=True)
ret=np.r_[np.nan,np.diff(spot)/spot[:-1]]; r=pd.Series(ret); rv20=(r.rolling(20).std()*252**.5).values; mad30=(r.abs().rolling(30).mean()*252**.5*1.2533).values
s=pd.Series(spot); sma50=s.rolling(50).mean().values; sma20=s.rolling(20).mean(); up=(spot>sma50)&(sma20.diff(5)>0).values; dn=(spot<sma50)&(sma20.diff(5)<0).values
rng60=((s.rolling(60).max()/s.rolling(60).min())-1).values
def near(K,x): return int(np.abs(K-x).argmin())
def mark(e,cp,j,a,b):   # marks of one option on days a..b, last value carried over a gap, intrinsic on the expiry day
    K,Pc,Pp,_,_=B[e]; v=(Pc if cp=="C" else Pp)[a:b+1,j].astype(float).copy(); q=ei[np.searchsorted(exps,e)]
    if a<=q<=b: v[q-a]=max(spot[q]-K[j],0) if cp=="C" else max(K[j]-spot[q],0)
    if np.isnan(v).any(): v=pd.Series(v).ffill().values
    return v
DT=(4,15,30,45,60,90)
iv=np.full(N,np.nan); EMs={}
for i in range(N):
    dte=(ed-dd[i]).days.values; ok=np.flatnonzero((dte>=2)&(dte<=130)&(ei>i+1)|((dte>=2)&(ei>i)&(dte<=130)))
    for t in DT:
        c=[z for z in ok if abs(dte[z]-t)<=max(3,t*.35)]
        if not c: continue
        for z in sorted(c,key=lambda z:abs(dte[z]-t))[:3]:
            e=exps[z]; K,Pc,Pp,Vc,Vp=B[e]; f0=spot[i]; j=near(K,f0)
            if not(Vc[i,j]>=50 and Vp[i,j]>=50): continue
            F=K[j]+Pc[i,j]-Pp[i,j]; j=near(K,F); st=Pc[i,j]+Pp[i,j]
            if not(Vc[i,j]>=50 and Vp[i,j]>=50 and st>0) or abs(F/f0-1)>.03: continue
            EMs[(i,t)]=(z,j,F,st,dte[z])
            if t==30: iv[i]=st/F/.7979/np.sqrt(dte[z]/365)
            break
ivs=pd.Series(iv).ffill(limit=5); ivp=ivs.rolling(250,min_periods=120).rank(pct=True).values; ivd=(ivs-ivs.shift(5)).values
def legs(nm,i,t):
    q=EMs.get((i,t)); 
    if q is None: return None
    z,j0,F,st,_=q; e=exps[z]; K=B[e][0]; k=lambda m:near(K,F+m*st); A=j0
    C_=lambda m,n:(e,"C",k(m) if m else A,n); P_=lambda m,n:(e,"P",k(-m) if m else A,n)
    L={"bullcall_np":[C_(0,1),C_(1,-1),P_(1,-1)],"bullcall_np.5":[C_(0,1),C_(.5,-1),P_(.5,-1)],"bearput_nc":[P_(0,1),P_(1,-1),C_(1,-1)],"bearput_nc.5":[P_(0,1),P_(.5,-1),C_(.5,-1)],
     "riskrev_up":[C_(.5,1),P_(.5,-1)],"riskrev_dn":[P_(.5,1),C_(.5,-1)],"shortput_atm":[P_(0,-1)],"shortput.5":[P_(.5,-1)],"shortput1":[P_(1,-1)],"shortcall.5":[C_(.5,-1)],"shortcall1":[C_(1,-1)],
     "covcall_itm":[(0,"F",0,1),C_(-.5,-1)],"covcall_atm":[(0,"F",0,1),C_(0,-1)],"covcall1":[(0,"F",0,1),C_(1,-1)],"covput1":[(0,"F",0,-1),P_(1,-1)],"fut_put":[(0,"F",0,1),P_(.5,1)],"fut_call":[(0,"F",0,-1),C_(.5,1)],
     "callfly_w":[C_(0,1),C_(1,-2),C_(2,1)],"putfly_w":[P_(0,1),P_(1,-2),P_(2,1)],"jade":[P_(.5,-1),C_(.5,-1),C_(1,1)],"call_ladder_np":[C_(0,1),C_(1,-2),P_(1,-1)],
     "straddle":[C_(0,1),P_(0,1)],"strangle0.5":[C_(.5,1),P_(.5,1)],"strangle1":[C_(1,1),P_(1,1)],"call":[C_(0,1)],"put":[P_(0,1)],"call_otm":[C_(.5,1)],"put_otm":[P_(.5,1)],
     "bullcall":[C_(0,1),C_(1,-1)],"bearput":[P_(0,1),P_(1,-1)],"bullcall0.5":[C_(0,1),C_(.5,-1)],"bearput0.5":[P_(0,1),P_(.5,-1)],"bullput":[P_(.5,-1),P_(1.25,1)],"bearcall":[C_(.5,-1),C_(1.25,1)],"bullput_atm":[P_(0,-1),P_(1,1)],"bearcall_atm":[C_(0,-1),C_(1,1)],
     "call1x2":[C_(0,1),C_(1,-2)],"put1x2":[P_(0,1),P_(1,-2)],"callback2x3":[C_(0,-2),C_(.5,3)],"putback2x3":[P_(0,-2),P_(.5,3)],"callback1x2":[C_(0,-1),C_(.5,2)],"putback1x2":[P_(0,-1),P_(.5,2)],
     "ironfly1":[C_(0,-1),P_(0,-1),C_(1,1),P_(1,1)],"ironfly1.5":[C_(0,-1),P_(0,-1),C_(1.5,1),P_(1.5,1)],"condor":[C_(.75,-1),P_(.75,-1),C_(1.25,1),P_(1.25,1)],"condor1x2":[C_(1,-1),P_(1,-1),C_(2,1),P_(2,1)],
     "butterfly":[C_(-.75,1),C_(0,-2),C_(.75,1)],"callfly_otm":[C_(0,1),C_(.5,-2),C_(1,1)],"putfly_otm":[P_(0,1),P_(.5,-2),P_(1,1)],"callladder":[C_(0,1),C_(.5,-1),C_(1,-1)],"putladder":[P_(0,1),P_(.5,-1),P_(1,-1)],
     "covcall":[(0,"F",0,1),C_(.5,-1)],"covput":[(0,"F",0,-1),P_(.5,-1)],"collar":[(0,"F",0,1),P_(.5,1),C_(.5,-1)]}.get(nm)
    if nm.startswith(("calendar","diag")):
        q2=EMs.get((i,{4:30,15:45,30:60,45:90}.get(t,0)))
        if q2 is None or exps[q2[0]]<=e or (ed[q2[0]]-ed[z]).days<12: return None
        e2=exps[q2[0]]; K2=B[e2][0]; cp="P" if nm.endswith("put") else "C"; sg=-1 if cp=="P" else 1
        kn=K[A] if nm.startswith("cal") else F+sg*.5*st; L=[(e,cp,near(K,kn),-1),(e2,cp,near(K2,K[A]),1)]
    return L
NAMES=['bullcall_np', 'bullcall_np.5', 'bearput_nc', 'bearput_nc.5', 'riskrev_up', 'riskrev_dn', 'shortput_atm', 'shortput.5', 'shortput1', 'shortcall.5', 'shortcall1', 'covcall_itm', 'covcall_atm', 'covcall1', 'covput1', 'fut_put', 'fut_call', 'callfly_w', 'putfly_w', 'jade', 'call_ladder_np']
BOTH={"straddle","strangle0.5","strangle1","ironfly1","condor","butterfly","calendar_call"}   # also tested from the other side
H=66; out=[]; bad=0
for nm in NAMES:
    rows=[];PA=[]
    for (i,t),q in EMs.items():
        L=legs(nm,i,t)
        if not L or (t==4 and nm[:3] in("cal","dia") and False): continue
        kk=[(l[0],l[1],l[2]) for l in L]
        if len(set(kk))<len(kk): continue
        z=q[0]; b=min(ei[z],N-1); 
        if b<=i or exps[z]>days[-1]: continue
        F=q[2]; tot=np.zeros(b-i+1); gp=0; ok=True; prem=0
        for e,cp,j,n in L:
            if cp=="F": tot+=n*spot[i:b+1]*1.0; gp+=.0005*F; continue
            K,Pc,Pp,Vc,Vp=B[e]; 
            if not (Vc if cp=="C" else Vp)[i,j]>=20: ok=False;break
            v=mark(e,cp,j,i,b)
            if not np.isfinite(v).all(): ok=False;break
            tot+=n*v; gp+=.008*abs(n)*v[0]; prem+=n*v[0]
        if not ok: bad+=1; continue
        pl=(tot-tot[0])/F; row=np.full(H+1,np.nan); m=min(H,b-i); row[:m+1]=pl[:m+1]; row[m:]=pl[m] if m<H else row[m]
        rows.append((i,t,m,gp/F,prem/F,q[3]/F)); PA.append(row)
    if len(rows)<60: continue
    R=pd.DataFrame(rows,columns="i t m cost prem em".split()); PA=np.array(PA,np.float32); out.append((nm,R,PA)); print(nm,len(R),f"{time.time()-T0:.0f}s",flush=True)
import pickle
lo60=s.rolling(60).min(); hi60=s.rolling(60).max(); k14=((s-s.rolling(14).min())/(s.rolling(14).max()-s.rolling(14).min())).rolling(3).mean(); d14=k14.rolling(3).mean()
XF=dict(near_lo=(s<=lo60*1.01).values,near_hi=(s>=hi60*.99).values,sto_up=((k14>d14)&(d14<.3)).values,sto_dn=((k14<d14)&(d14>.7)).values,dip5=(s/s.shift(5)-1<-.02).values,pop5=(s/s.shift(5)-1>.02).values)
pickle.dump(dict(XF=XF,days=days,spot=spot,ivs=ivs.values,ivp=ivp,ivd=ivd,rv20=rv20,mad=mad30,up=up,dn=dn,rng60=rng60,out=out,EMs=EMs,both=BOTH),open(f"/dev/shm/b2/{SYM}.pkl","wb")); print("skipped for no trade in a leg",bad,f"{time.time()-T0:.0f}s")
