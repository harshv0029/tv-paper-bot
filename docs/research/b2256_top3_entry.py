"""B-2256 part 2: full spoken rule. Top-3 list -> order block -> enter when price closes beyond the block -> exit when price goes sideways (or stop/target/15:10)."""
import sys,json,itertools,numpy as np
sys.path.insert(0,'.')
from ob.bt import load,scores,pf
G={'5m':load('5m',75),'1h':load('1h',7)}
from numba import njit
NOF=-1.0
@njit(cache=True)
def entry(x,c,d,kind,lastent):
    """returns (k, q): signal bar and block bar, or (-1,-1). Block known at close of bar k from earlier bars only."""
    nb=x.shape[0]
    for k in range(max(c-1,1),lastent):
        if not np.isfinite(x[k,3]) or not np.isfinite(x[k-1,3]): continue
        q=-1
        if kind==0:                       # biggest-volume candle so far today
            mv=0.0
            for m in range(k):
                if np.isfinite(x[m,4]) and x[m,4]>mv: mv=x[m,4];q=m
        else:                             # last opposite candle before an impulse candle (body >= 1.5x average range so far)
            s=0.0;n=0
            for m in range(k):
                if np.isfinite(x[m,1]): s+=x[m,1]-x[m,2];n+=1
            if n<2: continue
            rg=s/n
            for m in range(k-1,0,-1):
                if (x[m,3]-x[m,0])*d>=1.5*rg:
                    for z in range(m-1,-1,-1):
                        if (x[z,3]-x[z,0])*d<0: q=z;break
                    break
        if q<0: continue
        edge=x[q,1] if d>0 else x[q,2]
        if (x[k,3]-edge)*d<=0 or (x[k-1,3]-edge)*d>0: continue
        return k,q
    return -1,-1
@njit(cache=True)
def leave(x,k,q,d,stop,tgt,sn,sw,need,last):
    p=x[k+1,0]
    if not np.isfinite(p): return np.nan
    st=max(((p-x[q,2]) if d>0 else (x[q,1]-p))/p,.002) if stop<0 else stop/100
    for j in range(k+1,last):
        o,h,l,cl=x[j,0],x[j,1],x[j,2],x[j,3]
        if not np.isfinite(h): continue
        adv=(l/p-1) if d>0 else 1-h/p; fav=(h/p-1) if d>0 else 1-l/p
        if adv<=-st: return min(-st,(o/p-1)*d) if j>k+1 else -st
        if tgt>0 and fav>=tgt*st: return max(tgt*st,(o/p-1)*d) if j>k+1 else tgt*st
        if sn>0 and j-k>=sn and j+1<last and (cl/p-1)*d>=need*st:
            hi=-1e18;lo=1e18;s=0.0;n=0
            for m in range(j+1):
                if not np.isfinite(x[m,1]): continue
                s+=x[m,1]-x[m,2];n+=1
                if m>j-sn: hi=max(hi,x[m,1]);lo=min(lo,x[m,2])
            if hi-lo<=sw*s/n and np.isfinite(x[j+1,0]): return (x[j+1,0]/p-1)*d
    return (x[last,0]/p-1)*d
def picks(sc,A,c,N,mode):
    out=[]
    for j in range(11,sc.shape[1]):
        s=np.where(np.isfinite(sc[:,j])&np.isfinite(A[:,j,c,0]),sc[:,j],0)
        if (s!=0).sum()<100: continue
        od=np.argsort(s)
        if N=='all': out+=[(i,j,1 if s[i]>0 else -1) for i in range(0,len(s),4) if s[i]!=0]; continue
        out+=[(i,j,1) for i in od[::-1][:N] if s[i]>0]+[(i,j,-1) for i in od[:N] if s[i]<0]
    return out
def run(a):
    tf,c,name,N,kind=a; A=G[tf][2]; last,le,cost={'5m':(71,54,.17),'1h':(6,5,.17)}[tf]; nD=A.shape[1]
    P=picks(scores(A,c,None)[name],A,c,N,None); R=[]
    E=[(i,j,d,*entry(A[i,j],c,d,0 if kind=='bigvol' else 1,le)) for i,j,d in P]; E=[e for e in E if e[3]>=0]
    SW=[None,(3,1.5,0),(6,2.0,0),(3,1.5,1),(6,2.0,1),(6,2.5,1)] if tf=='5m' else [None,(2,1.2,0),(2,1.2,.5)]
    if N=='all': SW=SW[:1]+SW[3:5]
    for stop,tgt,sw in itertools.product(('block',.5,1) if N!='all' else ('block',1),(None,1,2,3) if N!='all' else (None,),SW):
        o=[(j,r*100,d) for i,j,d,k,q in E for r in [leave(A[i,j],k,q,d,-1. if stop=='block' else float(stop),float(tgt or 0),*((sw[0],float(sw[1]),float(sw[2])) if sw else (0,0.,0.)),last)] if np.isfinite(r)]
        n=np.array([x[1]-cost for x in o]); 
        if len(n)<30: continue
        J=np.array([x[0] for x in o]);D=np.array([x[2] for x in o]);m=(nD+11)//2
        top5=np.argsort([n[J==q].sum() for q in np.unique(J)])[-5:]; keep=~np.isin(J,np.unique(J)[top5])
        R.append(((round(pf(n),2),round(pf(n[J<m]),2),round(pf(n[J>=m]),2),len(n),round(100*np.mean(n>0)),round(pf(n+cost),2),round(n.mean(),3),round(pf(n[D>0]),2),round(pf(n[D<0]),2),round(pf(n[keep]),2),round(pf(n+cost-.8),2)),tf,c,name,N,kind,stop,tgt,sw))
    return R
if __name__=='__main__':
    from multiprocessing import Pool
    names=['money flow Rs','money flow vs usual','volume surge, side of move','volume surge x move','day change','turnover, side of move']
    J=[('5m',c,n,3,k) for c in(3,6,12) for n in names for k in('bigvol','ob')]+[('1h',1,n,3,'bigvol') for n in names]+[('1h',2,n,3,k) for n in names for k in('bigvol','ob')]+[('5m',6,'day change','all',k) for k in('bigvol','ob')]
    with Pool(3) as p: R=[x for r in p.imap_unordered(run,J) for x in r]
    json.dump(R,open('ob/entry.json','w'),default=float)
    print('(PFnet,half1,half2,n,win%,PFgross,avg%,buys,shorts,PF without best 5 days, PF at 0.8% cost)')
    for tf in('5m','1h'):
        for k in('bigvol','ob'):
            q=[r for r in R if r[1]==tf and r[5]==k and r[4]==3]
            if q: print(tf,k,'cells',len(q),'>1:',sum(r[0][0]>1 for r in q),'both halves:',sum(min(r[0][1:3])>1 for r in q),'median',round(float(np.median([r[0][0] for r in q])),2))
    print('AS SPOKEN: stop at block, no target, sideways exit after a good move')
    for r in sorted(R,key=lambda r:str(r[1:])):
        if r[4]==3 and r[6]=='block' and r[7] is None and r[8] in((6,2.0,1),(2,1.2,.5)): print(r)
    print('ALL STOCKS control');[print(r) for r in R if r[4]=='all']
    for tf in('5m','1h'):
        print('BEST',tf);[print(r) for r in sorted([r for r in R if r[1]==tf],key=lambda r:-min(r[0][1:3]))[:8]]
