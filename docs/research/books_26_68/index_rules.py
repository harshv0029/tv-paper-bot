"""B-2374 / B-2377: book_index.py's rules on NIFTY and BANKNIFTY, daily candles 2008-26, 0.05% cost, in at the next open, out at the stop or the close of the
last session. late = in at 10:15 (NIFTYBEES / BANKBEES hourly, 2024-26). put = the at-the-money put of the nearest expiry, exchange open to close 2021-26,
0.8% a side. Also checks that the live call on a 2-year window finds the same days. Usage: index_rules.py <repo> <out.json>"""
import sys,glob,json,numpy as np,pandas as pd,warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,sys.argv[1]); import book_index as K
C="/home/user/tv-paper-bot/.market_data_cache/"; I=pd.read_csv(C+"idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I.date,errors="coerce"); pf=lambda x:float(x[x>0].sum()/max(-x[x<0].sum(),1e-9))
one=lambda s:I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); tnx=one("^TNX").c
h=pd.concat([x[x.sym.isin(["NIFTYBEES.NS","BANKBEES.NS"])] for x in(pd.read_csv(p,usecols=["sym","ts","o"]) for p in sorted(glob.glob(C+"1h__*.csv.gz")))]); t=h.ts+19800; h["m"]=(t%86400)//60; h["day"]=pd.to_datetime(t//86400,unit="D")
f=pd.read_pickle("/dev/shm/b5/iopt.pkl"); f=f[f.cp=="PE"]; res={}; F={}; same=miss=extra=0
for u,s,e in(("NIFTY","^NSEI","NIFTYBEES.NS"),("BANKNIFTY","^NSEBANK","BANKBEES.NS")):
    d=one(s); d=d[(d.o>0)&(d.h-d.l>.0005*d.c)]; E=K.events(d,tnx); cal=d.index; pc=d.c.shift(); A=(np.maximum(d.h,pc)-np.minimum(d.l,pc)).rolling(14).mean().values; h3=d.h.rolling(3).max().values; g=lambda m:h[(h.sym==e)&(h.m==m)].drop_duplicates("day").set_index("day").o.reindex(cal); rt=(g(615)/g(555)).values; o,hi,lo,c=(d[k].values for k in"ohlc"); z=f[(f.sym==u)&(f.exp>=f.date)]; z=z[z.exp==z.groupby("date").exp.transform("min")]; z={k:x for k,x in z.groupby("date")}
    for i in np.random.default_rng(2).choice(np.arange(len(d)-900,len(d)),60,replace=False):
        w=d.iloc[max(0,i-492):i+1]; a=set(K.events(w,tnx[tnx.index>w.index[0]-pd.Timedelta(days=5)]).iloc[-1].loc[lambda x:x].index); b=set(E.columns[E.iloc[i]]); same+=len(a&b);miss+=len(b-a);extra+=len(a-b)
    for tag,r in K.INDEX.items():
        if r["u"]!=u: continue
        ev=r["event"].split(":")[0]; sd,k,n=r["side"],r["atr_k"],max(1,r["hold"]); R={0:[],1:[]};Y=[];P=[];H=[];free=0
        for i in np.flatnonzero(E[ev].values):
            if i<200 or i<free or i+n>=len(d): continue
            if ev=="gap_tuesday_short" and not o[i+1]>h3[i]: continue
            for late in(0,1):
                if late and not np.isfinite(rt[i+1]): continue
                p=o[i+1]*(rt[i+1] if late else 1); st=p*(1-sd*k*A[i]/c[i]); x=None
                for q in range(i+1,i+1+n):
                    w=c[q] if late and q==i+1 else (lo[q] if sd>0 else hi[q])
                    if (w-st)*sd<=0: x=st if q==i+1 else (min(st,o[q]) if sd>0 else max(st,o[q])); break
                if x is None: x=c[i+n]; q=i+n
                R[late].append(sd*(x/p-1)-.0005)
                if not late: Y.append(cal[i].year); free=q; H.append(q-i)
            if not r["hold"] and cal[i+1] in z:
                w=z[cal[i+1]]; b=w.iloc[(w.strike-o[i+1]).abs().argmin()]
                if abs(b.strike/o[i+1]-1)<.01: P.append(b.c/b.o-1-.016)
        x,l,P,Y=np.array(R[0]),np.array(R[1]),np.array(P),np.array(Y)
        res[tag]={"n":len(x),"pfnet":round(pf(x),3),"pf_to2017":round(pf(x[Y<2018]),3),"pf_2018_26":round(pf(x[Y>=2018]),3),"without_3_best":round(pf(np.sort(x)[:-3]),3),"win_pct":round(100*float((x>0).mean()),1),"avg_net_pct":round(100*float(x.mean()),3),"worst_pct":round(100*float(x.min()),2),"avg_held_hrs":round(6.25*float(np.mean(H)),1),"late":{"n":len(l),"pfnet":round(pf(l),3)},"put":{"n":len(P),"pfnet":round(pf(P),3),"avg_pct":round(100*float(P.mean()),1)} if len(P) else None,"first_day":f"{cal[200]:%Y-%m-%d}","last_day":f"{cal[-1]:%Y-%m-%d}"}
        v=res[tag]; print(f"{tag[:58]:58s} n {v['n']:4d} PF {v['pfnet']:.2f} to17 {v['pf_to2017']:.2f} 18+ {v['pf_2018_26']:.2f} w/o3 {v['without_3_best']:.2f} worst {v['worst_pct']}% | 10:15 {v['late']['pfnet']:.2f} n{v['late']['n']} | put {(v['put'] or {}).get('pfnet')} n{(v['put'] or {}).get('n')} real put {r['put']}")
print("live 2-year window against whole history: same",same,"missed",miss,"extra",extra); json.dump({"ref":"B-2374, B-2377","cost_pct":.05,"results":res},open(sys.argv[2],"w"),indent=0)
