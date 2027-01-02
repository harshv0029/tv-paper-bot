"""Books' own exits and neighbouring lengths. usage: own.py S fut|share lens|sigs"""
import sys; S,MK,WH=sys.argv[1:4]; sys.path.insert(0,S+"/b26"); from sigb import sigs; from lens import lens; import multiprocessing as mp
src=open("/dev/shm/b5/base.py").read().replace('"sp.pkl"','"/dev/shm/b5/sp.pkl"')
if MK=="fut": exec(src); A=ATR; COST=(.001,); SD=(1,-1)
else:
    import glob,json,time,numpy as np,pandas as pd,warnings; warnings.filterwarnings("ignore"); T0=time.time(); H=20
    C_="/home/user/tv-paper-bot/.market_data_cache/"; U=set(json.load(open(S+"/ob/syms.json"))); d=pd.concat([x[x.sym.isin(U)] for x in(pd.read_csv(f) for f in sorted(glob.glob(C_+"1d__*.csv.gz")))]); tc="ts" if "ts" in d else "date"
    d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P=lambda k:(d[k]*r).groupby([d.ts,d.sym]).last().unstack(); O,Hi,L,C=(P(k) for k in"ohlc"); V=d.groupby(["ts","sym"]).v.last().unstack(); ok=C.notna().sum(axis=1)>100; O,Hi,L,C,V=(x[ok] for x in(O,Hi,L,C,V)); cal=C.index; pc=C.shift(); A=(np.fmax(Hi,pc)-np.fmin(L,pc)).rolling(14).mean(); elig=C.notna()&(A>0); Oa,Ha,La,Ca,Aa=(x.values for x in(O,Hi,L,C,A)); T=len(cal); SD=(1,)
    exec(src[src.index("def pf("):src.index("def mask(")])
COST={"fut":.001,"share":.008}[MK]; lg=np.log; F=sigs if WH=="sigs" else lens; GL=F(lg(O),lg(Hi),lg(L),lg(C),V,cal); GS=F(-lg(O),-lg(L),-lg(Hi),-lg(C),V,cal,-1)
S50=C.rolling(50).mean(); tu=((C>S50)&(S50>S50.shift(10))); td=((C<S50)&(S50<S50.shift(10))); M10=C.rolling(10).mean(); yr=cal.year.values; Y=sorted(set(yr))[1:]; print(MK,WH,C.shape,cal[0].date(),cal[-1].date(),f"{time.time()-T0:.0f}s",flush=True)
Cb=C.values; M1=M10.values
def paths(m,dr,opp):
    i,j=np.nonzero(m); k=(i+H+1<T)&(i>20); i,j=i[k],j[k]; ix=i[:,None]+1+np.arange(H); jj=j[:,None]; o,h,l,c=Oa[ix,jj],Ha[ix,jj],La[ix,jj],Ca[ix,jj]; e=o[:,0]; a=Aa[i,j]; q=e[:,None]
    ok=(e>0)&(a>0)&np.isfinite(c).all(1)&np.isfinite(o).all(1)&(np.abs(c/q-1)<.6).all(1)&(np.abs(e/Ca[i,j]-1)<.25); f=lambda x:(dr*(x/q-1))[ok]
    ib=i[:,None]-2+np.arange(H+2); w=f((La if dr>0 else Ha)[ib,jj]) # worst of bars i-2..i+H-1 ; column z+1 = the bar before holding day z
    w1=w[:,2-0:][:, :H] if False else w[:,2:2+H]; w3=np.minimum(np.minimum(w[:,0:H],w[:,1:H+1]),w[:,2:H+2])
    ma=(dr*(Ca-M1)<0)[ix,jj][ok]; op=opp[ix,jj][ok]
    return f(o),f(h if dr>0 else l),f(l if dr>0 else h),f(c),(a/e)[ok],i[ok],w1,w3,ma,op,j[ok]
def sim(p,k,ex,hd):
    O,B,W,C,a,_,w1,w3,ma,op,_j=p; n=len(a); R=k*a; st=-R.copy(); res=np.full(n,np.nan); d=np.full(n,hd); got=np.zeros(n); sz=np.ones(n); add=np.zeros(n); ad=np.zeros(n); xo=np.zeros(n,bool)
    for z in range(hd):
        o_=np.isnan(res)
        if ex in("opp","ma10"): h=o_&xo; res[h]=O[h,z]; d[h]=z; o_&=~h
        if ex in("bar1","bar3","half2bar") and z>0:
            tr=(w1 if ex!="bar3" else w3)[:,z]; u=o_ if ex!="half2bar" else o_&(sz<1); st=np.where(u,np.maximum(st,np.minimum(tr,O[:,z])),st)
        h=o_&(W[:,z]<=st); px=np.minimum(st,O[:,z]) if z else st; res[h]=px[h]; d[h]=z+1; o_=o_&~h
        if ex=="half1be": h=o_&(sz==1)&(B[:,z]>=R); got[h]=.5*R[h]; sz[h]=.5; st[h]=0
        elif ex=="half2bar": h=o_&(sz==1)&(B[:,z]>=2*R); got[h]=R[h]; sz[h]=.5
        elif ex=="half2be": h=o_&(sz==1)&(B[:,z]>=2*R); got[h]=R[h]; sz[h]=.5; st[h]=0
        elif ex in("add1","add1be"):
            h=o_&(ad==0)&(B[:,z]>=R); add[h]=np.maximum(R,O[:,z])[h]; ad[h]=1
            if ex=="add1be": st[h]=0
        if ex=="opp": xo|=op[:,z]
        elif ex=="ma10": xo|=ma[:,z]
    h=np.isnan(res); res[h]=C[h,hd-1]
    if ex.startswith("half"): return got+sz*res,d,1.
    if ex.startswith("add"): return res+ad*(res-add),d,1+ad
    return res,d,1.
EX=["time","half1be","half2be","half2bar","bar1","bar3","opp","ma10","add1","add1be"]; rng0=np.random.default_rng(1); al=(elig&(C>0)).values.astype(bool); TR={"all":np.ones_like(al),"up":tu.values.astype(bool),"down":td.values.astype(bool)}
def job(a):
    nm,dr,f=a; g=GL if dr>0 else GS; mm=(g[nm]&elig.astype(bool)).values&TR[f]; opp=(GS if dr>0 else GL)[nm].values; out=[]
    if mm.sum()<200: return out
    if mm.sum()>40000: mm=mm&(np.random.default_rng(3).random(mm.shape)<40000/mm.sum())
    p=paths(mm,dr,opp); i=p[5]
    if len(i)<200: return out
    y=yr[i]; cnt=mm.sum(1); rng=np.random.default_rng(2); c=np.zeros_like(mm)
    for d in np.flatnonzero(cnt):
        w=np.flatnonzero(al[d]&TR[f][d]&~mm[d]); c[d,rng.choice(w,min(len(w),max(10,cnt[d])),replace=False)]=True
    q=paths(c,dr,opp); dd=pd.Series(i)
    for hd in(5,10,20):
        for k in(1.5,2.5,4):
            for ex in EX:
                r,d,u=sim(p,k,ex,hd); x=r-COST*u; rc,_,uc=sim(q,k,ex,hd); xc=rc-COST*uc
                by=[pf(x[y==z]) for z in Y]; bd=pd.Series(x).groupby(i).sum().sort_values(); keep=~np.isin(i,bd.index[-5:]); one=pd.Series(x).groupby(i).mean().values; t3=np.array_split(np.arange(T),3); dx=pd.Series(x).groupby(i).mean(); e=(dx-pd.Series(xc).groupby(q[5]).mean()).dropna()
                out.append((nm,dr,f,hd,k,ex,len(x),pf(x),*(pf(x[(i>=t[0])&(i<=t[-1])]) for t in t3),pf(x[keep]),pf(one),pf(xc),e.mean()/e.std()*len(e)**.5,sum(b>1 for b in by if b==b),len(by),(x>0).mean(),100*x.mean(),d.mean()))
    return out
J=[(n,dr,f) for n in GL for dr in SD for f in("all","up","down")]
with mp.get_context("fork").Pool(2) as po: Q=[x for o in po.imap_unordered(job,J) for x in o]
q=pd.DataFrame(Q,columns="rule dr trend hold k ex n pf p1 p2 p3 no5 one ctl t yrs ny win avg d".split()); q.to_pickle(f"/dev/shm/b5/own_{MK}_{WH}.pkl"); print("cells",len(q),f"{time.time()-T0:.0f}s"); print(q.groupby(["dr","ex"]).pf.agg(["median",lambda x:(x>1).mean()]).round(2).T.to_string())
