import sys;sys.path.insert(0,'.')
from ob.entry import *
from collections import defaultdict
A=G['5m'][2];syms,days=G['5m'][0],G['5m'][1];rng=np.random.default_rng(1)
def T(c,nm,N,stop,kind=0,late=0,AA=A):
    o=[]
    for i,j,d in picks(scores(AA,c,None)[nm],AA,c,N,None):
        k,q=entry(AA[i,j],c,d,kind,54)
        if k<0: continue
        r=leave(AA[i,j],k,q,d,-1. if stop=='block' else float(stop),0.,0,0.,0.,71)
        if np.isfinite(r): o.append((j,r*100,d,i,k,AA[i,j,k+1,0]))
    return o
def s(o,c=.17):
    n=np.array([x[1]-c for x in o]);J=np.array([x[0] for x in o]);u=np.unique(J);by=[n[J==q] for q in u]
    bs=[pf(np.concatenate([by[z] for z in rng.integers(0,len(u),len(u))])) for _ in range(1500)]
    return f"n{len(n)} PF {pf(n):.2f} 95% {np.quantile(bs,.025):.2f}-{np.quantile(bs,.975):.2f} P(PF<1) {np.mean(np.array(bs)<1):.0%} cost.25 {pf(n+c-.25):.2f} .35 {pf(n+c-.35):.2f} .8 {pf(n+c-.8):.2f}"
if __name__=='__main__':
    V='volume surge x move'
    for c in(3,4,5,6,7,8,9,12):print('rank at',f'{(555+5*c)//60}:{(555+5*c)%60:02d}',s(T(c,V,3,1)))
    for N in(1,2,3,5,10,20):print('top',N,s(T(6,V,N,1)))
    for st in(.5,.75,1,1.5,2,4,'block'):print('stop',st,s(T(6,V,3,st)))
    o=T(6,V,3,1);m=defaultdict(list);[m[str(np.datetime64(int(days[x[0]]),'D'))[:7]].append(x[1]-.17) for x in o]
    print({k:(len(v),round(pf(v),2),round(sum(v),1)) for k,v in sorted(m.items())})
    print('first-bar volume zero by month',{k:round(float(np.mean([np.mean(A[:,j,0,4]==0) for j in range(len(days)) if str(np.datetime64(int(days[j]),'D'))[:7]==k])),2) for k in sorted(m)})
    B=A.copy();B[:,:,0,4]=0;print('opening candle volume removed for all',s(T(6,V,3,1,AA=B)))
