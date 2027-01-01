import pandas as pd,numpy as np
o=pd.read_pickle("/dev/shm/bk/ev.pkl"); k=["st","side","dte","filt","ex"]
g=o.groupby(k); P=g.agg(n=("n","sum"),exps=("exps","sum"),gw=("gw","sum"),gl=("gl","sum"),syms=("sym","nunique"),minpf=("pf","min"),worst=("worst","min"),hold=("hold","mean")).reset_index(); P["pf"]=P.gw/P.gl
w=o.assign(a=o.avg*o.n,w=o.win*o.n).groupby(k)[["a","w"]].sum().reset_index(); P["avg"]=w.a/P.n; P["win"]=w.w/P.n
pv=o.pivot_table(index=k,columns="sym",values="pf").reset_index(); P=P.merge(pv,on=k)
P=P.merge(o[o.sym=="NIFTY"][k+["is","oos","m3","pfe","t"]],on=k,how="left"); P.to_pickle("/dev/shm/bk/pool.pkl")
print("pooled cells",len(P),"share>1",round((P.pf>1).mean(),2))
a=P[(P.filt=="all")].groupby(["st","side"]).pf.agg(["median","max",lambda x:(x>1).mean()]).round(2); print(a.sort_values("median",ascending=False).T.to_string()[:3800])
q=P[(P.syms>=3)&(P.minpf>1.05)&(P["is"]>1.05)&(P.oos>1.05)&(P.m3>1)&(P.exps>=60)].sort_values("pf",ascending=False)
print(len(q)); print(q.groupby(["st","side","dte"]).size().sort_values(ascending=False).head(25).to_string())
print(q[["st","side","dte","filt","ex","n","exps","pf","NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY","is","oos","m3","avg","win","worst","hold"]].head(40).round(2).to_string(index=False))
