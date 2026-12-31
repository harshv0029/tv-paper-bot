"""B-2268 (user 2026-12-30): days on which NIFTY makes a higher high. 1h candles Jan-2024 to Dec-2026 (15m / 5m where stored), 250 stocks, NIFTY,
BANKNIFTY. Trigger known at a candle's close; trade at the next open, both directions. Same day (out 15:15) or index held 1-3 days.
Costs 0.10% stocks, 0.05% index futures, options 1.3% on a Black-Scholes premium at India VIX. Stops: k x daily ATR, stocks at most 5%.
Needs STORE_BARS, SYMS, REPO; TFX = 1h | 15m | 5m; OUT = csv."""
import os,sys,json; sys.argv=["x",os.environ["SYMS"],"/dev/null","1d"]
exec(open(os.environ["REPO"]+"/docs/research/share_breadth_b2266_20261230.py").read().split('if __name__=="__main__":')[0])
from math import erf
TFX=os.environ.get("TFX","1h"); step={"1h":60,"15m":15,"5m":5}[TFX]; cols=list(c.columns); P=panel(TFX); I0=U; U=["^NSEI","^NSEBANK","^INDIAVIX"]; X=panel(TFX); U=I0
idx=P["c"].index; dn=idx.normalize(); mins=np.array(idx.hour*60+idx.minute); days=list(dn.unique()); dday=pd.DatetimeIndex(cal.normalize())
P={k:x.reindex(columns=cols).values for k,x in P.items()}; X={k:x.reindex(idx).ffill().values for k,x in X.items()}; W={d:np.flatnonzero(dn==d) for d in days}
ih=np.array([np.nanmax(X["h"][W[d],0]) for d in days]); il=np.array([np.nanmin(X["l"][W[d],0]) for d in days])
res={}; add=lambda k,d,v:res.setdefault(k,[]).append((d,v)); N_=lambda x:.5*(1+erf(x/2**.5))
def bs(s,k,t,v,call):
    d=(np.log(s/k)+.5*v*v*t)/(v*t**.5); return s*N_(d)-k*N_(d-v*t**.5) if call else k*N_(v*t**.5-d)-s*N_(-d)
TR=["hh","hh2","hh_hl","hh20","hh_b70","hh_b80","up0.5","up0.75","up1","b80","b90","any"]
for a,dd in enumerate(days):
    if a<21 or len(W[dd])<.8*375/step: continue
    w=W[dd]; pv=W[days[a-1]][-1]; q=dday.searchsorted(dd)-1; at=Aa[q]/Ca[q]; npc=X["c"][pv,0]; fired=set(); hi=-1e9
    for i in w[:-1]:
        if mins[i]+step>800: break
        cc=P["c"][i]; mv=cc/P["c"][pv]-1; ok=np.isfinite(mv)&np.isfinite(at)&(np.abs(mv)<.35)&np.isfinite(P["o"][i+1])
        if ok.sum()<100: continue
        u=(mv[ok]>0).mean(); n=X["c"][i,0]/npc-1; x=X["c"][i,0]; hh=x>ih[a-1]; lo=np.nanmin(X["l"][w[0]:i+1,0])
        T_={"hh":hh,"hh2":hh and ih[a-1]>ih[a-2],"hh_hl":hh and lo>il[a-1],"hh20":x>ih[a-20:a].max(),"hh_b70":hh and u>=.7,"hh_b80":hh and u>=.8,"up0.5":n>=.005,"up0.75":n>=.0075,"up1":n>=.01,"b80":u>=.8,"b90":u>=.9,"any":True}
        for nm in TR:
            if nm in fired or not T_[nm]: continue
            fired.add(nm); ww=[z for z in w if z>i and mins[z]+step<=915]
            if not ww: continue
            H,L,O,C=P["h"][ww],P["l"][ww],P["o"][ww],P["c"][ww[-1]]; rk=np.flatnonzero(ok&np.isfinite(C)); rk=rk[np.argsort(mv[rk])]
            near=(cc/(np.where(np.isfinite(HI.values[q]),Ca[q]/HI.values[q],np.nan)*np.nan_to_num(P["c"][pv]/Ca[q],nan=1))); 
            for sn,js in{"strong5":rk[-5:],"weak5":rk[:5],"all":rk}.items():
                e=O[0,js]
                for sd,g in(("buy",1),("short",-1)):
                    for k in(.5,1,1.5,2.5):
                        R0=np.minimum(k*at[js],.05); st=e*(1-g*R0); hit=(L[:,js]<=st) if g>0 else (H[:,js]>=st); f=hit.argmax(0)
                        fill=np.fmin(st,O[f,js]) if g>0 else np.fmax(st,O[f,js]); r_=g*(np.where(hit.any(0),fill,C[js])/e-1)-.001
                        for v in r_[np.isfinite(r_)]: add(("stock "+sd,nm,sn,"0d",k),dd,v)
            for m,iname in((0,"NIFTY"),(1,"BANKNIFTY")):
                e=X["o"][i+1,m]; vix=X["c"][i,2]/100 if X["c"][i,2]>5 else .14
                for hd in((0,1,2,3) if TFX=="1h" else (0,)):
                    if a+hd>=len(days): continue
                    rg=range(i+1,(ww[-1] if hd==0 else W[days[a+hd]][-1])+1)
                    for sd,g in(("buy",1),("short",-1)):
                        for k in(.5,1,2):
                            st=e*(1-g*k*.009); px=None
                            for z in rg:
                                if (X["l"][z,m]<=st if g>0 else X["h"][z,m]>=st): px=min(st,X["o"][z,m]) if g>0 else max(st,X["o"][z,m]); break
                            if px is None: px=X["c"][rg[-1],m]
                            add(("future "+sd,nm,iname,f"{hd}d",k),dd,g*(px/e-1)-.0005)
                            if hd==0: add(("option "+("call" if g>0 else "put"),nm,iname,"0d",k),dd,bs(px,e,4.4/252,vix,g>0)/bs(e,e,5/252,vix,g>0)-1-.013)
R_=[]
for k,v in res.items():
    v=pd.DataFrame(v,columns=["d","x"]); g=v.groupby("d").x.mean(); b=g.nlargest(3).index; y=v.d.dt.year; c0={"stock":.001,"futur":.0005,"optio":.013}[k[0][:5]]; x8=v.x+c0-.008
    R_.append((TFX,)+k+(len(v),len(g),pf(v.x.values),pf(v[~v.d.isin(b)].x.values),*[pf(v[y==z].x.values) if (y==z).sum()>4 else np.nan for z in(2024,2025,2026)],100*v.x.mean(),pf(v.x.values+c0),100*(v.x>0).mean(),pf(x8.values),100*(x8>0).mean()))
R_=pd.DataFrame(R_,columns="tf kind trig pick hold k n days pf wo3 y24 y25 y26 avg pfgross win pf_at_0d8 win_at_0d8".split()).round(3); R_.to_csv(os.environ.get("OUT","/dev/null"),index=False); pd.set_option("display.width",220)
Z=R_[R_.days>=(30 if TFX=="1h" else 8)]; print(TFX,len(days),"days; fired on",{t:int(Z[(Z.trig==t)].days.max() if (Z.trig==t).any() else 0) for t in TR})
for kd in sorted(Z.kind.unique()):
    z=Z[Z.kind==kd]; print(kd,len(z),"cells, above 1:",(z.pf>1).sum()); print(z.sort_values("wo3",ascending=False)[["trig","pick","hold","k","n","days","pf","wo3","y24","y25","y26","avg"]].head(6 if TFX=="1h" else 2).to_string(index=False))
