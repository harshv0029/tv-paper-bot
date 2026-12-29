"""B-2255 part 2: 3 lots sell near / buy next + 1 lot each sold put (9% below) and call (19% above) of the near month.
Option prices modelled: Black-76, ATM vol = 20-day realised vol x ratio, wing multipliers read from the MCX 29-Dec-2026 curve."""
import sys,math,itertools; sys.path.insert(0,'gas')
from bt import *
from statistics import NormalDist
N=NormalDist().cdf
def bl(F,K,T,v,c):
    s=v*math.sqrt(max(T,1e-5)); d=math.log(F/K)/s+s/2; C=F*N(d)-K*N(d-s); return C if c=='C' else C-F+K
rv=np.full(len(dates),np.nan); lr=np.full(len(dates),np.nan)
for i in range(1,len(dates)):
    c=fi[i]; p0=P[c].get(i-1); lr[i]=np.log(P[c][i]/p0) if p0 else np.nan
for i in range(21,len(dates)): rv[i]=np.nanstd(lr[i-19:i+1])*math.sqrt(252)
sk=lambda m: float(np.interp(m,[.81,.87,.91,1,1.06,1.12,1.19,1.35],[.89,.905,.92,1,1.05,1.10,1.155,1.25]))
def book(sig,h,stop,tgt,ratio,rel=False,ps=.91,cs=1.19,oc=.01,fut=.2):
    out=[];i=22;n=len(dates)
    while i<n-2:
        j=i+1;c=fi[j]
        if not sig[i] or fi[i]!=c or dte[j]<=8 or not np.isfinite(rv[j]): i+=1;continue
        a,b=P[c][j],P[c+1][j];Kp,Kc=ps*a,cs*a
        def opt(k,which):
            F=P[c][k];T=max(dte[k]-4,.01)/252;v=max(rv[k],.15)*ratio
            K=Kp if which=='P' else Kc; return bl(F,K,T,v*sk(K/F),which)
        p0,c0=opt(j,'P'),opt(j,'C'); k=j
        while True:
            k+=1
            if k>=n or k not in P[c]: k-=1;break
            f=-((P[c][k]-a)-(P[c+1][k]-b)); p1,c1=opt(k,'P'),opt(k,'C'); o=(p0-p1+c0-c1)/3
            r=(f+o)/a*100
            if r<=-stop or r>=tgt or k-j>=h or dte[k]<=5: break
        if k==j: i+=1;continue
        fn=f/a*100-fut; on=(o-oc*(p0+c0+p1+c1)/3)/a*100
        out.append((dates[j],fn,on,fn+on,k-j)); i=k
    return out
if __name__=='__main__':
    q=lambda o,z:[x[z] for x in o]
    def line(nm,o):
        if len(o)<30: print(nm,'n',len(o));return
        b=np.array(q(o,3)); y=[x[0].year for x in o]
        print(f"{nm:34} n{len(o):5} PFnet spread {pf(q(o,1)):.2f} options {pf(q(o,2)):.2f} BOTH {pf(b):.2f} win {100*np.mean(b>0):.0f}% avg {b.mean():+.2f}% worst {b.min():.1f}% ({o[int(np.argmin(b))][0]:%d%b%y}) halves {pf([v for v,t in zip(b,y) if t<2016]):.2f}/{pf([v for v,t in zip(b,y) if t>=2016]):.2f} no-best5 {pf(np.sort(b)[:-5]):.2f}")
    T=np.ones(len(dates),bool); INF=1e9
    for ratio in(1.0,1.15,1.3):
        print('== implied/realised',ratio)
        for g in(-99,1,2,3):
            for h in(1,5,40): line(f'gap>{g} hold{h}',book(gap>g,h,INF,INF,ratio))
    print('== combined stop/target sweep, ratio 1.15'); R=[]
    for g,h,s,t in itertools.product((-99,0,1,2,3),(1,3,5,10,40),(.5,1,2,4,INF),(.5,1,2,4,INF)):
        o=book(gap>g,h,s,t,1.15)
        if len(o)<30: continue
        b=q(o,3);y=[x[0].year for x in o]; R.append((round(pf(b),2),round(min(pf([v for v,k in zip(b,y) if k<2016]),pf([v for v,k in zip(b,y) if k>=2016])),2),len(o),g,h,s,t,round(min(b),1),round(pf(np.sort(b)[:-5]),2)))
    for G in(-99,0,1,2,3): z=[r for r in R if r[3]==G]; print('gap>',G,'cells',len(z),'>1',sum(r[0]>1 for r in z),'both halves>1',sum(r[1]>1 for r in z),'median',np.median([r[0] for r in z]))
    print('(PFnet,min half,n,gap,hold,stop,tgt,worst,PF without best 5)');[print(r) for r in sorted(R,key=lambda r:-r[1])[:8]]
    M=np.array([MO[f][1]==1 for f in fi]); [line(f'Jan-Feb hold{h}',book(M,h,INF,INF,1.15)) for h in(1,5,10)]
