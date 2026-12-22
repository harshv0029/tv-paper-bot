# B-2128 (open interest at breakouts and blowoffs) and B-2130 (futures premium after normal carry). Same path / exit code as
# fno_oi_20261222.py; every signal has a price-only twin (ctl_*).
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

hh=lambda m,n:m.Ah.rolling(n).max().shift(); ll=lambda m,n:m.Al.rolling(n).min().shift()
doi=lambda m,w,l=0:(m.oi/m.oi.shift(w)-1).where(lambda q:q.abs()<1.5).shift(l)
ret=lambda m,w:m.Ac/m.Ac.shift(w)-1
zz=lambda m,w:ret(m,w)/(m.atr/m.Ac*np.sqrt(w))
vr=lambda m:m.v.rolling(5).mean()/m.v.rolling(50).mean().shift(5)
part=sys.argv[2]
SG={}
if part=="oi":
  for n in(10,20):
    t=lambda m,n=n:(hh(m,n)-ll(m,n))<=(1.3*np.sqrt(n))*m.atr.shift()
    for side,br in(("up",lambda m,n=n:m.Ac>hh(m,n)),("dn",lambda m,n=n:m.Ac<ll(m,n))):
      SG[f"ctl_tight{n}_{side}"]=lambda m,t=t,br=br:t(m)&br(m)&m.oi.notna()
      for th in(.10,.20): SG[f"tight{n}_oibuild{int(th*100)}_{side}"]=lambda m,t=t,br=br,th=th,n=n:t(m)&br(m)&(doi(m,n,1)>th)
      SG[f"tight{n}_oifall_{side}"]=lambda m,t=t,br=br,n=n:t(m)&br(m)&(doi(m,n,1)<-.05)
  upt=lambda m:(ret(m,60).shift(5)>.10)&(m.Ac.shift(5)>m.Ac.rolling(50).mean().shift(5))
  mlow=lambda m:(m.Ac<ll(m,21))&(m.Ac.shift()>=ll(m,21).shift())
  SG["ctl_uptrend_monthlow"]=lambda m:upt(m)&mlow(m)&m.oi.notna()
  for q in(.8,.9): SG[f"oihigh{q}_uptrend_monthlow"]=lambda m,q=q:upt(m)&mlow(m)&(m.oi.rolling(120).rank(pct=True).shift().rolling(10).max()>q)
  for zt in(1.0,1.5):
    SG[f"ctl_rally{zt}_vol"]=lambda m,zt=zt:(zz(m,5)>zt)&(vr(m)>1.5)&m.oi.notna()
    for th in(.05,.10): SG[f"blowoff{zt}_oidn{int(th*100)}"]=lambda m,zt=zt,th=th:(zz(m,5)>zt)&(vr(m)>1.5)&(doi(m,5)<-th)
    SG[f"rally{zt}_vol_oiup10"]=lambda m,zt=zt:(zz(m,5)>zt)&(vr(m)>1.5)&(doi(m,5)>.1)
  for n in(20,55):
    for side,br in(("up",lambda m,n=n:(m.Ac>hh(m,n))&(m.Ac.shift()<=hh(m,n).shift())),("dn",lambda m,n=n:(m.Ac<ll(m,n))&(m.Ac.shift()>=ll(m,n).shift()))):
      SG[f"ctl_brk{n}_{side}"]=lambda m,br=br:br(m)&m.oi.notna()
      SG[f"brk{n}_{side}_oiup5"]=lambda m,br=br:br(m)&(doi(m,5)>.05); SG[f"brk{n}_{side}_oidn5"]=lambda m,br=br:br(m)&(doi(m,5)<-.05)
else:
  A={}
  for s,m in SP.items():
    dte=(m.e1-m.ts).dt.days; A[s]=pd.Series(((m.s1/m.craw-1)*365/dte).where(dte>4).values,index=m.ts)
  med=pd.DataFrame({s:A[s] for s in SP if s not in IX}).median(axis=1).rolling(5,min_periods=1).median()  # normal carry, by day
  for s,m in SP.items():
    dte=(m.e1-m.ts).dt.days; pr=(m.s1/m.craw-1).where(dte>4)-m.ts.map(med)*dte/365
    ex=m.ts[(m["div"].fillna(0)>0)].values if "div" in m else np.array([],"M8[ns]")
    j=np.searchsorted(ex,m.ts.values,side="right"); nx=np.array([ex[k] if k<len(ex) else np.datetime64("2100-01-01") for k in j],"M8[ns]")
    m["pr"]=pr.where(~(nx<=m.e1.values)); m["pz"]=(m.pr-m.pr.rolling(60,min_periods=30).mean().shift())/m.pr.rolling(60,min_periods=30).std().shift()
  print("residual premium pct quantiles",(pd.concat([SP[s].pr for s in SP if s not in IX]).quantile([.01,.05,.5,.95,.99])*100).round(2).to_dict())
  for t in(.005,.01):
    SG[f"disc_{t*100:g}pct"]=lambda m,t=t:m.pr<-t; SG[f"prem_{t*100:g}pct"]=lambda m,t=t:m.pr>t
  for t in(2,3):
    SG[f"disc_z{t}"]=lambda m,t=t:m.pz<-t; SG[f"prem_z{t}"]=lambda m,t=t:m.pz>t
  SG["disc_z2_pxdn"]=lambda m:(m.pz<-2)&(zz(m,5)<-.5); SG["ctl_pxdn"]=lambda m:(zz(m,5)<-.5)&m.pz.notna()
  SG["disc_z2_pxup"]=lambda m:(m.pz<-2)&(zz(m,5)>.5); SG["ctl_pxup"]=lambda m:(zz(m,5)>.5)&m.pz.notna()
  SG["prem_z2_pxup"]=lambda m:(m.pz>2)&(zz(m,5)>.5); SG["prem_z2_pxdn"]=lambda m:(m.pz>2)&(zz(m,5)<-.5)
  s5=lambda m:m.pr.rolling(5,min_periods=3).mean()
  SG["turnpos_pxup"]=lambda m:(s5(m)>0)&(s5(m).shift(5)<-.001)&(ret(m,5)>0); SG["turnneg_pxdn"]=lambda m:(s5(m)<0)&(s5(m).shift(5)>.001)&(ret(m,5)<0)
  SG["ctl_5dup"]=lambda m:(ret(m,5)>0)&m.pr.notna()&pd.Series(np.arange(len(m))%3==0); SG["ctl_5ddn"]=lambda m:(ret(m,5)<0)&m.pr.notna()&pd.Series(np.arange(len(m))%3==0)
def show(nm,sig,dr,k,ex,hd):
    pt=paths(sig,dr); r,d=sim(pt,k,ex,hd); x=pd.Series(r-.001,index=pd.to_datetime(pt[5])); x35=pd.Series(r-.0035,index=x.index)
    dy=x.groupby(level=0).mean(); g=x.groupby(x.index.year)
    rng=np.random.default_rng(1); mo=[v.values for _,v in x.groupby(x.index.to_period("M"))]
    bs=[pf(np.concatenate([mo[i] for i in rng.integers(0,len(mo),len(mo))])) for _ in range(400)]
    top=x.groupby(level=0).sum().sort_values(ascending=False)
    ex10=x[~x.index.isin(top.index[:10])]
    print(f"{nm:34s} n{len(x):5d} days{len(dy):4d} pf{pf(x):.2f} pf35 {pf(x35):.2f} daypf{pf(dy):.2f} ex10best {pf(ex10):.2f} boot5% {np.nanpercentile(bs,5):.2f} rpd {x.sum()/d.sum()*100:.3f} yr",{y:(len(v),round(pf(v),2)) for y,v in g})

def nov(fn,gap):  # one open trade per stock
  def f(m):
    g=fn(m).fillna(False).values;o=np.zeros(len(g),bool);l=-99
    for i in np.flatnonzero(g):
      if i-l>=gap:o[i]=True;l=i
    return pd.Series(o)
  return f
cal=np.array(sorted(F.date.unique()))
cnt=F[~F.sym.isin(list(IX))].groupby("e1").sym.nunique(); XD=np.array(sorted(pd.to_datetime(cnt[cnt>50].index)))
xi=np.searchsorted(cal,XD.astype(cal.dtype)); xi=xi[xi<len(cal)]
since=np.full(len(cal),99); until=np.full(len(cal),99)
for i in range(len(cal)):
    a=xi[xi<=i]; b=xi[xi>=i]
    if len(a): since[i]=i-a[-1]
    if len(b): until[i]=b[0]-i
S1=dict(zip(pd.to_datetime(cal),since)); U1=dict(zip(pd.to_datetime(cal),until))
sn=lambda m:m.ts.map(S1).fillna(99); un=lambda m:m.ts.map(U1).fillna(99)

for a_,k,ex,hd in(("brk55_dn_oidn5",1.5,"be.5",3),("brk20_dn_oidn5",4,"be.5",10)):
  c_="ctl_"+a_[:8]
  for nm,c in(("expiry in 5d window",lambda m:sn(m)<=5),("no expiry in window",lambda m:sn(m)>5)):
    show(a_+" "+nm,mk(lambda m:SG[a_](m)&c(m),stk),1,k,ex,hd);show("  same breakdown, any OI",mk(lambda m:SG[c_](m)&c(m),stk),1,k,ex,hd)
  g=mk(SG[a_],stk);d=pd.concat([SP[q].ts[g[q].values] for q in stk]).value_counts();print("   most signals on one day",d.head(3).to_dict())
