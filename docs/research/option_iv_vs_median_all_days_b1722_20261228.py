"""B-1722 part 2: same question on every stored day. Prices = option_real_prices grid (5 min); implied volatility solved from the price, index level from put-call parity."""
import sys,json,collections,statistics as st,datetime as dt,os
sys.path[:0]=['.','docs/research']
import numpy as np, option_real_prices_20261228 as R
from math import sqrt
from math import erf
class norm: cdf=staticmethod(np.vectorize(lambda x:.5*(1+erf(x/1.4142135623730951))))
P=R.load(); print('contracts',len(P))
B=collections.defaultdict(dict)
for (day,u,cp,k,ex),v in P.items():
    dte=(dt.date.fromisoformat(ex)-dt.date.fromisoformat(day)).days
    if dte<2: continue
    for b,p in v.items(): B[(day,u,ex,dte,b)][(cp,k)]=p
G=collections.defaultdict(lambda:collections.defaultdict(list)); used=collections.Counter()
for (day,u,ex,dte,b),q in B.items():
    ks=[k for (c,k) in q if c=='CE' and ('PE',k) in q]
    if len(ks)<1 or len(q)<6: continue
    k0=min(ks,key=lambda k:abs(q[('CE',k)]-q[('PE',k)])); F=k0+q[('CE',k0)]-q[('PE',k0)]; T=dte/365
    if abs(q[('CE',k0)]-q[('PE',k0)])>.01*F: continue
    it=list(q.items()); K=np.array([k for (c,k),_ in it]); cp=np.array([1 if c=='CE' else -1 for (c,k),_ in it]); p=np.array([x for _,x in it])
    lo=np.full(len(p),.01); hi=np.full(len(p),2.)
    for _ in range(35):
        m=(lo+hi)/2; d1=np.log(F/K)/(m*sqrt(T))+m*sqrt(T)/2; pr=cp*(F*norm.cdf(cp*d1)-K*norm.cdf(cp*(d1-m*sqrt(T)))); up=pr>p; hi=np.where(up,m,hi); lo=np.where(up,lo,m)
    iv=(lo+hi)/2; ok=(iv>.02)&(iv<1.5); 
    if ok.sum()<6: continue
    d1=np.log(F/K)/(iv*sqrt(T))+iv*sqrt(T)/2; de=np.abs(np.where(cp>0,norm.cdf(d1),norm.cdf(d1)-1)); med=np.median(iv[ok])
    for i,((c,k),x) in enumerate(it):
        if not ok[i] or x<20: continue
        e=P[(day,u,c,k,ex)]; nx=e.get(b+900) 
        if not nx: continue
        r=iv[i]/med; g='1 <=0.9' if r<=.9 else '2 0.9-1.0' if r<=1 else '3 1.0-1.1' if r<=1.1 else '4 1.1-1.25' if r<=1.25 else '5 >1.25'
        n=100*(nx/x-1)-.8; pv=e.get(b-300); used[day]+=1; mid=.35<=de[i]<=.65; G['all'][g].append((day,n))
        if mid: G['delta 0.35-0.65'][g].append((day,n))
        if pv and x/pv-1>=.03:
            G['rising 3%'][g].append((day,n))
            if mid: G['rising 3%, delta 0.35-0.65'][g].append((day,n))
def s(x):
    v=[n for _,n in x]; o=R.stats(v); d=collections.defaultdict(float)
    for a,n in x: d[a]+=n
    o['days']=len(d); o['days_up']=sum(z>0 for z in d.values()); t=max(d,key=d.get); r=[n for a,n in x if a!=t]; o['no_best_day']=R.stats(r).get('pfnet') if r else None; return o
out={k:{g:s(x) for g,x in sorted(v.items())} for k,v in G.items()}; print(dict(used))
for k,v in out.items(): print(k); [print('  ',g,z) for g,z in v.items()]
json.dump(out,open(os.environ['SS']+'/bl/b1722b.json','w'),indent=1)
