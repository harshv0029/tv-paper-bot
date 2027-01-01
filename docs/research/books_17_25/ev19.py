import pickle,numpy as np,pandas as pd,sys,os,time
from concurrent.futures import ProcessPoolExecutor
T0=time.time(); SY=["NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY"]
def pf(x): l=-x[x<0].sum(); return x[x>0].sum()/l if l>0 else np.nan
EX=[("expiry",None,None,0),("tm3",None,None,3),("half",None,None,-2),("p50",.5,None,0),("p50_s50",.5,.5,0),("p50_s100",.5,1,0),("p25_s50",.25,.5,0),("p100_s50",1,.5,0),("s50",None,.5,0),("s100",None,1,0),("s200",None,2,0),("p50_s100_tm3",.5,1,3),("p50_s50_half",.5,.5,-2),("trail50","tr",1,0)]
def exitpl(PA,m,base,ex):
    nm,pt,sl,tm=ex; n=len(PA); L=m.copy(); 
    if tm>0: L=np.maximum(1,m-tm)
    if tm==-2: L=np.maximum(1,(m+1)//2)
    L=np.minimum(L,PA.shape[1]-1); J=np.arange(PA.shape[1])[None,:]; live=(J>=1)&(J<=L[:,None]); hit=(J==L[:,None])
    if pt=="tr":
        pk=np.maximum.accumulate(np.nan_to_num(PA,nan=-9),1); hit|=live&(pk>=.5*base[:,None])&(PA<=pk*.5)
    elif pt is not None: hit|=live&(PA>=pt*base[:,None])
    if sl is not None: hit|=live&(PA<=-sl*base[:,None])
    k=hit.argmax(1); return PA[np.arange(n),k],k
def filt(G,i,nm):
    if nm in G["XF"]: return G["XF"][nm][i]
    iv,rv,mad,ivp,ivd,up,dn,rg=(G[k][i] for k in("ivs","rv20","mad","ivp","ivd","up","dn","rng60")); r=iv/rv; rm=iv/mad
    return {"all":np.ones(len(i),bool),"iv>mad":rm>1,"iv>1.25mad":rm>1.25,"iv>1.5mad":rm>1.5,"iv<mad":rm<1,"ivhigh":ivp>.7,"ivlow":ivp<.3,"ivhigh_falling":(ivp>.6)&(ivd<0),"ivlow_rising":(ivp<.4)&(ivd>0),
      "up":up,"down":dn,"flat":~up&~dn,"range60":rg<.08,"up_ivlow":up&(ivp<.4),"down_ivlow":dn&(ivp<.4),"up_ivhigh":up&(ivp>.6),"down_ivhigh":dn&(ivp>.6),"range_ivhigh":(rg<.10)&(ivp>.6)}[nm]
FN=["near_lo","near_hi","sto_up","sto_dn","dip5","pop5","all","iv>mad","iv>1.25mad","iv>1.5mad","iv<mad","ivhigh","ivlow","ivhigh_falling","ivlow_rising","up","down","flat","range60","up_ivlow","down_ivlow","up_ivhigh","down_ivhigh","range_ivhigh"]
def one(sy):
    G=pickle.load(open(f"/dev/shm/b2/{sy}.pkl","rb")); yr=np.array([d[:4] for d in G["days"]]).astype(int); res=[]
    for nm,R,PA in G["out"]:
        i=R.i.values; t=R.t.values; m=R.m.values; cost=R.cost.values; base=np.maximum(np.abs(R.prem.values),.35*R.em.values); ee=i+m; F={f:filt(G,i,f) for f in FN}
        for sg in ((1,-1) if nm in G["both"] else (1,)):
            P=PA*sg
            for ex in EX:
                v,k=exitpl(P,m,base,ex); x=v-cost
                for tt in (4,15,30,45,60,90):
                    a=t==tt
                    if a.sum()<60: continue
                    for f in FN:
                        q=a&F[f]; 
                        if q.sum()<40: continue
                        y=x[q]; g=pd.Series(y).groupby(ee[q]).mean(); 
                        if len(g)<12: continue
                        o=yr[i[q]]>=2024
                        res.append((sy,nm,"L" if sg>0 else "S",tt,f,ex[0],len(y),len(g),pf(y),pf(y[~o]),pf(y[o]),pf(g.values),pf(g.sort_values().values[:-3]),(y>0).mean(),100*y.mean(),100*y.min(),k[q].mean(),g.mean()/g.std()*len(g)**.5,y[y>0].sum(),-y[y<0].sum()))
    return res
if __name__=="__main__":
    syms=[s for s in SY if os.path.exists(f"/dev/shm/b2/{s}.pkl")]
    with ProcessPoolExecutor(4) as e: res=sum(e.map(one,syms),[])
    o=pd.DataFrame(res,columns="sym st side dte filt ex n exps pf is oos pfe m3 win avg worst hold t gw gl".split()); o.to_pickle("/dev/shm/b2/ev19.pkl"); print(len(o),"cells",f"{time.time()-T0:.0f}s","share>1",round((o.pf>1).mean(),3))
