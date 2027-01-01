import sys; S=sys.argv[1]; src=open(S+"/b26/intrb.py").read(); sys.argv=["x",S,"1h"]; exec(src[:src.index("# undo split jumps")]); pc=C.shift(); jj=O/pc; bad=(jj<.6)|(jj>1.7); fac=(jj.where(bad,1)).fillna(1)[::-1].cumprod()[::-1].shift(-1).fillna(1); O,H,L,C=(x*fac for x in(O,H,L,C)); pc=C.shift(); lg=np.log
A=(np.maximum(H,pc)-np.minimum(L,pc)).rolling(14).mean(); ch=lg(C/pc); mn=(cal.hour*60+cal.minute).values; day=(cal.normalize().asi8//86400_000_000_000); E=C.ewm(span=50,adjust=False).mean(); dn=E<E.shift(10); pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9); Oa,Ha,La,Ca,Aa=(x.values.astype(float) for x in(O,H,L,C,A)); T=len(cal); gap=(O/pc-1).values; print("bars",C.shape,"bars a day",pd.Series(day).value_counts().median())
from collections import Counter
def go(m,Hz,k,cost=.008,first_same=None):
    R=[];D=[];B=[]; I,J=np.nonzero(m)
    for i,j in zip(I,J):
        if i<60 or i+Hz+1>=T: continue
        e=Oa[i+1,j]; a=Aa[i,j]
        if not(e>0 and a>0) : continue
        st=e-k*a; g=None; last=e
        for q in range(i+1,i+1+Hz):
            if not np.isfinite(Ca[q,j]): continue
            if La[q,j]<=st: g=st if q==i+1 else min(st,Oa[q,j]); break
            last=Ca[q,j]
        g=last if g is None else g
        if abs(g/e-1)>.5: continue
        R.append(g/e-1-cost);D.append(day[i]);B.append(mn[i])
    return np.array(R),np.array(D),np.array(B)
def rep(nm,x,d,b):
    u=Counter(d); w=pd.Series(x).groupby(d).sum().sort_values(ascending=False); yr=pd.to_datetime(d,unit="D").year; n5=~np.isin(d,w.index[:5]); dm=pd.Series(x).groupby(d).mean().values
    print(f"{nm:44s} n {len(x)} days {len(u)} PF.8 {pf(x):.2f} PF.1 {pf(x+.007):.2f} w/o 5 best days {pf(x[n5]):.2f} day-weighted {pf(dm):.2f} win {(x>0).mean():.2f} avg {100*x.mean():.2f}% worst {100*x.min():.0f}%",{int(y):(int((yr==y).sum()),round(float(pf(x[yr==y])),2)) for y in sorted(set(yr))})
f5=(ch<-.05); rng=np.random.default_rng(0)
for nm,m in(("fall 5% in an hour, falling",f5&dn),("fall 5%, any trend",f5),("fall 4%, falling",(ch<-.04)&dn),("fall 6%, falling",(ch<-.06)&dn),("only inside the day (not the first hour)",f5&dn&(mn[:,None]>555)),("first hour only",f5&dn&(mn[:,None]==555)),("first hour, gap > -3%",f5&dn&(mn[:,None]==555)&(gap>-.03))):
    for Hz in(21,35):
        for k in(4,): rep(f"{nm} h{Hz} k{k}",*go(m.values,Hz,k))
m=(f5&dn).values; c=np.zeros_like(m); ok=C.notna().values&dn.values
for i in np.flatnonzero(m.any(1)): w=np.flatnonzero(ok[i]&~m[i]&~f5.values[i]); c[i,rng.choice(w,min(len(w),max(5,2*m[i].sum())),replace=False)]=1
rep("control: other falling shares, same hour h21",*go(c,21,4)); rep("control h35",*go(c,35,4)); x,d,b=go(m,21,4); print(Counter(pd.to_datetime(d,unit="D").strftime("%Y-%m-%d")).most_common(8)); print({int(q):(int((b==q).sum()),round(float(pf(x[b==q])),2)) for q in sorted(set(b))})
