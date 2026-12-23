# B-2136: O'Neil industry groups. Industries ranked by the median 6-month return of their liquid members (industry map = today's
# snapshot); buy the strongest names of the top groups, short the weakest of the bottom groups. Weekly entries at the next open and
# breakout entries, 0.8% cost. Controls: equally strong stocks whatever their group, strong stocks of weak groups, top-group laggards.
import sys,json,time,numpy as np,pandas as pd
sys.path.insert(0,'/home/user/tv-paper-bot')
import market_history as mh
T0=time.time();COST=.008
raw=json.load(open('docs/sector_map.json'));mp=next(v for v in raw.values() if isinstance(v,dict) and len(v)>500)
ind={(k if k.endswith(".NS") else k+".NS"):(v.get("industry") if isinstance(v,dict) else v) for k,v in mp.items()}
P=mh.load("1d",list(ind),"2016-01-01","2026-12-21");P=P[P.c>0].drop_duplicates(["sym","ts"])
f=lambda c:P.pivot(index="ts",columns="sym",values=c)
C=f("c");R=(f("adj")/C);ok=C.notna().sum(axis=1)>200;ix=C.index[ok]
A={k:(f(k)*R).loc[ix].astype("float32") for k in "ohlc"};TO=(C*f("v")).loc[ix].rolling(20,min_periods=15).median()
c=A["c"];liq=(TO>5e7)&(C.loc[ix]>20)
pc=c.shift();tr=np.fmax(A["h"]-A["l"],np.fmax((A["h"]-pc).abs(),(A["l"]-pc).abs()));atr=tr.rolling(14,min_periods=14).mean()
r6=(c.shift(1)/c.shift(127)-1).where(liq);rk=r6.rank(axis=1,pct=True)
I=pd.Series({s:ind[s] for s in c.columns});G={g:list(x.index) for g,x in I.groupby(I) if len(x)>=5}
gm=pd.DataFrame({g:r6[m].median(axis=1).where(r6[m].notna().sum(axis=1)>=5) for g,m in G.items()});gr=gm.rank(axis=1,pct=True)
def expand(x): return pd.DataFrame({s:x[g] for g,m in G.items() for s in m}).reindex(columns=c.columns)
grs=expand(gr);wr=pd.DataFrame(np.nan,index=ix,columns=c.columns);wb=wr.copy();st=wr.copy();wk=wr.copy()
for g,m in G.items():
    wr[m]=r6[m].rank(axis=1,ascending=False);wb[m]=r6[m].rank(axis=1)
    a=(rk[m]>=.8);st[m]=np.maximum(np.asarray(a.sum(axis=1))[:,None]-a.values,0);b=(rk[m]<=.2);wk[m]=np.maximum(np.asarray(b.sum(axis=1))[:,None]-b.values,0)
week=pd.Series(np.arange(len(ix))%5==0,index=ix)
hi=c>A["h"].rolling(50).max().shift();lo=c<A["l"].rolling(50).min().shift();hi&=~hi.shift(fill_value=False);lo&=~lo.shift(fill_value=False)
print(f"{len(c.columns)} symbols {len(G)} groups; data {ix[0].date()}..{ix[-1].date()} {time.time()-T0:.0f}s")
SG={}
for tn,tg in(("wk",None),("brk",hi)):
    w=(lambda x:x[week.values].reindex(ix,fill_value=False)) if tg is None else (lambda x:x&tg)
    for q in(.9,.8):
        SG[f"{tn}_topgrp{q}_lead3","L"]=w((grs>=q)&(wr<=3)&(st>=1)&(rk>=.8))
        SG[f"{tn}_topgrp{q}_laggard3","L"]=w((grs>=q)&(wb<=3)&(rk<.8))
    SG[f"{tn}_ctl_strong_any","L"]=w(rk>=.95);SG[f"{tn}_strong_weakgrp","L"]=w((rk>=.8)&(grs<.5))
    SG[f"{tn}_lead3_midgrp","L"]=w((wr<=3)&(rk>=.8)&(grs<.8)&(grs>=.5))
for tn,tg in(("wk",None),("brk",lo)):
    w=(lambda x:x[week.values].reindex(ix,fill_value=False)) if tg is None else (lambda x:x&tg)
    for q in(.1,.2): SG[f"{tn}_botgrp{q}_weak3","S"]=w((grs<=q)&(wb<=3)&(wk>=1)&(rk<=.2))
    SG[f"{tn}_ctl_weak_any","S"]=w(rk<=.05);SG[f"{tn}_weak_stronggrp","S"]=w((rk<=.2)&(grs>.5))
H=60;V={k:A[k].values for k in "ohlc"};AT=atr.values
def paths(sig,dr):
    i,j=np.nonzero(sig.values);q=(i+H+1<len(ix))&(i>130);i,j=i[q],j[q]
    X=i[:,None]+1+np.arange(H);O,Hi,L,Cl=(V[k][X,j[:,None]] for k in "ohlc");e=O[:,0];a=AT[i,j]
    g=(e>0)&(a>0)&np.isfinite(Cl).all(1)&np.isfinite(O).all(1)&(np.abs(Cl/e[:,None]-1)<3).all(1);e=e[:,None]
    return [x[g] for x in(dr*(O/e-1),dr*((Hi if dr>0 else L)/e-1),dr*((L if dr>0 else Hi)/e-1),dr*(Cl/e-1),a/e[:,0])]+[ix.values[i][g],j[g]]
def sim(pt,k,ex,hold):
    O,B,W,Cl,a=pt[:5];n=len(a);Rr=k*a;st=-Rr.copy();res=np.full(n,np.nan);best=np.zeros(n);d=np.full(n,hold);tg={"1R":1,"1.5R":1.5,"2R":2,"3R":3}.get(ex)
    for t in range(hold):
        h=np.isnan(res)&(W[:,t]<=st);res[h]=np.minimum(st,O[:,t])[h];d[h]=t+1
        if tg: h=np.isnan(res)&(B[:,t]>=tg*Rr);res[h]=np.maximum(tg*Rr,O[:,t])[h];d[h]=t+1
        best=np.maximum(best,Cl[:,t])
        if ex=="trA":st=np.maximum(st,best-Rr)
        elif ex=="tr1R":st=np.where(best>=Rr,np.maximum(st,best-Rr),st)
        elif ex=="tr5":st=np.maximum(st,best-.05)
        elif ex=="tr2":st=np.maximum(st,best-.02)
        elif ex=="be.5":st=np.where(best>=.5*Rr,np.maximum(st,0),st)
        elif ex=="be1":st=np.where(best>=Rr,np.maximum(st,0),st)
    h=np.isnan(res);res[h]=Cl[h,hold-1];return res,d
def pf(x): l=-x[x<0].sum();return x[x>0].sum()/l if l>0 else np.nan
rows=[]
for (nm,sd),sig in SG.items():
    pt=paths(sig,1 if sd=="L" else -1)
    if len(pt[4])<60: print(nm,"few",len(pt[4]));continue
    ins=pt[5]<np.datetime64("2022-01-01");rec=pt[5]>=np.datetime64("2024-01-01")
    for k in(.5,1,1.5,2.5,4):
        for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
            for hd in(5,10,20,60):
                r,d=sim(pt,k,ex,hd);x=r-COST;rows.append((nm,sd,k,ex,hd,len(x),pf(x),pf(x[ins]),pf(x[~ins]),pf(x[rec]),x.mean()*100,(x>0).mean()*100,d.mean(),x.sum()/d.sum()*100))
D=pd.DataFrame(rows,columns="sig dir k exit hold n pf is22 oos rec24 avg win days rpd".split());D["mn"]=D[["is22","oos"]].min(axis=1)
o=D.groupby(["sig","dir"]).agg(med=("pf","median"),both=("mn",lambda x:(x>1).mean())).reset_index()
b=D.sort_values("mn",ascending=False).groupby(["sig","dir"]).head(1).merge(o,on=["sig","dir"]).drop(columns="mn");b.to_csv(sys.argv[1],index=False)
pd.set_option("display.width",220);print(f"{len(D)} cells {time.time()-T0:.0f}s");print(b.sort_values(["dir","med"],ascending=[True,False]).round(2).to_string(index=False))
