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

def show(nm,sig,dr,k,ex,hd):
    pt=paths(sig,dr); r,d=sim(pt,k,ex,hd); x=pd.Series(r-.001,index=pd.to_datetime(pt[5])); x35=pd.Series(r-.0035,index=x.index)
    dy=x.groupby(level=0).mean(); g=x.groupby(x.index.year)
    rng=np.random.default_rng(1); mo=[v.values for _,v in x.groupby(x.index.to_period("M"))]
    bs=[pf(np.concatenate([mo[i] for i in rng.integers(0,len(mo),len(mo))])) for _ in range(400)]
    top=x.groupby(level=0).sum().sort_values(ascending=False)
    ex10=x[~x.index.isin(top.index[:10])]
    print(f"{nm:34s} n{len(x):5d} days{len(dy):4d} pf{pf(x):.2f} pf35 {pf(x35):.2f} daypf{pf(dy):.2f} ex10best {pf(ex10):.2f} boot5% {np.nanpercentile(bs,5):.2f} rpd {x.sum()/d.sum()*100:.3f} yr",{y:(len(v),round(pf(v),2)) for y,v in g})
doi=lambda m,w:(m.oi/m.oi.shift(w)-1).where(lambda z:z.abs()<1.5)
z=lambda m,w:(m.Ac/m.Ac.shift(w)-1)/(m.atr/m.Ac*np.sqrt(w))

# B-2123 expiry check: is the washout only the OI that disappears when a monthly contract expires?
XD=np.array(sorted(pd.to_datetime(F[(~F.sym.isin(list(IX)))].e1.dropna().unique())))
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
sigf=lambda m:(doi(m,5)<-.1)&(z(m,5)<-.5)
px=lambda m:(z(m,5)<-.5)&m.oi.notna()

def nonover(m,gap=10):
    g=sigf(m).fillna(False).values; o=np.zeros(len(g),bool); last=-99
    for i in np.flatnonzero(g):
        if i-last>=gap: o[i]=True; last=i
    return pd.Series(o)
def pos_only(m): return pd.Series(sigf(m).fillna(False).values&~pd.Series(sigf(m).fillna(False).values).shift(fill_value=False).values)
show("all",mk(sigf,stk),1,4,"be.5",10)
show("one open per stock (10d)",mk(nonover,stk),1,4,"be.5",10)
g=mk(nonover,stk); d=pd.concat([SP[s_].ts[g[s_].values] for s_ in stk]).value_counts().sort_index()
print("signals/day",d.describe().round(1).to_dict()); print(d[d.index>="2026-12-01"].to_dict())
f8=mk(lambda m:sigf(m),stk); print({s_:list(SP[s_].ts[f8[s_].values].dt.strftime("%m-%d")[-4:]) for s_ in stk if f8[s_].tail(6).any()})
print({s_:str(SP[s_].ts.iloc[-1])[:10] for s_ in stk[:4]})
