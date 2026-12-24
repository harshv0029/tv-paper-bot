"""B-2218 (B-2022 daily discovery run 5, 24-Dec-2026): futures rollover and the drift around the monthly expiry of NSE stock futures.
Three steps, kept as they were run. Usage: python3 expiry_drift_20261224.py prep | sweep <out.csv> <0..2> | final <rows.json> <cells.csv.gz>
Reads the market-data-v1 store; the pickle and sweep files live in the working directory."""
import sys
MODE = sys.argv.pop(1)
PREP = r"""
import sys,numpy as np,pandas as pd,time
sys.path.insert(0,'.')
import market_history as mh
T0=time.time()
f=[]
for y in range(2021,2027):
    d=mh.load("fno_nse",None,f"{y}-01-01",f"{y}-12-31")
    d=d[(d.typ.isin(["STF","IDF"]))|((d.typ=="IDO")&d.sym.isin(["NIFTY","BANKNIFTY"]))][["date","sym","typ","exp","cp","settle","vol","oi"]]
    fu=d[d.typ!="IDO"].sort_values("exp"); g=fu.groupby(["sym","date"])
    a=g.agg(oi=("oi","sum"),n1=("oi","first"),s1=("settle","first"),e1=("exp","first")).reset_index()
    o=d[d.typ=="IDO"].pivot_table(index=["sym","date"],columns="cp",values=["oi","vol"],aggfunc="sum")
    o.columns=[c[0]+c[1] for c in o.columns]; f.append(a.merge(o.reset_index(),how="left",on=["sym","date"]))
F=pd.concat(f); F["date"]=pd.to_datetime(F.date)
syms=sorted(set(F.sym)); IX={"NIFTY":"^NSEI","BANKNIFTY":"^NSEBANK"}
p=mh.load("1d",[s+".NS" for s in syms if s not in IX],"2020-10-01","2026-12-23")
q=mh.load("idx1d",list(IX.values()),"2020-10-01","2026-12-23")
P=pd.concat([p,q])
if "sym" not in P: raise SystemExit(P.columns)
inv={v:k for k,v in IX.items()}
P["s"]=[inv.get(x,x.replace(".NS","")) for x in P.sym]
SP={}
for s,x in P.groupby("s"):
    x=x.sort_values("ts").drop_duplicates("ts"); m=x.merge(F[F.sym==s].drop(columns="sym"),left_on="ts",right_on="date",how="left").reset_index(drop=True)
    if m.oi.notna().sum()<120: continue
    r=(m.adj/m.c).values if m.adj.notna().all() else np.ones(len(m))
    for k in "ohlc": m["A"+k]=m[k]*r
    pc=m.Ac.shift(); tr=np.maximum(m.Ah-m.Al,np.maximum((m.Ah-pc).abs(),(m.Al-pc).abs())); m["atr"]=tr.rolling(14).mean()
    sp=m["split"].where(m["split"]>0,1).fillna(1).values if "split" in m else np.ones(len(m))
    m["craw"]=m.c.values*np.r_[np.cumprod(sp[::-1])[::-1][1:],1.0]  # store closes are split-adjusted, futures prices are not
    k=(m.s1/m.craw).rolling(5,center=True,min_periods=1).median(); m.loc[(k-1).abs()>.08,"craw"]=np.nan  # unlisted demerger / bonus: skip
    SP[s]=m
import pickle; pickle.dump(SP,open("./sp.pkl","wb")); print(len(SP),f"{time.time()-T0:.0f}s")
"""
SWEEP = r"""
import sys,pickle,time,numpy as np,pandas as pd
T0=time.time()
IX={"NIFTY":"^NSEI","BANKNIFTY":"^NSEBANK"}
SP=pickle.load(open("./sp.pkl","rb"))
H=20
def paths(sig,dr):
    out=[]
    for s,g in sig.items():
        m=SP[s];i=np.flatnonzero(g.values);i=i[(i+H+1<len(m))&(i>20)]
        if len(i)==0: continue
        ix=i[:,None]+1+np.arange(H)
        O,Hi,L,C=(m["A"+k].values[ix] for k in "ohlc"); e=O[:,0]; a=m.atr.values[i]
        ok=(e>0)&(a>0)&np.isfinite(C).all(1)&(np.abs(C/e[:,None]-1)<.6).all(1)
        out.append((dr*(O/e[:,None]-1)[ok],dr*((Hi if dr>0 else L)/e[:,None]-1)[ok],dr*((L if dr>0 else Hi)/e[:,None]-1)[ok],dr*(C/e[:,None]-1)[ok],(a/e)[ok],m.ts.values[i][ok]))
    return None if not out else [np.concatenate(z) for z in zip(*out)]
def sim(pt,k,ex,hold):
    O,B,W,C,a,ts=pt;n=len(a);R=k*a;st=-R.copy();res=np.full(n,np.nan);best=np.zeros(n);d=np.full(n,hold)
    tgt={"1R":1,"1.5R":1.5,"2R":2,"3R":3}.get(ex)
    for j in range(hold):
        op=np.isnan(res); h=op&(W[:,j]<=st); res[h]=np.minimum(st,O[:,j])[h] if j else st[h]; d[h]=j+1
        if tgt:
            h=np.isnan(res)&(B[:,j]>=tgt*R); res[h]=np.maximum(tgt*R,O[:,j])[h];d[h]=j+1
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
rows=[]
def run(name,sig,grp):
    for dr in(1,-1):
        pt=paths(sig,dr)
        if pt is None or len(pt[4])<30: continue
        ins=pt[5]<np.datetime64("2024-01-01")
        for k in(.5,1,1.5,2.5,4):
            for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                for hd in(1,3,5,10,20):
                    r,d=sim(pt,k,ex,hd);x=r-.001
                    rows.append((name,grp,"long" if dr>0 else "short",k,ex,hd,len(x),pf(x),pf(r-.0035),pf(x[ins]) if ins.sum()>14 else np.nan,pf(x[~ins]) if (~ins).sum()>14 else np.nan,x.mean()*100,x.sum()/d.sum()*100))
stk=[s for s in SP if s not in IX]; idx=[s for s in SP if s in IX]
part=int(sys.argv[2])
CAL=sorted(set(SP["RELIANCE"].ts)); CI={t:i for i,t in enumerate(CAL)}
exps=sorted({t for t in SP["RELIANCE"].loc[SP["RELIANCE"].e1==SP["RELIANCE"].ts,"ts"]})
near={}
for t in CAL:
    i=CI[t]; near[t]=min((i-CI[e] for e in exps),key=abs) if exps else 99
print("expiries",len(exps),exps[-3:],flush=True)
def mk(fn,ss): return {s:pd.Series(fn(SP[s])).fillna(False).astype(bool) for s in ss}
off=lambda m:m.ts.map(near)
z=lambda m,w:(m.Ac/m.Ac.shift(w)-1)/(m.atr/m.Ac*np.sqrt(w))
def rollx(m):
    r=((m.oi-m.n1)/m.oi).where(m.e1==m.ts); e=r.dropna(); d=(e-e.shift().rolling(3).mean()); return d.reindex(m.index)
J=[]
for th in(.02,.05):
    J+= [(f"roll_hi{int(th*100)}_up",lambda m,th=th:(rollx(m)>th)&(z(m,20)>.5)),(f"roll_hi{int(th*100)}_dn",lambda m,th=th:(rollx(m)>th)&(z(m,20)<-.5)),
         (f"roll_lo{int(th*100)}_up",lambda m,th=th:(rollx(m)<-th)&(z(m,20)>.5)),(f"roll_lo{int(th*100)}_dn",lambda m,th=th:(rollx(m)<-th)&(z(m,20)<-.5))]
J+= [("exp0_px20up",lambda m:(off(m)==0)&(z(m,20)>.5)),("exp0_px20dn",lambda m:(off(m)==0)&(z(m,20)<-.5))]
for w,t in((3,1.),(5,1.),(5,2.)):
    J+= [(f"exprev_dn{w}_{t:.0f}",lambda m,w=w,t=t:(off(m)==0)&(z(m,w)<-t)),(f"exprev_up{w}_{t:.0f}",lambda m,w=w,t=t:(off(m)==0)&(z(m,w)>t)),
         (f"ctlrev_dn{w}_{t:.0f}",lambda m,w=w,t=t:(off(m).abs()>4)&(z(m,w)<-t)&(m.oi.notna())&(m.index%3==0)),(f"ctlrev_up{w}_{t:.0f}",lambda m,w=w,t=t:(off(m).abs()>4)&(z(m,w)>t)&(m.oi.notna())&(m.index%3==0))]
for k in range(-5,6): J.append((f"cal_exp{k:+d}",lambda m,k=k:(off(m)==k)&m.oi.notna()))
J.append(("control_every10d",lambda m:(m.index%10==0)&m.oi.notna()))
J.append(("ctl20up",lambda m:(m.index%10==0)&m.oi.notna()&(z(m,20)>.5))); J.append(("ctl20dn",lambda m:(m.index%10==0)&m.oi.notna()&(z(m,20)<-.5)))
for i,(nm,fn) in enumerate(J):
    if i%3==part: run(nm,mk(fn,stk),"stk")
D=pd.DataFrame(rows,columns="sig grp dir k exit hold n pf10 pf35 is oos avg rpd".split()); D.to_csv(sys.argv[1],index=False); print(len(D),f"{time.time()-T0:.0f}s")
"""
FINAL = r"""
import sys,pickle,time,numpy as np,pandas as pd
T0=time.time()
IX={"NIFTY":"^NSEI","BANKNIFTY":"^NSEBANK"}
SP=pickle.load(open("./sp.pkl","rb"))
H=20
def paths(sig,dr):
    out=[]
    for s,g in sig.items():
        m=SP[s];i=np.flatnonzero(g.values);i=i[(i+H+1<len(m))&(i>20)]
        if len(i)==0: continue
        ix=i[:,None]+1+np.arange(H)
        O,Hi,L,C=(m["A"+k].values[ix] for k in "ohlc"); e=O[:,0]; a=m.atr.values[i]
        ok=(e>0)&(a>0)&np.isfinite(C).all(1)&(np.abs(C/e[:,None]-1)<.6).all(1)
        out.append((dr*(O/e[:,None]-1)[ok],dr*((Hi if dr>0 else L)/e[:,None]-1)[ok],dr*((L if dr>0 else Hi)/e[:,None]-1)[ok],dr*(C/e[:,None]-1)[ok],(a/e)[ok],m.ts.values[i][ok]))
    return None if not out else [np.concatenate(z) for z in zip(*out)]
def sim(pt,k,ex,hold):
    O,B,W,C,a,ts=pt;n=len(a);R=k*a;st=-R.copy();res=np.full(n,np.nan);best=np.zeros(n);d=np.full(n,hold)
    tgt={"1R":1,"1.5R":1.5,"2R":2,"3R":3}.get(ex)
    for j in range(hold):
        op=np.isnan(res); h=op&(W[:,j]<=st); res[h]=np.minimum(st,O[:,j])[h] if j else st[h]; d[h]=j+1
        if tgt:
            h=np.isnan(res)&(B[:,j]>=tgt*R); res[h]=np.maximum(tgt*R,O[:,j])[h];d[h]=j+1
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
rows=[]
def run(name,sig,grp):
    for dr in(1,-1):
        pt=paths(sig,dr)
        if pt is None or len(pt[4])<30: continue
        ins=pt[5]<np.datetime64("2024-01-01")
        for k in(.5,1,1.5,2.5,4):
            for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                for hd in(1,3,5,10,20):
                    r,d=sim(pt,k,ex,hd);x=r-.001
                    rows.append((name,grp,"long" if dr>0 else "short",k,ex,hd,len(x),pf(x),pf(r-.0035),pf(x[ins]) if ins.sum()>14 else np.nan,pf(x[~ins]) if (~ins).sum()>14 else np.nan,x.mean()*100,x.sum()/d.sum()*100))
stk=[s for s in SP if s not in IX]; idx=[s for s in SP if s in IX]
part=0
CAL=sorted(set(SP["RELIANCE"].ts)); CI={t:i for i,t in enumerate(CAL)}
exps=sorted({t for t in SP["RELIANCE"].loc[SP["RELIANCE"].e1==SP["RELIANCE"].ts,"ts"]})
near={}
for t in CAL:
    i=CI[t]; near[t]=min((i-CI[e] for e in exps),key=abs) if exps else 99
print("expiries",len(exps),exps[-3:],flush=True)
def mk(fn,ss): return {s:pd.Series(fn(SP[s])).fillna(False).astype(bool) for s in ss}
off=lambda m:m.ts.map(near)
z=lambda m,w:(m.Ac/m.Ac.shift(w)-1)/(m.atr/m.Ac*np.sqrt(w))
def rollx(m):
    r=((m.oi-m.n1)/m.oi).where(m.e1==m.ts); e=r.dropna(); d=(e-e.shift().rolling(3).mean()); return d.reindex(m.index)
J=[]
for th in(.02,.05):
    J+= [(f"roll_hi{int(th*100)}_up",lambda m,th=th:(rollx(m)>th)&(z(m,20)>.5)),(f"roll_hi{int(th*100)}_dn",lambda m,th=th:(rollx(m)>th)&(z(m,20)<-.5)),
         (f"roll_lo{int(th*100)}_up",lambda m,th=th:(rollx(m)<-th)&(z(m,20)>.5)),(f"roll_lo{int(th*100)}_dn",lambda m,th=th:(rollx(m)<-th)&(z(m,20)<-.5))]
J+= [("exp0_px20up",lambda m:(off(m)==0)&(z(m,20)>.5)),("exp0_px20dn",lambda m:(off(m)==0)&(z(m,20)<-.5))]
for w,t in((3,1.),(5,1.),(5,2.)):
    J+= [(f"exprev_dn{w}_{t:.0f}",lambda m,w=w,t=t:(off(m)==0)&(z(m,w)<-t)),(f"exprev_up{w}_{t:.0f}",lambda m,w=w,t=t:(off(m)==0)&(z(m,w)>t)),
         (f"ctlrev_dn{w}_{t:.0f}",lambda m,w=w,t=t:(off(m).abs()>4)&(z(m,w)<-t)&(m.oi.notna())&(m.index%3==0)),(f"ctlrev_up{w}_{t:.0f}",lambda m,w=w,t=t:(off(m).abs()>4)&(z(m,w)>t)&(m.oi.notna())&(m.index%3==0))]
for k in range(-5,6): J.append((f"cal_exp{k:+d}",lambda m,k=k:(off(m)==k)&m.oi.notna()))
J.append(("control_every10d",lambda m:(m.index%10==0)&m.oi.notna()))
J.append(("ctl20up",lambda m:(m.index%10==0)&m.oi.notna()&(z(m,20)>.5))); J.append(("ctl20dn",lambda m:(m.index%10==0)&m.oi.notna()&(z(m,20)<-.5)))

JD=dict(J)
JD["eom0_dn"]=None
mon=pd.Series(CAL); last=set(mon.groupby([mon.dt.year,mon.dt.month]).max())
def rep(nm,fn,k=4,ex="be.5",hd=5,cost=.001):
    pt=paths(fn if isinstance(fn,dict) else mk(fn,stk),DR); r,d=sim(pt,k,ex,hd); x=pd.DataFrame({"t":pt[5],"r":r-cost}); g=x.groupby("t").r.mean()
    y=x.groupby(x.t.dt.year).r.apply(pf).round(2).to_dict()
    mm=g.sort_values(ascending=False); w=x[~x.t.isin(mm.index[:5])]
    print(f"{nm:16s} n={len(x)} days={len(g)} pf={pf(x.r):.2f} pf35={pf(x.r-.0025):.2f} win%={100*(x.r>0).mean():.0f} dayavg={100*g.mean():.2f}% t={g.mean()/g.std()*len(g)**.5:.2f} posdays={100*(g>0).mean():.0f}% pf_wo_best5={pf(w.r):.2f} capday={x.groupby('t').size().max()} yrs={y}",flush=True)
    return g
dn=lambda m:(z(m,20)<-.5)&m.oi.notna()

Z=pd.DataFrame({s:pd.Series(z(SP[s],20).values,index=SP[s].ts.values).where(SP[s].oi.notna().values) for s in stk})
O=pd.Series({t:near[t] for t in CAL}); Z=Z[Z.index.isin(O.index)]
def pick(o,N,worst=True):
    q=Z.where(Z<-.5); q=q[(O.reindex(q.index)==o).values]; rk=q.rank(axis=1,ascending=worst); w=(rk<=N)
    return {s:pd.Series(SP[s].ts.map(w[s]).fillna(False).astype(bool).values,index=SP[s].index) for s in stk}

import glob,json,warnings; warnings.filterwarnings("ignore")
JJ=dict(J); D=pd.concat([pd.read_csv(f) for f in glob.glob("o?.csv")]); D["mn"]=D[["is","oos"]].min(axis=1)
b=D[(D.n>=80)].sort_values("mn",ascending=False).groupby(["sig","dir"]).head(1)
def num(v): return str(v).replace(".","d")
def row(sig,dr,k,ex,hd,sg,tag=None):
    pt=paths(sg,1 if dr=="long" else -1); r,d=sim(pt,k,ex,hd); x=r-.001; ins=pt[5]<np.datetime64("2024-01-01")
    med=D[(D.sig==sig)&(D.dir==dr)].pf10.median() if tag is None else None
    return {"tag":tag or f"expiry_fut__{sig.replace('+','p').replace('-','m')}__{dr}__1d__atr{num(float(k))}_exit{num(ex)}_h{hd}__v1","family":"fno_oi","grp":"stk","dir":dr,"sig":sig,"k":float(k),"exit":ex,"hold":int(hd),
     "pfnet":round(float(pf(x)),3),"pf35":round(float(pf(r-.0035)),3),"pf_2123":round(float(pf(x[ins])),3),"pf_2426":round(float(pf(x[~ins])),3),"n_2426":int((~ins).sum()),"avg_net_pct":round(float(x.mean()*100),3),
     "win_pct":round(float((x>0).mean()*100),1),"n":len(x),"avg_hold_days":round(float(d.mean()),2),"ret_per_day_pct":round(float(x.sum()/d.sum()*100),4),"median_pf_of_cells":None if med is None else round(float(med),3),"src":"docs/research/expiry_drift_20261224.py (B-2218)"}
out=[row("exp0_weak20","long",4,"be.5",5,pick(0,20),"expiry_fut__exp0_weak20__long__1d__atr4d0_be0d5_h5__v1"),row("expm5_weak20","short",4,"be.5",5,pick(-5,20),"expiry_fut__expm5_weak20__short__1d__atr4d0_be0d5_h5__v1")]
out+=[row(a.sig,a.dir,a.k,a.exit,int(a.hold),mk(JJ[a.sig],stk)) for a in b.itertuples()]
json.dump({"ref":"B-2022 daily discovery run 5, 2026-12-24 (F&O store 2021-2026, monthly expiry drift and futures rollover)","rows":out},open(sys.argv[1],"w"),indent=0)
print(out[0],out[1],len(out))
D.to_csv(sys.argv[2],index=False,compression={"method":"gzip","mtime":0},float_format="%.4f")
print("last expiry picks",[s for s,v in pick(0,20).items() if v[SP[s].ts==pd.Timestamp("2026-11-23")].any()])
"""
exec({"prep": PREP, "sweep": SWEEP, "final": FINAL}[MODE])
