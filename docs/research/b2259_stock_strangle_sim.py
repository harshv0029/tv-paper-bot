"""B-2259: stock-option strangle, 3x rule, leaving x sessions before expiry, stop checked at the close or resting inside the day."""
import pandas as pd,numpy as np,glob,json,sys,itertools
from multiprocessing import Pool
from sim import mark,pick
L250={s.split('.')[0] for s in json.load(open('../ob/syms.json'))}
def fut(p):
    d=pd.read_csv(p,usecols=['date','sym','typ','exp','c','settle'],low_memory=False);return d[(d.typ=='STF')&d['sym'].isin(L250)]
def month(p):
    d=pd.read_csv(p,usecols=['date','sym','exp','strike','cp','o','h','c','settle','vol','lot'],dtype={k:'float32' for k in('o','h','c','settle','strike','vol','lot')})
    d=d[d['sym'].isin(L250)].merge(FUT,on=['date','sym']);d['px']=d.c.where((d.vol>0)&(d.c>0),d.settle).astype('float32');d=d[abs(d.strike/d.spot-1)<=.25]
    for k in('date','exp','sym','cp'): d[k]=d[k].astype('category')
    return d.drop(columns=['c','settle'])
def load(g):
    g=g.drop_duplicates(['date','exp','strike','cp'],keep='last');days=np.array(sorted(g.date.unique()));di={d:i for i,d in enumerate(days)}
    spot=g.groupby('date').spot.median().reindex(days).to_numpy(float);lot=g.groupby('date').lot.median().reindex(days).to_numpy(float);ch={};oh={}
    for (e,cp),x in g.groupby(['exp','cp']):
        ks=np.sort(x.strike.unique()).astype(float);ix=np.searchsorted(ks,x.strike.to_numpy(float));r=x.date.map(di).to_numpy();a=r.min();sh=(r.max()-a+1,len(ks))
        M=np.full(sh,np.nan);V=np.zeros(sh);O=np.zeros(sh);H=np.zeros(sh);M[r-a,ix]=x.px;V[r-a,ix]=x.vol;O[r-a,ix]=x.o;H[r-a,ix]=x.h;ch[(e,cp)]=(a,ks,M,V);oh[(e,cp)]=(O,H)
    ex=[e for e in sorted({e for e,_ in ch}) if (e,'CE') in ch and (e,'PE') in ch and e in di]
    return None,days,di,spot,ch,ex,oh,lot
def run(D,t0,te,e,prem,intr,R=3):
    sl,si=((2,0),(2,2),(2,3),(3,3),(2,4))[intr]
    s0=D[3][t0];tg=prem*s0;c=pick(D,'CE',e,t0,tg);p=pick(D,'PE',e,t0,tg)
    if not c or not p or max(c[1],p[1])/min(c[1],p[1])>1.4 or abs(np.log(min(c[1],p[1])/tg))>.5: return None
    sh={'CE':c,'PE':p};cred=turn=c[1]+p[1];real=0.;adj=0;why='end';y={k:sh[k][1] for k in sh};fills=2
    for t in range(t0+1,te+1):
        m={k:mark(D,sh[k][0],t) for k in sh}
        if None in m.values(): return None
        if intr:
            hit=None;opn=real+sum(sh[k][1]-y[k] for k in sh)
            for k in sh:
                a,ks,M,V=D[4][(e,k)];i=np.searchsorted(ks,sh[k][0][2]);O,H=D[6][(e,k)]
                lim=y[k]+max(opn+si*cred,.05*y[k])          # leg price where the whole trade is at the loss limit, other leg unchanged
                if t-a<len(M) and V[t-a,i]>0 and H[t-a,i]>=lim:
                    f=max(lim,O[t-a,i])*1.05;o='PE' if k=='CE' else 'CE';v=real+sh[k][1]-f+sh[o][1]-y[o]
                    hit=v if hit is None else min(hit,v)
                    tv=f+y[o]
            if hit is not None: pnl=hit;why='stop';turn+=tv;break
        pnl=real+sum(sh[k][1]-m[k] for k in sh)
        if pnl<=-sl*cred: why='stop';turn+=sum(m.values());break
        if t==te:
            if e!=D[1][t]: turn+=sum(m.values())
            break
        hi=max(m,key=m.get);lo='PE' if hi=='CE' else 'CE'
        if m[hi]/m[lo]>=R:
            n=pick(D,lo,e,t,m[hi],otm=False)
            if n and n[0]!=sh[lo][0] and m[hi]/n[1]<R: real+=sh[lo][1]-m[lo];turn+=n[1]+m[lo];sh[lo]=n;adj+=1;m[lo]=n[1]
        y=m
    return D[1][t0],D[1][t],t-t0,pnl/s0*100,turn/s0*100,cred/s0*100,adj,why,D[7][t0]*s0
def one(s):
    g=[]
    for f in F:
        a=np.load(f,mmap_mode='r');i,j=IX[f].get(s,(0,0))
        if j>i: g.append(np.array(a[i:j]))
    g=np.concatenate(g);t=lambda k:np.datetime_as_string(g[k].astype('i8').astype('datetime64[D]'))
    g=pd.DataFrame({'date':t('date'),'exp':t('exp'),'cp':np.where(g['ce'],'CE','PE'),**{k:g[k] for k in('strike','o','h','px','vol','spot','lot')}})
    D=load(g);out=[];J=np.abs(np.diff(np.log(D[3])))>.22
    for e in D[5]:
        t1=D[2][e]
        for nd in(15,10):
            t0=t1-nd
            if t0<0 or J[t0:t1].any(): continue
            for x in(0,1,4):
                for prem,i in itertools.product((.002,.005,.01),range(5)):
                    r=run(D,t0,t1-x,e,prem,i)
                    if r: out.append((s,nd,x,prem,i)+r)
    return out

if __name__=='__main__':
    F=sorted(glob.glob('g3/*.npy'));IX={}
    for f in F:
        u,i,n=np.unique(np.load(f,mmap_mode='r')['s'],return_index=True,return_counts=True);IX[f]={a:(b,b+c) for a,b,c in zip(u,i,n)}
    S=sorted({s for f in F for s in IX[f]});print('stocks',len(S),flush=True)
    with Pool(4,maxtasksperchild=8) as P: L=[x for r in P.imap_unordered(one,S,1) for x in r]
    d=pd.DataFrame(L,columns='sym nd x prem intr d0 d1 hold pnl turn cred adj why notional'.split());d.to_pickle('stk3.pkl');print('trades',len(d),flush=True)
