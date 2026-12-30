"""Freefall-day shorts (user 2026-12-30). 1-hour candles Jan-2024 to Dec-2026, the bot's 250 real-money stocks + index candles.
At each hourly close t the fall is known: share of stocks under yesterday's close, NIFTY against yesterday's close and today's open.
First time a day the trigger is true: short at the next candle's open, stop k x daily ATR, out at 14:15 or 15:15 the same day.
Costs: stocks 0.10%, index futures 0.05%, puts priced by Black-Scholes at India VIX (5 days to expiry), 1.3% round trip."""
import os,sys,json; OUT=sys.argv[1] if len(sys.argv)>1 else "/dev/null"; sys.argv=["x",os.environ["SYMS"],"/dev/null","1d"]
exec(open(os.environ["REPO"]+"/docs/research/share_breadth_b2266_20261230.py").read().split('if __name__=="__main__":')[0])
from math import erf
TFX=os.environ.get("TFX","1h"); cols=list(c.columns); P=panel(TFX); I0=U; U=["^NSEI","^NSEBANK","^INDIAVIX"]; X=panel(TFX); U=I0
idx=P["c"].index; dn=idx.normalize(); mins=idx.hour*60+idx.minute; days=dn.unique(); dday=pd.DatetimeIndex(cal.normalize())
P={k:x.reindex(columns=cols).values for k,x in P.items()}; X={k:x.reindex(idx).ffill() for k,x in X.items()}
print(TFX,len(days),days[0].date(),days[-1].date(),list(X["c"].columns)); step={"1h":60,"15m":15,"5m":5}[TFX]
res={}
def add(key,day,x): res.setdefault(key,[]).append((day,x))
trs=[("b70",lambda b,n,no:b>=.7),("b80",lambda b,n,no:b>=.8),("b90",lambda b,n,no:b>=.9),("n0.5",lambda b,n,no:n<=-.005),("n0.75",lambda b,n,no:n<=-.0075),("n1",lambda b,n,no:n<=-.01),("b80n0.75",lambda b,n,no:b>=.8 and n<=-.0075),("b80no0.5",lambda b,n,no:b>=.8 and no<=-.005),("b80no0.75",lambda b,n,no:b>=.8 and no<=-.0075),("b90no1",lambda b,n,no:b>=.9 and no<=-.01),("any",lambda b,n,no:True)]
KS=(.25,.5,1,1.5,2.5)
def N_(x): return .5*(1+erf(x/2**.5))
def put(s,k,t,v): d=(np.log(s/k)+.5*v*v*t)/(v*t**.5); return k*N_(-(d-v*t**.5))-s*N_(-d)
prev=None; NC=X["c"].values
for dd in days:
    w=np.flatnonzero(dn==dd); q=dday.searchsorted(dd)-1
    if prev is None or len(w)<.8*375/step or q<20 : prev=w[-1]; continue
    pc_=P["c"][prev]; pl_=np.nanmin(P["l"][[prev]],axis=0); npc=NC[prev]; atrp=Aa[q]/Ca[q]; prev=w[-1]
    fired=set()
    for z,i in enumerate(w[:-1]):
        end=mins[i]+step
        if end>13*60+20: break
        cc=P["c"][i]; mv=cc/pc_-1; ok=np.isfinite(mv)&np.isfinite(atrp)&(np.abs(mv)<.35)&np.isfinite(P["o"][i+1])
        if ok.sum()<60: continue
        b=(mv[ok]<0).mean(); n=NC[i,0]/npc[0]-1; no=NC[i,0]/X["o"].values[w[0],0]-1; so=cc/P["o"][w[0]]-1
        if not np.isfinite(n): continue
        for nm,f in trs:
            if (nm in fired) or not f(b,n,no): continue
            fired.add(nm); tb="early" if end<=10*60+20 else "late"
            for xn,xm in(("1415",14*60+15),("1515",15*60+15)):
                ww=[j for j in w if j>i and mins[j]+step<=xm]
                if not ww: continue
                Hh=P["h"][ww]; Oo=P["o"][ww]; Cl=P["c"][ww[-1]]
                rk=np.flatnonzero(ok&np.isfinite(Cl)); 
                if len(rk)<60: continue
                a1=rk[np.argsort(mv[rk])]; a2=rk[np.argsort(so[rk])]; a3=rk[np.argsort((mv/atrp)[rk])]
                S_={"weak5":a1[:5],"weak10":a1[:10],"weakopen5":a2[:5],"weakatr5":a3[:5],"strong5":a1[-5:],"all":rk}
                for sn,js in S_.items():
                    e=Oo[0,js]
                    for k in KS:
                        st=e*(1+k*atrp[js]); hit=Hh[:,js]>=st; h_=hit.any(0); f_=hit.argmax(0); px=np.where(h_,np.fmax(st,Oo[f_,js]),Cl[js]); r_=1-px/e-.001
                        for v in r_[np.isfinite(r_)]: add(("stock",nm,sn,xn,k),dd,v); 
                for m,iname in enumerate(X["c"].columns[:2]):
                    io,ih,ic=(X[u].values[ww,m] for u in "ohc"); e=io[0]; ia=.009
                    if not e>0: continue
                    vix=NC[i,2]/100 if NC.shape[1]>2 and NC[i,2]>5 else .14
                    for k in KS:
                        st=e*(1+k*ia); hh=np.flatnonzero(ih>=st); px=max(st,io[hh[0]]) if len(hh) else ic[-1]
                        add(("fut",nm,iname,xn,k),dd,1-px/e-.0005); p0=put(e,e,5/252,vix); p1=put(px,e,4.4/252,vix); add(("put",nm,iname,xn,k),dd,p1/p0-1-.013)
rows=[]
for k,v in res.items():
    v2=pd.DataFrame(v,columns=["d","x"]); g=v2.groupby("d").x.mean(); best=g.nlargest(3).index; y=v2.d.dt.year
    rows.append((TFX,)+k+(len(v2),len(g),pf(v2.x.values),pf(v2[~v2.d.isin(best)].x.values),*[pf(v2[y==u].x.values) if (y==u).sum()>4 else np.nan for u in(2024,2025,2026)],100*v2.x.mean(),100*(g>0).mean()))
R_=pd.DataFrame(rows,columns="tf kind trig pick exit k n days pf pf_wo3 y24 y25 y26 avg winday".split()).round(2); R_.to_csv(OUT,index=False)
pd.set_option("display.width",200); 
for kd in("stock","fut","put"):
    z=R_[(R_.kind==kd)&(R_.days>=(20 if TFX=="1h" else 5))]; print(kd,len(z),"cells, above 1:",(z.pf>1).sum()); print(z.sort_values("pf_wo3",ascending=False).head(12).to_string(index=False))
print(R_[(R_.exit=="1515")&(R_.k==1)&(R_.pick.isin(["weak5","all","^NSEI"]))&(R_.kind!="put")].sort_values(["kind","pick","trig"]).to_string(index=False)); print(f"{time.time()-T0:.0f}s")
