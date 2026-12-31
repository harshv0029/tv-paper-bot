"""B-2266: does the edge survive an entry after the opening print? 1h bars from 2024 (09:15 vs 10:15), 5m/15m where stored (09:15, 09:20, 09:30)."""
import os,sys,json; sys.argv=["x",os.environ["SYMS"],"/dev/null","1d"]
exec(open(os.environ["REPO"]+"/docs/research/share_breadth_b2266_20261230.py").read().split('if __name__=="__main__":')[0])
print("days",cal[-1].date())
ev={k:np.flatnonzero(EV[k]) for k in("down70x2","up90","any")}
mk={"down70x2":pick("down70x2",5),"dn20":pick("down70x2",20),"up90":pick("up90",20)}
cols=list(c.columns); dn=pd.DatetimeIndex(cal.normalize())
for tf,offs in(("1h",(0,1,2)),("15m",(0,1,2,4)),("5m",(0,1,2,3,6,12))):
    P=panel(tf); po,ph,pl,pc=(P[k].reindex(columns=cols) for k in "ohlc"); pd_=P["c"].index.normalize(); have=set(pd_.unique())
    for nm,m in mk.items():
        sd=nm!="up90"; ii,jj=np.nonzero(m); out={}
        for i,j in zip(ii,jj):
            if i+1>=T or dn[i+1] not in have: continue
            w=np.flatnonzero(pd_==dn[i+1]); a=Aa[i,j]/Ca[i,j]
            for q in offs:
                if q>=len(w): continue
                e=po.values[w[q],j]
                if not e>0: continue
                lows=pl.values[w[q:],j]; op=po.values[w[q:],j]; st=e*(1-2.5*a); hit=np.flatnonzero(lows<=st)
                if sd: g=(min(st,op[hit[0]])/e-1) if len(hit) else pc.values[w[-1],j]/e-1; x=g-.001
                else:
                    if i+10>=T: continue
                    # intraday price scaled to the adjusted daily series through that day's open
                    f=Oa[i+1,j]/po.values[w[0],j]; E_=e*f; st=E_*(1-2.5*a); g=None
                    if len(hit): g=min(st,op[hit[0]]*f)/E_-1
                    for k in range(i+2,i+11):
                        if g is None and La[k,j]<=st: g=min(st,Oa[k,j])/E_-1
                    if g is None: g=Ca[i+10,j]/E_-1
                    x=g-.008
                if np.isfinite(x): out.setdefault(q,[]).append((i,x))
        for q,v in out.items():
            v=np.array(v); print(tf,nm,"bar",q,"n",len(v),"days",len(np.unique(v[:,0])),"PF",round(pf(v[:,1]),2),"avg%",round(100*v[:,1].mean(),2))
