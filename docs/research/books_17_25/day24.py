"""Book 24 on daily candles: 15 setups x long/short x with/against the share's own trend x stops (ATR and the book's own) x exits x holds."""
import sys; from concurrent.futures import ProcessPoolExecutor
exec(open("base.py").read()); from sig24 import setups,critical
cut=cal.searchsorted(pd.Timestamp("2024-01-01")); S50=C.rolling(50).mean(); tu=(C>S50)&(S50>S50.shift(10)); td=(C<S50)&(S50<S50.shift(10))
GL=setups(O,Hi,L,C); GS=setups(-O,-L,-Hi,-C)
for w in(3,5): GL[f"critical{w}"]=critical(Hi,L,C,w); GS[f"critical{w}"]=critical(-L,-Hi,-C,w)
JB=[]
for nm in GL:
    for dr,GG in((1,GL),(-1,GS)):
        for tr in("all","with","against"): JB.append((nm,dr,tr))
EXS=("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5","thirds")
def one(a):
    nm,dr,tr=a; m,st=(GL if dr>0 else GS)[nm]; f=True if tr=="all" else ((tu if dr>0 else td) if tr=="with" else (td if dr>0 else tu)); mm=(m&elig&f).values
    pt=paths(mm,dr); n=len(pt[4])
    if n<150: return []
    i=pt[5]; sv=(st if dr>0 else -st).values; ii,jj=np.nonzero(mm); k=(ii+H+1<T)&(ii>20); ii,jj=ii[k],jj[k]
    ix=ii[:,None]+1+np.arange(H); J=jj[:,None]; o,c=Oa[ix,J],Ca[ix,J]; e=o[:,0]; at=Aa[ii,jj]
    ok=(e>0)&(at>0)&np.isfinite(c).all(1)&np.isfinite(o).all(1)&(np.abs(c/e[:,None]-1)<.6).all(1); ds=dr*(e-sv[ii,jj])[ok]/e[ok]; ua=pt[4]; ds=np.where(ds>0.15*ua,ds,np.nan); ds=np.clip(ds,.15*ua,5*ua)
    u,inv=np.unique(i,return_inverse=True); z=i<cut; cs=.0035 if dr>0 else .001; R=[]
    for bs,ks in(("atr",(.5,1,1.5,2.5,4)),("book",(1,2))):
        g=np.isfinite(ds) if bs=="book" else np.ones(n,bool)
        if g.sum()<150: continue
        p=(pt[0][g],pt[1][g],pt[2][g],pt[3][g],(ds if bs=="book" else ua)[g],i[g]); inv_=np.unique(i[g],return_inverse=True)[1]; zz=z[g]
        for k in ks:
            for hd in(1,3,5,10,20):
                keep={}
                for ex in EXS:
                    if ex=="thirds": r=(keep["1R"][0]+keep["2R"][0]+keep["tr1R"][0])/3; d=keep["tr1R"][1]
                    else: r,d=sim(p,k,ex,hd); keep[ex]=(r,d)
                    x=r-cs; q=np.bincount(inv_,x)/np.bincount(inv_); R.append((nm,"L" if dr>0 else "S",tr,bs,k,ex,hd,len(x),len(q),pf(x),pf(r-.001),pf(r-.0035),pf(r-.008),pf(x[zz]),pf(x[~zz]),q.mean()/q.std()*len(q)**.5,100*x.mean(),(x>0).mean(),d.mean()))
    return R
if __name__=="__main__":
    print("signals",{k:(int(GL[k][0].values.sum()),int(GS[k][0].values.sum())) for k in GL},f"{time.time()-T0:.0f}s",flush=True)
    with ProcessPoolExecutor(3) as e: R=sum(e.map(one,JB),[])
    q=pd.DataFrame(R,columns="sig side tr base k ex hold n days pf pf10 pf35 pf80 is oos t avg win d".split()); q.to_pickle("/dev/shm/b2/day24.pkl")
    print(len(q),"cells; share>1",round((q.pf>1).mean(),3),f"{time.time()-T0:.0f}s"); print(q.groupby(["sig","side","tr"]).pf.median().unstack([1,2]).round(2).to_string())
    z=q[(q["is"]>1.05)&(q.oos>1.05)&(q.t>1.5)].sort_values("t",ascending=False).drop_duplicates(["sig","side","tr"]).head(25); print(z.round(2).to_string(index=False))
