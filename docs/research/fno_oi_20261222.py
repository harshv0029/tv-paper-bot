import sys,numpy as np,pandas as pd,time
sys.path.insert(0,'/home/user/tv-paper-bot')
import market_history as mh
T0=time.time()
f=[]
for y in range(2021,2027):
    d=mh.load("fno_nse",None,f"{y}-01-01",f"{y}-12-31")
    d=d[(d.typ.isin(["STF","IDF"]))|((d.typ=="IDO")&d.sym.isin(["NIFTY","BANKNIFTY"]))][["date","sym","typ","exp","cp","settle","vol","oi"]]
    fu=d[d.typ!="IDO"].sort_values("exp"); g=fu.groupby(["sym","date"])
    a=g.agg(oi=("oi","sum"),s1=("settle","first"),e1=("exp","first")).reset_index()
    o=d[d.typ=="IDO"].pivot_table(index=["sym","date"],columns="cp",values=["oi","vol"],aggfunc="sum")
    o.columns=[c[0]+c[1] for c in o.columns]; f.append(a.merge(o.reset_index(),how="left",on=["sym","date"]))
F=pd.concat(f); F["date"]=pd.to_datetime(F.date)
syms=sorted(set(F.sym)); IX={"NIFTY":"^NSEI","BANKNIFTY":"^NSEBANK"}
p=mh.load("1d",[s+".NS" for s in syms if s not in IX],"2020-10-01","2026-12-21")
q=mh.load("idx1d",list(IX.values()),"2020-10-01","2026-12-21")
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
def mk(fn,ss): return {s:fn(SP[s]).fillna(False) for s in ss}
for w in(1,5):
  for th in(.10,.25):
    for ss,grp in((stk,"stk"),(idx,"idx")):
      t=th if grp=="stk" else th/2
      doi=lambda m:(m.oi/m.oi.shift(w)-1).where(lambda z:z.abs()<1.5)
      ret=lambda m:(m.Ac/m.Ac.shift(w)-1); z=lambda m:ret(m)/(m.atr/m.Ac*np.sqrt(w))
      for nm,fn in {"oiup_pxup":lambda m:(doi(m)>t)&(z(m)>.5),"oiup_pxdn":lambda m:(doi(m)>t)&(z(m)<-.5),"oiup_flat":lambda m:(doi(m)>t)&(z(m).abs()<.25),
         "oidn_flat":lambda m:(doi(m)<-t)&(z(m).abs()<.25),"oidn_pxup":lambda m:(doi(m)<-t)&(z(m)>.5),"oidn_pxdn":lambda m:(doi(m)<-t)&(z(m)<-.5)}.items():
        run(f"{nm}_w{w}_t{int(t*1000)}",mk(fn,ss),grp)
base=mk(lambda m:pd.Series(np.arange(len(m))%10==0)&m.oi.notna(),stk);run("control_every10d",base,"stk")
run("control_all",mk(lambda m:m.oiPE.notna(),idx),"idx")
for nm,c in(("pcroi",("oiPE","oiCE")),("pcrvol",("volPE","volCE"))):
  for lb in(60,120):
    rk=lambda m:(m[c[0]]/m[c[1]]).rolling(lb).rank(pct=True)
    up=lambda m:m.Ac>m.Ac.shift()
    for q in(.8,.9):
      run(f"{nm}_hi{q}_l{lb}",mk(lambda m:rk(m)>q,idx),"idx");run(f"{nm}_lo{1-q:.1f}_l{lb}",mk(lambda m:rk(m)<1-q,idx),"idx")
      run(f"{nm}_hi{q}_l{lb}_upday",mk(lambda m:(rk(m)>q)&up(m),idx),"idx");run(f"{nm}_lo{1-q:.1f}_l{lb}_dnday",mk(lambda m:(rk(m)<1-q)&~up(m),idx),"idx")
  sl=lambda m:(m[c[0]]/m[c[1]]).rolling(5).mean()-(m[c[0]]/m[c[1]]).rolling(20).mean()
  run(f"{nm}_trendup",mk(lambda m:(sl(m)>0)&(sl(m).shift()<=0),idx),"idx");run(f"{nm}_trenddn",mk(lambda m:(sl(m)<0)&(sl(m).shift()>=0),idx),"idx")
def bas(m):
    dte=(m.e1-m.ts).dt.days; return ((m.s1/m.craw-1)*365/dte).where(dte>4)
for ss,grp in((stk,"stk"),(idx,"idx")):
  for q in(.05,.95):
    run(f"basis_{'hi' if q>.5 else 'lo'}",mk(lambda m:(bas(m).rolling(120,min_periods=60).rank(pct=True)>q) if q>.5 else (bas(m).rolling(120,min_periods=60).rank(pct=True)<q),ss),grp)
  run("basis_neg_cross",mk(lambda m:(bas(m)<0)&(bas(m).shift()>=0),ss),grp);run("basis_pos_cross",mk(lambda m:(bas(m)>0)&(bas(m).shift()<=0),ss),grp)
D=pd.DataFrame(rows,columns="sig grp dir k exit hold n pf10 pf35 is oos avg rpd".split());D.to_csv(sys.argv[1],index=False)
pd.set_option("display.width",200)
print(len(SP),len(D),f"{time.time()-T0:.0f}s");C=D[D.sig.str.startswith("control")]
print(C.groupby(["grp","dir"]).pf10.describe()[["min","50%","max"]])
D=D.merge(C[["grp","dir","k","exit","hold","pf10"]].rename(columns={"pf10":"ctl"}),on=["grp","dir","k","exit","hold"])
D["mn"]=D[["is","oos"]].min(axis=1);D["lift"]=D.pf10/D.ctl
b=D[(D.n>=50)&~D.sig.str.startswith("control")].sort_values("mn",ascending=False).groupby(["sig","grp","dir"]).head(1)
print(b.head(24).round(3).to_string(index=False))
print("median pf by sig, holds IS&OOS>1 share");v=D[~D.sig.str.startswith("control")].groupby(["sig","grp","dir"]).agg(med=("pf10","median"),lift=("lift","median"),both=("mn",lambda x:(x>1).mean()),n=("n","first"));print(v.sort_values("lift",ascending=False).head(16).round(3).to_string())
