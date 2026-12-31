"""B-2269: the same-day NIFTY + VIX rules entered at 09:15 / 10:15 / 11:15 on 1h candles (2024-2026), out 14:15 / 15:15; and at 09:15 / 09:20 / 09:30 on 5m."""
import os,sys,json
src=open(os.environ["VIX"]).read().split("R_=[]; T_=len(n)")[0]; exec(src)
cols=list(c.columns); pos=pd.DatetimeIndex(c.index.normalize()); r_=c.pct_change(fill_method=None).values
def wo(d,x): z=pd.Series(x).groupby(list(d)).mean(); return pf(np.array(x)[~np.isin(d,z.nlargest(3).index.values)])
for tf,offs in(("1h",(0,1,2)),("5m",(0,1,3))):
    P=panel(tf); I0=U; U=["^NSEI","^NSEBANK"]; X=panel(tf); U=I0; ix_=P["c"].index; dn=ix_.normalize(); mins=np.array(ix_.hour*60+ix_.minute); Pv={k:x.reindex(columns=cols).values for k,x in P.items()}; Xv={k:x.reindex(ix_).ffill().values for k,x in X.items()}; W={d:np.flatnonzero(dn==d) for d in dn.unique()}; step=60 if tf=="1h" else 5
    for sg,sn in(("nifty up, vix up","weak5"),("nifty up, vix up","strong5"),("nifty up, vix up","all"),("20d high, vix falling 5d","weak5"),("vix spike 10%","strong5"),("vix up 3 days, nifty up 3 days","IDX"),("any day","weak5"),("any day","all")):
        for off in offs:
            for out in(885,915):
                xs=[];ds=[]; xb=[]
                for d0 in n.index[SG[sg].values]:
                    q=pos.searchsorted(d0); 
                    if q+1>=T or pos[q]!=d0 or pos[q+1] not in W: continue
                    w=W[pos[q+1]]; ww=[z for z in w[off:] if mins[z]+step<=(out if tf=="5m" else (855 if out==885 else 915))]
                    if len(ww)<2: continue
                    if sn=="IDX":
                        for m in(0,1):
                            e=Xv["o"][ww[0],m]; hh=[z for z in ww if Xv["h"][z,m]>=e*1.02]; px=e*1.02 if hh else Xv["c"][ww[-1],m]; (xs if m==0 else xb).append(1-px/e-.0005)
                        ds.append(d0); continue
                    z=r_[q]; ok=np.flatnonzero(np.isfinite(z)&(np.abs(z)<.35)&(Aa[q]>0)&np.isfinite(Pv["o"][ww[0]])&np.isfinite(Pv["c"][ww[-1]])); js=ok[np.argsort(z[ok])]; js=js[:5] if sn=="weak5" else js[-5:] if sn=="strong5" else js
                    if len(js)<5: continue
                    e=Pv["o"][ww[0],js]; st=e*(1+np.minimum(1.5*Aa[q,js]/Ca[q,js],.05)); H=Pv["h"][ww][:,js]; hit=H>=st; O_=Pv["o"][ww][:,js]; px=np.where(hit.any(0),np.fmax(st,O_[hit.argmax(0),np.arange(len(js))]),Pv["c"][ww[-1],js]); x=1-px/e-.001; xs+=list(x); ds+=[d0]*len(x)
                if len(xs)>9: print(tf,"SELL",sg,sn,"entry bar",off,"out","%d:%02d"%divmod(out if tf=="5m" else (855 if out==885 else 915),60),"n",len(xs),"days",len(set(ds)),"PF",round(pf(np.array(xs)),2),"wo3",round(wo(np.array(ds),xs),2),("BANKNIFTY %.2f"%pf(np.array(xb)) if xb else ""))
