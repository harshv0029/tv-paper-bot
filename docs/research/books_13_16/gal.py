"""Gallacher (book 16): sell the at-the-money straddle, hold to expiry; when the index closes beyond strike +/- m x premium, take a future in that
direction, drop it when the index closes back across the strike. Also his choices: implied volatility above the market's (MAD), falling, high."""
import pickle,numpy as np,pandas as pd; from ev import pf,filt,FN
rows=[]
for sy in("NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY"):
    G=pickle.load(open(f"/dev/shm/bk/{sy}.pkl","rb")); yr=np.array([d[:4] for d in G["days"]]).astype(int); sp=G["spot"]; O={n:(R,PA) for n,R,PA in G["out"]}
    for st in("straddle","strangle0.5"):
        R,PA=O[st]; i=R.i.values;t=R.t.values;m=np.minimum(R.m.values,PA.shape[1]-1);cost=R.cost.values;em=R.em.values
        for mult in(None,.5,.75,1,1.25,1.5,2):
            h=np.zeros(len(R)); nh=np.zeros(len(R)); wst=np.zeros(len(R))
            for z in range(len(R)):
                a=sp[i[z]:i[z]+m[z]+1]; K=a[0]; u=K*(1+(mult or 99)*em[z]); d=K*(1-(mult or 99)*em[z]); pos=0; pl=0
                for q in range(1,len(a)):
                    pl+=pos*(a[q]-a[q-1])/K
                    if pos>0 and a[q]<K or pos<0 and a[q]>K: pos=0
                    if pos==0 and q<len(a)-1:
                        if a[q]>u: pos=1;nh[z]+=1
                        elif a[q]<d: pos=-1;nh[z]+=1
                h[z]=pl
            x=-PA[np.arange(len(R)),m]-cost+h-.0005*nh; ee=i+m
            for tt in(4,15,30,45,60,90):
                for f in FN:
                    a=(t==tt)&filt(G,i,f)
                    if a.sum()<60: continue
                    y=x[a]; g=pd.Series(y).groupby(ee[a]).mean(); o=yr[i[a]]>=2024
                    rows.append((sy,st,mult or 0,tt,f,len(y),len(g),pf(y),pf(y[~o]),pf(y[o]),pf(g.sort_values().values[:-3]),(y>0).mean(),100*y.mean(),100*y.min(),y[y>0].sum(),-y[y<0].sum(),nh[a].mean()))
o=pd.DataFrame(rows,columns="sym st mult dte filt n exps pf is oos m3 win avg worst gw gl hedges".split()); o.to_csv("gal.csv",index=False)
g=o.groupby(["st","mult","dte","filt"]); P=g.agg(n=("n","sum"),exps=("exps","sum"),gw=("gw","sum"),gl=("gl","sum"),minpf=("pf","min"),mis=("is","min"),moos=("oos","min"),worst=("worst","min"),syms=("sym","nunique"),hedges=("hedges","mean"),win=("win","mean")).reset_index(); P["pf"]=P.gw/P.gl
print(P[P.filt=="all"].pivot_table(index=["st","mult"],columns="dte",values="pf").round(2).to_string()); print(P[P.filt=="iv>1.5mad"].pivot_table(index=["st","mult"],columns="dte",values="pf").round(2).to_string()); 
print(P[(P.syms>=3)&(P.minpf>1)].sort_values("pf",ascending=False).head(22).round(2).drop(columns=["gw","gl"]).to_string(index=False))
