"""B-2256 with live limits: opening candle volume ignored, longs out 15:10, shorts out 14:50, no new entry after 14:40, fresh-day 10-day volume history, one candle later as a delay test."""
import sys;sys.path.insert(0,'.')
from ob.dry import *
B=A.copy();B[:,:,0,4]=0
def T2(c=6,N=3,stop=1,lastL=71,lastS=67,ent=65,delay=0,V='volume surge x move'):
    o=[]
    for i,j,d in picks(scores(B,c,None)[V],B,c,N,None):
        x=B[i,j];k,q=entry(x,c,d,0,ent)
        if k<0: continue
        k+=delay;last=lastL if d>0 else lastS
        if k+1>=last: continue
        r=leave(x,k,q,d,-1. if stop=='block' else float(stop),0.,0,0.,0.,last)
        if np.isfinite(r):o.append((j,r*100,d,i,k,x[k+1,0]))
    return o
def f(nm,o):
    n=np.array([x[1]-.17 for x in o]);D=np.array([x[2] for x in o]);J=np.array([x[0] for x in o]);m=(B.shape[1]+11)//2
    d={q:n[J==q].sum() for q in set(J)};best=sorted(d,key=d.get)[-5:]
    print(f"{nm:26}",s(o),f"buys {pf(n[D>0]):.2f} ({(D>0).sum()}) shorts {pf(n[D<0]):.2f} ({(D<0).sum()}) halves {pf(n[J<m]):.2f}/{pf(n[J>=m]):.2f} no best 5 days {pf(n[~np.isin(J,best)]):.2f}")
for c in(4,5,6,7,8):f(f'rank {(555+5*c)//60}:{(555+5*c)%60:02d}',T2(c))
for N in(1,2,4,5):f(f'top {N}',T2(N=N))
for st in(.5,.75,1.5,2,'block'):f(f'stop {st}',T2(stop=st))
f('1 candle later',T2(delay=1));f('2 candles later',T2(delay=2));f('shorts to 15:10',T2(lastS=71));f('entries only to 11:15',T2(ent=24));f('entries only to 10:15',T2(ent=12))
o=T2();print('entry time quantiles (min after 9:15)',np.quantile([5*x[4]+5 for x in o],[.1,.25,.5,.75,.9]));from collections import Counter;print(Counter(S[x[3]] if x[3]<len(S) else x[3] for x in o).most_common(6)); print({int(q):round(pf(np.array([x[1]-.17 for x in o if x[0]>=B.shape[1]-q])),2) for q in(10,20,40,60)})
