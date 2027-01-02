"""All book rules, neighbouring lengths, daily/weekly/4h, on the 250 real-money shares at 0.8%, holds that View 1's limits allow: 4, 12 and 20 sessions. part = argv[2]"""
import sys,re; S=sys.argv[1]; PT=int(sys.argv[2]); sys.path.insert(0,S+"/b26"); src=open(S+"/b26/own.py").read(); sys.argv=[S,S,"share","sigs"]; exec(src[:src.index("Cb=C.values")]); from lens import lens; rx=open("/dev/shm/b5/base.py").read(); exec(rx[rx.index("def paths("):rx.index("def mask(")])
lc=(lg(O),lg(Hi),lg(L),lg(C),V); al=(elig&(C>0)).values.astype(bool); MS={("d",k):m for k,m in GL.items()}; MS.update({("n",k):m for k,m in lens(*lc,cal).items()}); wk=cal.to_period("W-FRI"); last=pd.DatetimeIndex(pd.Series(cal,cal).groupby(wk).last().values); w=[getattr(x.groupby(wk),f)() for x,f in((O,"first"),(Hi,"max"),(L,"min"),(C,"last"),(V,"sum"))]
for x in w: x.index=last
lw=[lg(x) for x in w[:4]]+[w[4]]
for t_,F_ in(("wk",sigs),("wn",lens)): MS.update({(t_,k):m.reindex(cal,fill_value=False) for k,m in F_(*lw,last).items()})
rng=np.random.default_rng(7)
for z in range(60): MS["RND",str(z)]=pd.DataFrame((rng.random(C.shape)<10**rng.uniform(-3,-1.3))&(rng.random(len(cal))[:,None]<10**rng.uniform(-1.2,0)),cal,C.columns)
MS={k:m.values.astype(bool)&al for k,m in MS.items()}; TR={"all":al,"up":al&tu.values,"down":al&td.values}
def one(a):
    key,f=a; mm=MS[key]&TR[f]; N=int(mm.sum()); out=[]
    if N<60: return out
    if N>15000: mm=mm&(np.random.default_rng(3).random(mm.shape)<15000/N)
    cnt=mm.sum(1); rg=np.random.default_rng(2); c=np.zeros_like(mm)
    for d in np.flatnonzero(cnt): w=np.flatnonzero(TR[f][d]&~mm[d]); c[d,rg.choice(w,min(len(w),max(8,cnt[d])),replace=False)]=True
    p=paths(mm,1); q=paths(c,1); i=p[5]
    if len(i)<60: return out
    T3=np.array_split(np.arange(T),3)
    for hd,lim in((4,1.23),(12,1.72),(20,2.2)):
        for k in(1,2.5,4):
            for ex in("time","1.5R","3R","tr1R"):
                x=sim(p,k,ex,hd)[0]-.008; P=pf(x)
                if not P>1: continue
                y=sim(q,k,ex,hd)[0]-.008; s=pd.Series(x); g=s.groupby(i); b=g.sum().sort_values().index[-5:]; dx=g.mean(); e=(dx-pd.Series(y).groupby(q[5]).mean()).dropna(); out.append((*key,f,hd,k,ex,N,P,pf(y),pf(x[~np.isin(i,b)]),pf(dx.values),*(pf(x[(i>=t[0])&(i<=t[-1])]) for t in T3),e.mean()/e.std()*len(e)**.5,100*x.mean(),(x>0).mean(),len(dx),P>=lim))
    return out
J=[(k,f) for k in MS for f in TR][PT::4]; Z=[x for j in J for x in one(j)]; pd.DataFrame(Z,columns="tf rule trend hold k ex n pf ctl no5 one p1 p2 p3 t avg win days real".split()).to_pickle(f"/dev/shm/b5/sh2_{PT}.pkl"); print("DONE",len(J),f"{time.time()-T0:.0f}s")
