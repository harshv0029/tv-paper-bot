import pandas as pd,numpy as np,glob
from multiprocessing import Pool
from sim import load,pick
def rd(p):
    o=[]
    for d in pd.read_csv(p,usecols=['date','sym','typ','exp','strike','cp','o','h','vol'],chunksize=400000,low_memory=False): o.append(d[(d.typ=='IDO')&d['sym'].isin(['NIFTY','SENSEX'])&(d.vol>0)])
    return pd.concat(o)
def one(s):
    D=load(s);di=D[2];ex=D[5];out=[]
    from sim import mark
    for i,e in enumerate(ex):
        t1=di[e]
        if i==0 or not 3<=t1-di[ex[i-1]]<=6: continue
        for n in(5,4,3,2):
            for cp in('CE','PE'):
                t0=t1-n;c=pick(D,cp,e,t0,.001*D[3][t0])
                if not c or abs(np.log(c[1]/(.001*D[3][t0])))>.4: continue
                k=(s,e,c[0][2],cp)
                for x,tr in((2,'fixed'),(2,'dist'),(2,'half'),(2,'be')):
                    lim=c[1]*(1+x);why='end';best=c[1]
                    for t in range(t0+1,t1+1):
                        q=H.get((D[1][t],)+k)
                        if q and q[1]>=lim: px=max(lim,q[0]) if q[0]>0 else lim;px*=1.05;why='stop';break
                        px=mark(D,c[0],t);best=min(best,px)
                        if tr=='dist': lim=min(lim,best+2*c[1])
                        elif tr=='half': lim=min(lim,max(3*best,best+c[1]))
                        elif tr=='be' and best<=.5*c[1]: lim=min(lim,1.5*c[1])
                    out.append((s,cp,n,tr,D[1][t0],(c[1]-px)/D[3][t0]*100,(c[1]+(px if why=='stop' else 0))/D[3][t0]*100,why))
    return out
if __name__=='__main__':
    with Pool(4) as P: h=pd.concat(P.map(rd,sorted(glob.glob('data/fno*.gz')),1))
    H={(a,b,c,float(d),e):(f,g) for a,b,c,d,e,f,g in zip(h.date,h['sym'],h.exp,h.strike,h['cp'],h.o,h.h)}
    with Pool(2) as P: L=[x for r in P.map(one,['NIFTY','SENSEX']) for x in r]
    d=pd.DataFrame(L,columns='s cp n x d0 pnl turn why'.split());d['net']=d.pnl-.008*d.turn;d['yr']=d.d0.str[:4].astype(int);d.to_pickle('intr.pkl');pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9);rng=np.random.default_rng(1)
    for (s,cp,n,x),g in d.groupby(['s','cp','n','x']):
        v=g.net.values;q=[pf(rng.choice(v,len(v))) for _ in range(500)]
        print(s,cp,'n',n,'stop',x,'|',len(v),'PF %.2f [%.2f-%.2f] 21-23 %.2f 24-26 %.2f stopped %d%% win %d%% worst %.2f%%'%(pf(v),*np.quantile(q,[.025,.975]),pf(v[g.yr<=2023]),pf(v[g.yr>=2024]),100*(g.why=='stop').mean(),100*(v>0).mean(),v.min()))
