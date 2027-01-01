import sys; sys.argv=sys.argv; exec(open("/dev/shm/b5/base.py").read().replace('"sp.pkl"','"/dev/shm/b5/sp.pkl"')); sys.path.insert(0,sys.argv[1]); from sigb import sigs,moon
import multiprocessing as mp
lg=np.log; GL=sigs(lg(O),lg(Hi),lg(L),lg(C),V,cal); GS=sigs(-lg(O),-lg(L),-lg(Hi),-lg(C),V,cal,-1); print(len(GL),"rules",C.shape,f"{time.time()-T0:.0f}s",flush=True)
S50=C.rolling(50).mean(); tu=((C>S50)&(S50>S50.shift(10))); td=((C<S50)&(S50<S50.shift(10))); cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
def job(a):
    nm,dr,f=a; m=(GL if dr>0 else GS)[nm]&elig
    if f!="all": m=m&(tu if f=="up" else td)
    m=m.values; n=m.sum(); out=[]
    if n<60: return out
    if n>60000: r=np.random.default_rng(0); i,j=np.nonzero(m); k=r.choice(n,60000,replace=False); q=np.zeros_like(m); q[i[k],j[k]]=1; m=q
    pt=paths(m,dr); i=pt[5]; y=cal[i].year.values
    for hd in(3,5,10,20):
        for k in(.5,1,1.5,2.5,4):
            for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                r,d=sim(pt,k,ex,hd); x=r-.001; by=[pf(x[y==z]) for z in range(2021,2027)]; out.append((nm,dr,f,k,ex,hd,len(x),pf(x),pf(r-.0035),pf(r-.008),pf(x[i<cut]),pf(x[i>=cut]),(x>0).mean(),100*x.mean(),d.mean(),len(np.unique(i)),sum(b>1 for b in by if b==b),pf(np.sort(x)[:-max(3,len(x)//200)])))
    return out
J=[(nm,dr,f) for nm in GL for dr in(1,-1) for f in("all","up","down")]
with mp.get_context("fork").Pool(4) as p:
    Q=[]
    for z,o in enumerate(p.imap_unordered(job,J,chunksize=4)):
        Q+=o
        if z%100==0: print(z,len(J),f"{time.time()-T0:.0f}s",flush=True)
q=pd.DataFrame(Q,columns="rule dr trend k ex hold n pf pf35 pf80 pf_2123 pf_2426 win avg d days yrs trim".split()); q.to_pickle("/dev/shm/b5/dayb.pkl"); print(len(q),f"{time.time()-T0:.0f}s DONE")
