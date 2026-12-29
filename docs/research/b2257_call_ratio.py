"""Spoken NIFTY trade: buy 1 call (K1), sell 1 call (K1+a), sell 3 calls (K1+b); stop when the index reaches the upper break-even. a=0.6%, b=1.6% of the index as in the text (25300/25450/25700).
Daily option closes 2021-28 Dec 2026. The stop is checked inside the day with the index high/low; exit priced with each leg's previous-close implied vol, at the open if it gapped past the stop."""
import pandas as pd,numpy as np,itertools,json,math,sys,pickle
from multiprocessing import Pool
from sim import load,mark,SY
from statistics import NormalDist
N=NormalDist().cdf
def bl(S,K,T,v,cp):
    if T<=0: return max(0.,S-K if cp=='CE' else K-S)
    s=v*math.sqrt(T); d=math.log(S/K)/s+s/2; c=S*N(d)-K*N(d-s); return c if cp=='CE' else c-S+K
def iv(p,S,K,T,cp):
    a,b=.03,2.
    if p<=bl(S,K,T,a,cp): return a
    for _ in range(30):
        m=(a+b)/2
        if bl(S,K,T,m,cp)>p:b=m
        else:a=m
    return m
ix=json.load(open('../cw/bars/idx1d.json'));V=np.load('../cw/bars/idx1d_v.npy',mmap_mode='r');TS=np.load('../cw/bars/idx1d_ts.npy',mmap_mode='r')
YM={'NIFTY':'^NSEI','BANKNIFTY':'^NSEBANK','FINNIFTY':'NIFTY_FIN_SERVICE.NS','SENSEX':'^BSESN'}
def ohlc(sym,days,spot):
    H=np.c_[spot,spot,spot].copy(); n=0
    if sym in YM:
        a,b=ix[YM[sym]];d=[str(x)[:10] for x in np.array(TS[a:b]).astype('datetime64[ns]')];m={k:V[a+i] for i,k in enumerate(d)}
        for i,k in enumerate(days):
            if k in m and np.isfinite(m[k][1]) and abs(m[k][3]/spot[i]-1)<.004: H[i]=[m[k][0],m[k][1],m[k][2]];n+=1
    return H,n
def leg(D,cp,e,t,k,strict=True):
    a,ks,M,Vv=D[4][(e,cp)];r=t-a
    if r<0 or r>=len(M): return None
    ok=np.isfinite(M[r])&(M[r]>0)&(Vv[r]>=20); j=np.where(ok)[0]
    if not len(j): return None
    b=j[np.argmin(np.abs(ks[j]-k))]
    return (cp,e,float(ks[b])),float(M[r][b])
def trade(D,H,t0,t1,e,cp,m,a,b,stopk,tgt,last,nx=3):
    s0=D[3][t0];g=1 if cp=='CE' else -1
    L=[leg(D,cp,e,t0,s0*(1+g*x/100)) for x in(m,m+a,m+b)]
    if None in L: return None
    K=[x[0][2] for x in L]; tol=.0035*s0
    if any(abs(k-s0*(1+g*x/100))>tol for k,x in zip(K,(m,m+a,m+b))) or not (g*K[0]<g*K[1]<g*K[2]): return None
    q=[1,-1,-nx];p0=[x[1] for x in L];cred=-sum(u*v for u,v in zip(q,p0)); mx=g*(K[1]-K[0])+cred
    if mx<=0: return None
    be=K[2]+g*mx/nx; T=lambda t:max((np.datetime64(e)-np.datetime64(D[1][t])).astype(int),0)/365
    worst=0;pm=p0;turn=sum(abs(u)*v for u,v in zip(q,p0))
    for t in range(t0+1,t1+1):
        if stopk=='BE':
            o,h,l=H[t]; hit=(h>=be) if g>0 else (l<=be)
            if hit:
                S=o if g*(o-be)>0 else be; Tt=max(T(t),0)+(.7/365 if S==be else 1/365 if t<t1 else .7/365)
                vv=[iv(p,D[3][t-1],k,max(T(t-1),1/365),cp) for p,k in zip(pm,K)]; m1=[bl(S,k,Tt if t<t1 else .3/365,v,cp) for k,v in zip(K,vv)]
                pnl=sum(u*(x-y) for u,x,y in zip(q,m1,p0)); return D[1][t0],D[1][t],t-t0,pnl/s0*100,(turn+sum(abs(u)*x for u,x in zip(q,m1)))/s0*100,cred/s0*100,mx/s0*100,'stop',min(worst,pnl/s0*100),pnl/mx,g*(be/s0-1)*100
        m1=[mark(D,x[0],t) for x in L]
        if None in m1: return None
        pnl=sum(u*(x-y) for u,x,y in zip(q,m1,p0));worst=min(worst,pnl/s0*100);pm=m1
        if t==t1-last or (tgt and pnl>=tgt*mx and t<t1): break
    if t<t1: turn+=sum(abs(u)*x for u,x in zip(q,m1))
    return D[1][t0],D[1][t],t-t0,pnl/s0*100,turn/s0*100,cred/s0*100,mx/s0*100,'target' if t<t1-last else 'end',worst,pnl/mx,g*(be/s0-1)*100
def one(sym):
    D=load(sym);H,n=ohlc(sym,D[1],D[3]);out=[];di=D[2];ex=D[5]
    for i,e in enumerate(ex):
        t1=di[e]; kinds=[]
        if i>0 and 3<=t1-di[ex[i-1]]<=6: kinds+=[('weekly',t1-n) for n in(5,4,3,2,1)]
        if e in D[6]: kinds+=[('monthly',t1-n) for n in(20,10,5)]
        for ty,t0 in kinds:
            if t0<0: continue
            for cp,m,(a,b),st,tg,last in itertools.product(('CE','PE'),(-.4,0,.5,1.),((.6,1.6),(.45,1.2),(.9,2.4),(1.2,3.2)),('BE',None),(0,.5),(0,1)):
                if last and t1-t0<2: continue
                r=trade(D,H,t0,t1,e,cp,m,a,b,st,tg,last)
                if r: out.append((sym,ty,t1-t0,cp,m,a,b,st or 'none',tg,last)+r)
    return out,sym,n,len(D[1])
if __name__=='__main__':
    L=[]
    with Pool(4) as P:
        for o,s,n,m in P.imap_unordered(one,SY,1): L+=o;print(s,'index high/low found',n,'of',m,'days, trades',len(o))
    pd.DataFrame(L,columns='sym ty n cp m a b st tg last d0 d1 hold pnl turn cred mx why worst frac be'.split()).to_pickle('ratio.pkl')
