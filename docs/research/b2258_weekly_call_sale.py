"""Spoken: sell a weekly NIFTY call worth about 25 (0.1% of the index) every week, 12 lots, hold to expiry; hedge = buy the call 100 points (0.4%) higher. Daily closes 2021 to 28-Dec-2026."""
import pandas as pd,numpy as np,itertools
from multiprocessing import Pool
from sim import load,mark,pick,SY
EV={'2021-02-01','2022-02-01','2023-02-01','2024-02-01','2024-06-03','2024-06-04','2024-07-23','2025-02-01','2026-02-01'}
def wing(D,leg,t,w):
    cp,e,k=leg;a,ks,M,V=D[4][(e,cp)];r=t-a;g=1 if cp=='CE' else -1;ok=(V[r]>=5)&(M[r]>0)&(g*(ks-k)>0);j=np.where(ok)[0]
    if not len(j): return None
    b=j[np.argmin(np.abs(ks[j]-k*1.0-g*w*D[3][t]))]
    return ((cp,e,float(ks[b])),float(M[r][b])) if abs(abs(ks[b]-k)/D[3][t]-w)<.0025 else None
def one(sym):
    D=load(sym);di=D[2];ex=D[5];o=[]
    for i,e in enumerate(ex):
        t1=di[e];kd=[]
        if i>0 and 3<=t1-di[ex[i-1]]<=6: kd+=[('weekly',n) for n in(5,4,3,2,1)]
        if e in D[6]: kd+=[('monthly',n) for n in(20,10)]
        for (ty,n),cp,pr,w,sl in itertools.product(kd,('CE','PE'),(.0005,.001,.002),(0,.004,.01,.02),(0,1,2,4)):
            t0=t1-n
            if t0<0: continue
            c=pick(D,cp,e,t0,pr*D[3][t0])
            if not c or abs(np.log(c[1]/(pr*D[3][t0])))>.4: continue
            h=wing(D,c[0],t0,w) if w else None
            if w and not h: continue
            cr=c[1]-(h[1] if h else 0)
            if cr<=0: continue
            why='expiry'
            for t in range(t0+1,t1+1):
                m=mark(D,c[0],t);mw=mark(D,h[0],t) if h else 0
                if m is None or mw is None: break
                p=c[1]-m+((mw-h[1]) if h else 0)
                if sl and t<t1 and p<=-sl*cr: why='stop';break
            else: t=t1
            if m is None or mw is None: continue
            s=D[3][t0];turn=c[1]+(h[1] if h else 0)+(m+mw if t<t1 else 0)
            ev=any(d in EV or False for d in D[1][t0+1:t+1])
            o.append((sym,ty,n,cp,pr,w,sl,D[1][t0],why,p/s*100,turn/s*100,cr/s*100,ev,abs(c[0][2]/s-1)*100))
    return o
if __name__=='__main__':
    with Pool(3) as P: L=[x for r in P.imap_unordered(one,SY,1) for x in r]
    d=pd.DataFrame(L,columns='sym ty n cp pr w sl d0 why pnl turn cr ev otm'.split());d['net']=d.pnl-.008*d.turn;d['yr']=d.d0.str[:4].astype(int);d.to_pickle('naked.pkl')
    pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9);rng=np.random.default_rng(1)
    def ln(nm,g,ci=True,half=False):
        n=g.net.values*(np.where(g.ev,.5,1) if half else 1)
        if len(n)<20: print(nm,'n',len(n));return
        q=[pf(rng.choice(n,len(n))) for _ in range(1000)] if ci else [0]
        r=lambda p:round(p/100*25275*780)
        print(f"{nm:42} n{len(n):4} win {100*(n>0).mean():3.0f}% PFnet {pf(n):.2f} 95% {np.quantile(q,.025):.2f}-{np.quantile(q,.975):.2f} 21-23 {pf(n[g.yr<=2023]):.2f} 24-26 {pf(n[g.yr>=2024]):.2f} 3% {pf(g.pnl.values-.03*g.turn.values):.2f} | on 780 qty: avg {r(n.mean())} typical win {r(np.median(n[n>0]))} worst {r(n.min())} | {g.otm.mean():.1f}% away")
    N=d[(d['sym']=='NIFTY')&(d.ty=='weekly')&(d['cp']=='CE')&(d.pr==.001)]
    for n in(5,4,3):
        for w in(0,.004): ln(f'NIFTY call n{n} hedge {w}',N[(N.n==n)&(N.w==w)&(N.sl==0)])
    ln('n5 naked half size budget/election',N[(N.n==5)&(N.w==0)&(N.sl==0)],half=True);ln('n5 hedged half size',N[(N.n==5)&(N.w==.004)&(N.sl==0)],half=True)
    for sl in(1,2,4): ln(f'n5 naked stop {sl}x',N[(N.n==5)&(N.w==0)&(N.sl==sl)])
    for w in(.01,.02): ln(f'n5 hedge {w}',N[(N.n==5)&(N.w==w)&(N.sl==0)])
    print('NIFTY and SENSEX, all sessions: PFnet sl0');K=d[(d.ty=='weekly')&d['sym'].isin(['NIFTY','SENSEX'])&(d.pr==.001)]
    for cp in('CE','PE'):
        for w in(0,.004,.01): print(cp,'hedge',w,{(s,n,sl):round(pf(K[(K['sym']==s)&(K.n==n)&(K['cp']==cp)&(K.w==w)&(K.sl==sl)].net.values),2) for s in('NIFTY','SENSEX') for n in(5,4,3,2,1) for sl in(0,2)})
    print('others, 5 sessions / monthly 10');
    for s in SY:
        for ty,n in(('weekly',5),('monthly',10)):
            print(s,ty,{(cp,w):(len(g),round(pf(g.net.values),2)) for cp in('CE','PE') for w in(0,.004) for g in[d[(d['sym']==s)&(d.ty==ty)&(d.n==n)&(d['cp']==cp)&(d.w==w)&(d.sl==0)&(d.pr==.001)]]})
