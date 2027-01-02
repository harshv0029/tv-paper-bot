import pickle,pandas as pd,numpy as np,re
MS,W,TR,names,cal=pickle.load(open("/dev/shm/b5/MS.pkl","rb")); q=pd.read_pickle("/dev/shm/b5/pool.pkl"); print(len(q),"cells; rules with a passing cell",q.groupby(["tf","rule","dr"]).ngroups, "of",len(MS))
q["beat"]=(q.pf>q.ctl)&(q.t>1); q["sc"]=q[["pf","one","no5"]].min(axis=1)
b=q.sort_values(["beat","sc"],ascending=False).groupby(["tf","rule","dr"]).head(1).sort_values(["beat","sc"],ascending=False)
kept=[]; sets=[(k,np.flatnonzero(m)) for k,m in W.items()]; n0=len(sets); drop=0
for t in b.itertuples():
    m=np.flatnonzero(MS[t.tf,t.rule,t.dr]&TR[t.trend]); dup=None
    for nm,s in sets:
        o=len(np.intersect1d(m,s,assume_unique=True))
        if o>.5*min(len(m),len(s)) and (o>.35*max(len(m),len(s)) or o>.8*len(m)): dup=nm;break
    if dup: drop+=1; continue
    sets.append((f"{t.tf}:{t.rule}:{t.dr}",m)); kept.append(t)
k=pd.DataFrame(kept); k["perday"]=k.n/np.where(k.tf.str.startswith("4h"),725,1400); k["open"]=k.perday*k.hold*.8; k.to_pickle("/dev/shm/b5/kept.pkl"); print("kept",len(k),"dropped as the same trades",drop); print(k.groupby(["tf","dr","beat"]).agg(n=("n","size"),perday=("perday","sum"),open=("open","sum")).round(0)); pd.set_option("display.width",200)
print(k[k.beat].drop(columns=["Index","sc","beat"]).round(2).to_string(index=False))
