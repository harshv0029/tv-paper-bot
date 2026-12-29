"""B-2256: top 3 stocks of a morning buying / selling ranking, same-day trade. Bars: scripts/run_on_store.py arrays (cw/bars); ob/syms.json = main.NSE_FULL_UNIVERSE without ETFs. The 09:15 bar has no volume on about 80% of stock-days."""
import json,numpy as np,itertools,sys
S=json.load(open('ob/syms.json'))
def load(tf,nb):
    ix=json.load(open(f'cw/bars/{tf}.json'));t=np.load(f'cw/bars/{tf}_ts.npy',mmap_mode='r');v=np.load(f'cw/bars/{tf}_v.npy',mmap_mode='r')
    syms=[s for s in S if s in ix]; days=set()
    raw={}
    for s in syms:
        a,b=ix[s][:2]; T=np.array(t[a:b]);T=T//10**9 if T[-1]>1e17 else T; raw[s]=(T//86400,(T%86400)//60-555,np.array(v[a:b],float)); days|=set(np.unique(raw[s][0]))
    days=np.array(sorted(days)); step={'5m':5,'1h':60}[tf]
    A=np.full((len(syms),len(days),nb,5),np.nan)
    for i,s in enumerate(syms):
        d,m,x=raw[s]; k=m//step; ok=(m>=0)&(k<nb)&(m%step==0); A[i,np.searchsorted(days,d[ok]),k[ok]]=x[ok]
    return syms,days,A
def pf(x):
    x=np.asarray(x);l=-x[x<0].sum();return x[x>0].sum()/l if l else 9.99
def scores(A,c,cut):
    """c bars seen. returns dict name-> (sym,day) signed score using only bars < c and earlier days"""
    o=A[:,:,0,0];px=A[:,:,c-1,3]; tv=np.nansum(A[:,:,:c,4]*(A[:,:,:c,1]+A[:,:,:c,2]+A[:,:,:c,3])/3,axis=2)
    hist=np.full_like(tv,np.nan)
    for j in range(10,tv.shape[1]): hist[:,j]=np.nanmean(tv[:,j-10:j],axis=1)
    rv=np.where(hist>0,tv/hist,np.nan)
    pc=np.full_like(px,np.nan); pc[:,1:]=A[:,:-1,-1,3]
    chg=px/pc-1; mo=px/o-1
    rng=A[:,:,:c,1]-A[:,:,:c,2]; clv=np.where(rng>0,((A[:,:,:c,3]-A[:,:,:c,2])-(A[:,:,:c,1]-A[:,:,:c,3]))/np.where(rng>0,rng,1),0)
    flow=np.nansum(clv*A[:,:,:c,4]*A[:,:,:c,3],axis=2)
    return {'money flow Rs':flow,'money flow vs usual':np.where(hist>0,flow/hist,np.nan),'volume surge, side of move':rv*np.sign(mo),'volume surge x move':rv*mo,'day change':chg,'turnover, side of move':tv*np.sign(mo)}
def trade(A,sc,c,N,side_mode,stop,tgt,last,cost,need_vol=True):
    """side_mode follow / fade. enter open of bar c, exit stop/target (stop first) or open of bar `last`. Returns list of (day, net, gross)"""
    out=[]
    nS,nD=sc.shape
    for j in range(11,nD):
        s=sc[:,j].copy(); e=A[:,j,c,0]; bad=~(np.isfinite(s)&np.isfinite(e)&np.isfinite(A[:,j,last,0])); s[bad]=np.nan
        if np.isfinite(s).sum()<100: continue
        od=np.argsort(np.where(np.isnan(s),0,s))
        for sgn,idx in((1,od[::-1][:N]),(-1,od[:N])):
            for i in idx:
                if not np.isfinite(s[i]) or s[i]*sgn<=0: continue
                sd=sgn if side_mode=='follow' else -sgn; p=e[i]
                if stop=='OR':
                    lv=np.nanmin(A[i,j,:c,2]) if sd>0 else np.nanmax(A[i,j,:c,1]); st=max((p-lv)*sd/p,.003)
                else: st=stop/100
                r=None
                for k in range(c,last):
                    h,l,cl,op=A[i,j,k,1],A[i,j,k,2],A[i,j,k,3],A[i,j,k,0]
                    if not np.isfinite(h): continue
                    adv=(l/p-1) if sd>0 else -(h/p-1); fav=(h/p-1) if sd>0 else -(l/p-1)
                    if adv<=-st: r=min(-st,(op/p-1)*sd) if k>c else -st;break
                    if tgt and fav>=tgt*st: r=tgt*st;break
                if r is None: r=(A[i,j,last,0]/p-1)*sd
                out.append((j,r*100-cost,r*100,sgn))
    return out
def desc(o,nD,cost):
    n=[x[1] for x in o];h=[[x[1] for x in o if lo<=x[0]<hi] for lo,hi in((0,(nD+11)//2),((nD+11)//2,nD))]
    b=[x[1] for x in o if x[3]>0];s=[x[1] for x in o if x[3]<0]
    return (round(pf(n),2),round(pf(h[0]),2),round(pf(h[1]),2),len(n),round(100*np.mean(np.array(n)>0)),round(pf([x[2] for x in o]),2),round(np.mean(n),3),round(pf(b),2),round(pf(s),2))
def run(args):
    tf,c,name,mode,N=args; A=G[tf][2]; nD=A.shape[1]; last={'5m':71,'1h':6}[tf]; res=[]
    sc=scores(A,c,None)[name]
    for stop,tgt in itertools.product((.5,1,2,99,'OR'),(None,1,2,3)):
        if stop==99 and tgt: continue
        o=trade(A,sc,c,N,mode,stop,tgt,last,.17); res.append((desc(o,nD,.17),tf,c,name,mode,N,stop,tgt))
    return res
G={'5m':load('5m',75),'1h':load('1h',7)}
if __name__=='__main__':
    from multiprocessing import Pool
    for k,(s,d,A) in G.items(): print(k,A.shape,np.datetime64(int(d[0]),'D'),np.datetime64(int(d[-1]),'D'),'first-bar volume zero share',round(float(np.mean(A[:,:,0,4]==0)),3))
    names=['money flow Rs','money flow vs usual','volume surge, side of move','volume surge x move','day change','turnover, side of move']
    J=[('5m',c,n,m,3) for c in(1,3,6,12) for n in names for m in('follow','fade')]+[('1h',1,n,m,N) for n in names for m in('follow','fade') for N in(3,20)]+[('5m',c,n,'follow',20) for c in(3,6) for n in names]
    with Pool(3) as p: R=[x for r in p.map(run,J,chunksize=1) for x in r]
    json.dump(R,open('ob/res.json','w'),default=float)
    print('(PFnet,half1,half2,n,win%,PFgross,avg net%,PF buys,PF shorts)')
    for tf in('5m','1h'):
        for m in('follow','fade'):
            q=[r for r in R if r[1]==tf and r[4]==m]; print(tf,m,'cells',len(q),'>1',sum(r[0][0]>1 for r in q),'both halves>1',sum(min(r[0][1:3])>1 for r in q))
    print('PLAIN: top 3, follow, no target, exit 15:10');
    for r in R:
        if r[4]=='follow' and r[5]==3 and r[6] in(1,99) and r[7] is None and r[2] in(1,3,6): print(r)
    print('BEST');
    for tf in('5m','1h'):
        for r in sorted([r for r in R if r[1]==tf],key=lambda r:-min(r[0][1:3]))[:7]: print(r)
