exec(open("base.py").read()); cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
q=pd.read_pickle("/dev/shm/b2/day24.pkl")
from sig24 import setups
GL=setups(O,Hi,L,C); GS=setups(-O,-L,-Hi,-C); S50=C.rolling(50).mean(); tu=(C>S50)&(S50>S50.shift(10)); td=(C<S50)&(S50<S50.shift(10))
rng=np.random.default_rng(1); al=(elig&(C>0)).values
for nm,dr,tr,k,ex,hd in(("doji80",1,"all",4,"time",20),("doji80",1,"all",4,"3R",20),("doji80",1,"against",4,"1.5R",20),("doji80",1,"all",2.5,"time",10),("doji80",-1,"with",.5,"3R",5),("softgap_hold",1,"all",4,"2R",20),("failednewlow",1,"against",4,"1.5R",20),("zone",1,"against",4,"2R",20),("close80",1,"all",4,"2R",20),("island",1,"all",4,"time",20),("island",1,"all",4,"2R",20),("popgun",-1,"with",.5,"3R",20),("dkr",-1,"with",.5,"3R",10)):
    m,_=(GL if dr>0 else GS)[nm]; f=True if tr=="all" else((tu if dr>0 else td) if tr=="with" else (td if dr>0 else tu)); mm=(m&elig&f).values; cs=.0035 if dr>0 else .001
    def go(M):
        p=paths(M,dr); r,d=sim(p,k,ex,hd); return r-cs,p[5]
    x,i=go(mm); cnt=mm.sum(1); c=np.zeros_like(mm)
    for t in np.flatnonzero(cnt): z=np.flatnonzero((al[t]&(f.values[t] if tr!="all" else True))&~mm[t]); c[t,rng.choice(z,min(len(z),5*cnt[t]),replace=False)]=True
    y,iy=go(c); yr=cal[i].year; nrm=np.sort(x)[:-max(3,len(x)//200)]
    print(nm,"L" if dr>0 else "S",tr,k,ex,hd,f"n {len(x)} PF {pf(x):.2f} same-day other shares {pf(y):.2f} | IS {pf(x[i<cut]):.2f} OOS {pf(x[i>=cut]):.2f} trimmed {pf(nrm):.2f} win {(x>0).mean():.2f} avg {100*x.mean():.2f}% vs {100*y.mean():.2f}%",{int(a):round(float(pf(x[yr==a])),2) for a in sorted(set(yr))})
