"""Dry run at account size: usable 50% of cash, 1% risk per trade, order value capped by half the free cash and Rs 4,720 minimum, stocks above budget skipped, daily loss Rs 2,000, first come first served."""
import sys;sys.path.insert(0,'.')
from ob.dry import *
V='volume surge x move'
def exitbar(x,k,d,stop):
    p=x[k+1,0]
    for j in range(k+1,71):
        if not np.isfinite(x[j,1]): continue
        if ((x[j,2]/p-1) if d>0 else 1-x[j,1]/p)<=-stop/100: return j
    return 71
def dry(cash,stop,N=3,slots=99,cost=.17,only=0,minv=4720,cutoff=66):
    B=defaultdict(list)
    for j,r,d,i,k,p in T(6,V,N,stop):
        if only and d!=only: continue
        if d<0 and k+1>=cutoff: continue
        B[j].append((k,i,d,p,r,exitbar(A[i,j],k,d,stop)))
    P=[];day=[];skip=0;taken=0
    for j in sorted(B):
        op=[];pl=0;free=cash
        for k,i,d,p,r,e in sorted(B[j]):
            for q in [q for q in op if q[0]<=k]: free+=q[1];pl+=q[2];op.remove(q)
            if len(op)>=slots or pl<=-2000: skip+=1;continue
            q=int(min(cash/2*.01/(stop/100*p),free/2/p)); v=q*p
            if v<minv: skip+=1;continue
            g=v*(r-cost)/100; P.append(g);op.append((e,v,g));free-=v;taken+=1
        day.append(pl+sum(q[2] for q in op))
    n=np.array(P);c=np.cumsum(day);dd=(np.maximum.accumulate(np.r_[0,c])-np.r_[0,c]).max()
    return f"trades {taken} skipped {skip} PFnet {pf(n):.2f} win {100*np.mean(n>0):.0f}% total Rs {n.sum():.0f} avg/trade {n.mean():.0f} worst trade {n.min():.0f} worst day {min(day):.0f} max drawdown {dd:.0f} days {len(day)}"
if __name__=='__main__':
    for cash in(60000,90000,110000):
        for st in(1,1.5): print('cash',cash,'stop',st,dry(cash,st))
    for only in(1,-1): print('only',only,dry(90000,1,only=only))
    for sl in(1,2,3): print('slots',sl,dry(90000,1,slots=sl))
    for c in(.1,.25,.35): print('cost',c,dry(90000,1,cost=c))
    for N in(1,2): print('top',N,dry(90000,1,N=N))
