"""B-2385: how often a stop is hit by India VIX at entry. Every 5th session, every share in the market-data store list (250), buy and sell, and NIFTY / BANKNIFTY; no rule, so the answer is about VIX alone."""
import sys,glob,json,time,numpy as np,pandas as pd,warnings; warnings.filterwarnings("ignore"); T0=time.time(); S=sys.argv[1]; C0="/home/user/tv-paper-bot/.market_data_cache/"
U=set(json.load(open(S+"/ob/syms.json"))); d=pd.concat([x[x.sym.isin(U)] for x in(pd.read_csv(f) for f in sorted(glob.glob(C0+"1d__*.csv.gz")))]); tc="ts" if "ts" in d else "date"; d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P=lambda k:(d[k]*r).groupby([d.ts,d.sym]).last().unstack(); O,H,L,C=(P(k) for k in"ohlc"); ok=C.notna().sum(axis=1)>100; O,H,L,C=(x[ok] for x in(O,H,L,C))
I=pd.read_csv(C0+"idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I.date,errors="coerce"); g=lambda s:I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); cal=C.index; vix=g("^INDIAVIX").c.reindex(cal).ffill(limit=3); idx={n:g(s) for n,s in(("NIFTY","^NSEI"),("BANKNIFTY","^NSEBANK"))}
pc=C.shift(); A=(np.fmax(H,pc)-np.fmin(L,pc)).rolling(14).mean(); BK=[0,11,13,15,17,20,25,99]; LB=["under 11","11-13","13-15","15-17","17-20","20-25","over 25"]; b=pd.cut(vix,BK,labels=LB); print("VIX",vix.index[0].date(),vix.dropna().shape,"days by range",b.value_counts().reindex(LB).to_dict())
def study(O,H,L,C,A,cost,hz=(1,5,20),step=1):
    Oa,Ha,La,Ca,Aa=(x.values for x in(O,H,L,C,A)); T=len(C); R=[]
    for hd in hz:
        for i in range(60,T-hd-1,step):
            if b.iloc[i]!=b.iloc[i]: continue
            e=Oa[i+1]; a=Aa[i]/e; w=(np.abs(e/Ca[i]-1)<.15)&(a>0); hi=np.nanmax(Ha[i+1:i+1+hd],0)/e-1; lo=np.nanmin(La[i+1:i+1+hd],0)/e-1; c=Ca[i+hd]/e-1; w&=np.isfinite(c)&(np.abs(c)<.6)
            for nm,st in(("2%",.02),("3%",.03),("5%",.05),("1 ATR",a),("2.5 ATR",2.5*a),("4 ATR",4*a)):
                for sd in(1,-1):
                    adv=(-lo if sd>0 else hi); hit=adv>=st; x=np.where(hit,-st,sd*c)-cost; x=x[w]; R.append((hd,nm,sd,b.iloc[i],w.sum(),hit[w].sum(),x[x>0].sum(),-x[x<0].sum(),x.sum(),np.broadcast_to(a,w.shape)[w].sum(),cal[i].year))
    return pd.DataFrame(R,columns="hold stop side vix n hit gp gl net atr yr".split())
def show(q,ttl):
    z=q.groupby(["hold","side","stop","vix"])[["n","hit","gp","gl","net","atr"]].sum(); z["hit%"]=100*z.hit/z.n; z["pf"]=z.gp/z.gl; print("\n==",ttl); 
    for m in("hit%","pf"): print(m); print(z[m].unstack().reindex(columns=LB).round(1 if m=="hit%" else 2).to_string())
    t=q.groupby("vix")[["atr","n"]].sum(); print("average daily range %",(100*t.atr/t.n).reindex(LB).round(2).to_dict())
q=study(O,H,L,C,A,.008,step=3); q.to_pickle(S+"/vix/shares.pkl"); show(q,"shares, 0.8%")
f={k:pd.DataFrame({n:x[k].reindex(cal) for n,x in idx.items()}) for k in"ohlc"}; pc=f["c"].shift(); Ai=(np.fmax(f["h"],pc)-np.fmin(f["l"],pc)).rolling(14).mean(); q=study(f["o"],f["h"],f["l"],f["c"],Ai,.0005); q.to_pickle(S+"/vix/index.pkl"); show(q,"NIFTY and BANKNIFTY, 0.05%")
print(f"{time.time()-T0:.0f}s")
