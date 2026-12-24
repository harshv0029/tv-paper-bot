import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from common import *
import pickle
fut=pickle.load(open(L+"fut.pkl","rb"))
# B-2117 rule 7: flat open interest while in a trade = tighten (stop to 1 ATR under the last close) or leave
T=[]
for s,g in fut.items():
    o,h,l,c,oi=(g[k].to_numpy(float) for k in("o","h","l","c","oi")); n=len(c); bad=g.bad.to_numpy(bool)
    tr=np.maximum(h-l,np.maximum(np.abs(h-D.lag(c)),np.abs(l-D.lag(c)))); atr=D.rmean(tr,14); o5=np.abs(oi/D.lag(oi,5)-1); idx="NIFTY" in s
    for side,sig in((1,D.fresh(c>D.lag(D.rmax(h,20)))),(-1,D.fresh(c<D.lag(D.rmin(l,20))))):
        busy=-1
        for i in np.flatnonzero(sig):
            if i<=busy or i+2>=n or not atr[i]>0: continue
            r={}
            for mode in("plain","tight3","leave3","tight5","leave5"):
                e=o[i+1]; stop=e-side*2.5*atr[i]; th=.03 if mode.endswith("3") else .05; out=None
                for j in range(i+1,min(n,i+31)):
                    if (l[j]<=stop if side==1 else h[j]>=stop): out=(min(stop,o[j]) if side==1 else max(stop,o[j]),j); break
                    if j>=i+5 and mode!="plain" and o5[j]<th:
                        if mode.startswith("leave") and j+1<n: out=(o[j+1],j+1); break
                        stop=max(stop,c[j]-atr[i]) if side==1 else min(stop,c[j]+atr[i])
                if out is None: j=min(n-1,i+30); out=(c[j],j)
                r[mode]=(100*side*(out[0]/e-1),out[1]-i)
            busy=i+1+r["plain"][1]
            if bad[i:busy+1].any(): continue
            T.append((idx,side,g.date[i],*[r[m][0] for m in("plain","tight3","leave3","tight5","leave5")],*[r[m][1] for m in("plain","tight3","leave3","tight5","leave5")]))
M=["plain","tight3","leave3","tight5","leave5"]; T=pd.DataFrame(T,columns=["idx","side","d"]+M+["h"+m for m in M])
for (ix,sd),g in T.groupby(["idx","side"]): print("B-2117","index" if ix else "stock","long" if sd==1 else "short",len(g),{m:(pf(g[m]-.35),pf(g[m][g.d>="2024"]-.35),round((g[m]-.35).sum()/g["h"+m].sum(),4)) for m in M})
# B-2157: stop and target from simulated pull-back paths, ltcm_relval converge (daily, bot's own stocks)
d=load("d","1d"); 
R=json.load(open("docs/sector_map.json"))
d=d[d.fam.str.startswith("ltcm_relval")]; p=d.tag.str.split("__").str[4]; d["k"]=p.str.extract(r"atr(\d+d\d+)")[0].str.replace("d",".").astype(float); d["ex"]=p.str.extract(r"exit([^_]+)")[0]; d["z"]=p.str.extract(r"_(z[^_]+)$")[0]; print(d.ex.unique(),d.k.unique(),d.z.unique(),len(d))
syms=sorted(d.sym.unique()); q=mh.load("1d",syms,"2016-01-01"); C=q.pivot(index="ts",columns="sym",values="c").sort_index(); ix=mh.load("idx1d",["^NSEI"]).set_index("ts").c.reindex(C.index).ffill()
rel=np.log(C).sub(np.log(ix),axis=0); dev=rel-rel.rolling(60).mean(); vol=C.pct_change(fill_method=None).rolling(60).std()
u=d.drop_duplicates(["z","sym","ts"])[["z","sym","ts"]]
rng=np.random.default_rng(7)
for z,g in u.groupby("z"):
    tr=g[g.ts<"2022-01-01"]; x0=[];pp=[]
    # path of the relative price after the signal, training years only, in units of the stock's daily volatility
    P=[]
    for s,t in zip(tr.sym,tr.ts):
        i=C.index.get_loc(t); a=(C[s].iloc[i+1:i+22]/C[s].iloc[i+1]-1).to_numpy(); v=vol[s].iloc[i]
        if len(a)==21 and np.isfinite(a).all() and v>0: P.append(a/v)
    P=np.array(P); st=np.diff(P,axis=1); lv=P[:,:-1]
    # OU: step = -speed*(level - target) + noise; fitted over all paths
    A=np.c_[np.ones(lv.size),lv.ravel()]; b=np.linalg.lstsq(A,st.ravel(),rcond=None)[0]; sd=(st.ravel()-A@b).std(); print("B-2157",z,"paths",len(P),"drift",b[0].round(3),"speed",-b[1].round(3),"half-life",round(np.log(2)/max(1e-6,-np.log(1+b[1])),1) if b[1]<0 else "none","noise",sd.round(2))
    sim=np.zeros((20000,21)); 
    for j in range(20): sim[:,j+1]=sim[:,j]+b[0]+b[1]*sim[:,j]+rng.normal(0,sd,20000)
    v0=.022; atrv=1.35; best=[]
    for k in(.5,1,1.5,2.5,4):
        for tg,m in(("fixed",None),("tgt1r",1),("tgt1d5r",1.5),("tgt2r",2),("tgt3r",3)):
            S=-k*atrv; hs=(sim[:,1:]<=S); ht=(sim[:,1:]>=(m*k*atrv if m else 1e9)); fs=np.where(hs.any(1),hs.argmax(1),99); ft=np.where(ht.any(1),ht.argmax(1),99)
            y=np.where((fs<=ft)&(fs<99),S,np.where(ft<99,(m or 0)*k*atrv,sim[:,-1]))*v0*100-.8; best.append((pf(y),k,tg))
    act={(k,e):(pf(w.net[w.ts<"2022"]),pf(w.net[w.ts>="2022"]),len(w)) for (k,e),w in d.assign(net=d.g-.8)[d.z==z].groupby(["k","ex"])}
    have=[b_ for b_ in sorted(best,reverse=True) if (b_[1],b_[2]) in act]; swept=max((v[0],kk) for kk,v in act.items() if v[2]>=50)
    if have: m=have[0]; print("   model picks",m,"real to 2021 / since 2022:",act[(m[1],m[2])]," | sweep picks",swept[1],act[swept[1]]," | median since 2022",round(np.nanmedian([v[1] for v in act.values()]),3))
