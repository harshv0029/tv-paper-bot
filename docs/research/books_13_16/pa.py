"""Book 14 (Eykyn, Price Action Trading): reversals and breakouts at yesterday's / pivot levels, Fibonacci pullbacks, Oops, inside day, gaps, wedges,
third time through. Same-day trades on 250 shares + NIFTYBEES, BANKBEES. Signal at a candle's close, in at the next open, out 15:15 at the latest.
Stop checked before target in every candle. Usage: pa.py <tf 5m|15m|1h>"""
import sys,glob,json,time,numpy as np,pandas as pd,warnings; warnings.filterwarnings("ignore"); T0=time.time(); TF=sys.argv[1]; MIN={"5m":5,"15m":15,"1h":60}[TF]
C="/home/user/tv-paper-bot/.market_data_cache/"; syms=set(json.load(open("../ob/syms.json")))|{"NIFTYBEES.NS","BANKBEES.NS"}; f=[]
for p in sorted(glob.glob(f"{C}{TF}__*.csv.gz")):
    d=pd.read_csv(p,usecols=["sym","ts","o","h","l","c","v"]); f.append(d[d.sym.isin(syms)])
d=pd.concat(f).drop_duplicates(["sym","ts"]); t=d.ts+19800; d["day"]=t//86400; d["m"]=(t%86400)//60-555; d=d[(d.m>=0)&(d.m<375)&(d.o>0)]; d["k"]=d.m//MIN; NB=375//MIN+(375%MIN>0)
g=d.groupby(["sym","day"]); key=g.ngroup(); G=g.size().reset_index(); R=len(G); A={}
for x in "ohlc": a=np.full((R,NB),np.nan); a[key.values,d.k.values]=d[x].values; A[x]=a
ok=np.isfinite(A["c"]).sum(1)>=NB*.9
for x in "ohlc": A[x]=pd.DataFrame(A[x]).ffill(axis=1).values if x=="c" else A[x]
c=A["c"]; o,h,l=(np.where(np.isfinite(A[x]),A[x],c) for x in "ohl")
G["H"]=np.nanmax(h,1);G["L"]=np.nanmin(l,1);G["C"]=c[:,-1];G["O"]=o[:,0]; s=G.sym
p1,p2={k:G.groupby("sym")[k].shift(1).values for k in"HLCO"},{k:G.groupby("sym")[k].shift(2).values for k in"HLCO"}
tr=np.maximum(G.H-G.L,np.maximum((G.H-p1["C"]).abs(),(G.L-p1["C"]).abs())); atr=tr.groupby(s).transform(lambda x:x.rolling(10,min_periods=5).mean().shift()).values
ok&=np.isfinite(atr)&np.isfinite(p2["C"])&(np.abs(G.O.values/p1["C"]-1)<.15); print(TF,"days x shares",R,"usable",ok.sum(),f"{time.time()-T0:.0f}s",flush=True)
for n in("o","h","l","c"): globals()[n]=globals()[n][ok]
p1={k:v[ok] for k,v in p1.items()};p2={k:v[ok] for k,v in p2.items()};atr=atr[ok];G=G[ok].reset_index(drop=True);R=len(G); isx=G.sym.isin(["NIFTYBEES.NS","BANKBEES.NS"]).values; dday=G.day.values
P=(p1["H"]+p1["L"]+p1["C"])/3; LV={"YH":p1["H"],"YL":p1["L"],"P":P,"R1":2*P-p1["L"],"S1":2*P-p1["H"],"R2":P+p1["H"]-p1["L"],"S2":P-p1["H"]+p1["L"],"DBYH":p2["H"],"DBYL":p2["L"]}
rg=h-l; body=c-o; br=pd.DataFrame(rg).rolling(20,min_periods=5,axis=1).mean().values if TF!="1h" else np.repeat((atr/3)[:,None],NB,1); br=np.where(np.isfinite(br),br,(atr/ (6 if TF=="5m" else 4))[:,None])
def sh(x,n=1): y=np.full_like(x,np.nan,dtype=float); y[:,n:]=x[:,:-n]; return y
ih=np.maximum.accumulate(h,1); il=np.minimum.accumulate(l,1); a=atr[:,None]; tol=.05*a; W=np.nan_to_num; B=lambda z:np.nan_to_num(z,nan=0).astype(bool)
# ---- reversal shapes: (fires, extreme used by the stop) for a short; the long is the mirror
def shapes(o,h,l,c):
    rg=h-l; bo=c-o; up1=sh(bo)>.55*sh(rg); big=rg>1.1*br; big1=sh(rg)>1.1*br
    S={"thrust":((h-np.maximum(o,c))>.6*rg)&big, "twobar":up1&(bo<-.55*rg)&big1&(rg>.9*br)&(c<sh(o)+.25*sh(rg)),
       "doji":(sh(bo,2)>.5*sh(rg,2))&(sh(rg,2)>br)&(np.abs(sh(bo))<.25*sh(rg))&(bo<-.5*rg)&(c<sh(l))}
    S["any3"]=S["thrust"]|S["twobar"]|S["doji"]; return S
hi3=np.fmax(h,np.fmax(sh(h),sh(h,2))); lo3=np.fmin(l,np.fmin(sh(l),sh(l,2)))
SS=shapes(o,h,l,c); SL=shapes(-o,-l,-h,-c); Sg={}   # name -> (long mask, short mask, long stop, short stop)
grp={"YHL":(["YL"],["YH"]),"pivots":(["S1","S2","P"],["R1","R2","P"]),"alllev":(["YL","S1","S2","P","DBYL","YH"],["YH","R1","R2","P","DBYH","YL"])}
def at(levels,lo):   # the last three candles pierced a level and the close is back on its side
    m=np.zeros_like(c,bool)
    for v in levels: L=LV[v][:,None]; m|=((lo3<=L+tol)&(c>L)) if lo else ((hi3>=L-tol)&(c<L))
    return m
for sn in SS:
    for gn,(ls,hs) in grp.items(): Sg[f"{sn}@{gn}"]=(SL[sn]&at(ls,1),SS[sn]&at(hs,0),lo3-tol*.4,hi3+tol*.4)
    Sg[f"{sn}@dayext"]=(SL[sn]&(lo3<=il),SS[sn]&(hi3>=ih),lo3-tol*.4,hi3+tol*.4); Sg[f"{sn}@nowhere"]=(SL[sn],SS[sn],lo3-tol*.4,hi3+tol*.4)
# ---- break of a level (third time through / wedge)
def brk(level,long):
    L=level if level.ndim==2 else level[:,None]; return (c>L)&(sh(c)<=L) if long else (c<L)&(sh(c)>=L)
rh,rl=sh(pd.DataFrame(h).rolling(12 if TF=="5m" else 6,axis=1).max().values),sh(pd.DataFrame(l).rolling(12 if TF=="5m" else 6,axis=1).min().values); nt=12 if TF=="5m" else 6
th=sum(W(sh(h,i)>=rh-tol).astype(int) for i in range(1,nt+1)); tl=sum(W(sh(l,i)<=rl+tol).astype(int) for i in range(1,nt+1)); tight=(rh-rl)<.5*a
Sg["ttt"]=(brk(rh,1)&(th>=2)&tight,brk(rl,0)&(tl>=2)&tight,(rh+rl)/2,(rh+rl)/2); Sg["ttt_failed"]=((lo3<rl)&(tl>=2)&(c>rl)&(c>o)&tight,(hi3>rh)&(th>=2)&(c<rh)&(c<o)&tight,lo3-tol*.4,hi3+tol*.4)
hl=(l>=sh(l))&(sh(l)>=sh(l,2))&(sh(l,2)>=sh(l,3)); lh=(h<=sh(h))&(sh(h)<=sh(h,2))&(sh(h,2)<=sh(h,3))
for gn,(ls,hs) in {"YHL":(["YH"],["YL"]),"alllev":(["YH","R1","P","DBYH"],["YL","S1","P","DBYL"])}.items():
    ml,ms=np.zeros_like(c,bool),np.zeros_like(c,bool)
    for v in ls: ml|=brk(LV[v],1)&B(sh(hl.astype(float)))
    for v in hs: ms|=brk(LV[v],0)&B(sh(lh.astype(float)))
    Sg[f"wedge@{gn}"]=(ml,ms,sh(lo3),sh(hi3))
Sg["break@YHL"]=(brk(LV["YH"],1),brk(LV["YL"],0),LV["YH"][:,None]-4*tol,LV["YL"][:,None]+4*tol); Sg["pivotcross"]=(brk(P,1),brk(P,0),P[:,None]-4*tol,P[:,None]+4*tol)
# ---- Fibonacci pullback inside today's move
for nm,lo_,hi_ in(("fib382",.33,.45),("fib500",.45,.57),("fib618",.57,.70)):
    mv=ih-il; iu=pd.DataFrame(h).values; ah=np.maximum.accumulate(np.where(h>=ih,np.arange(NB),0),1); al=np.maximum.accumulate(np.where(l<=il,np.arange(NB),0),1)
    pu=(ih-lo3)/mv; pd_=(hi3-il)/mv; B_=mv>.6*a
    Sg[nm]=(B_&(ah>al)&(pu>=lo_)&(pu<hi_)&(c>o)&(c>sh(h)),B_&(al>ah)&(pd_>=lo_)&(pd_<hi_)&(c<o)&(c<sh(l)),ih-mv*(hi_+.08),il+mv*(hi_+.08))
# ---- openings
O0=o[:,:1]; YH,YL,YC=(LV["YH"][:,None],LV["YL"][:,None],p1["C"][:,None]); inside=((p1["H"]<=p2["H"])&(p1["L"]>=p2["L"]))[:,None]; nar=((p1["H"]-p1["L"])<.6*atr)[:,None]; gap=(O0-YC)/a
Sg["oops"]=((O0<YL)&brk(LV["YL"],1),(O0>YH)&brk(LV["YH"],0),il-tol*.4,ih+tol*.4); Sg["oops_far"]=((O0<YL-.25*a)&brk(LV["YL"],1),(O0>YH+.25*a)&brk(LV["YH"],0),il-tol*.4,ih+tol*.4)
Sg["insideday"]=(inside&brk(LV["YH"],1),inside&brk(LV["YL"],0),(YH+YL)/2,(YH+YL)/2); Sg["narrowday"]=(nar&brk(LV["YH"],1),nar&brk(LV["YL"],0),(YH+YL)/2,(YH+YL)/2)
f0=np.zeros_like(c,bool); f0[:,0]=True
for g1,g2 in((.1,.3),(.3,.6),(.6,1.0),(1.0,9)):
    u,dn_=(gap>=g1)&(gap<g2),(gap<=-g1)&(gap>-g2); Sg[f"gapclose{g1}"]=(f0&dn_&(c>o),f0&u&(c<o),il-tol,ih+tol); Sg[f"gapfollow{g1}"]=(f0&u&(c>o),f0&dn_&(c<o),il-tol,ih+tol)
last=NB-2 if TF!="1h" else NB-1   # the 15:15 exit
def sim(m,side,st0,win,first):
    m=B(m)&np.isfinite(st0); k=np.arange(NB); a_,b_=win; mm=k*MIN+MIN; m=m&(mm>=a_)&(mm<=b_)&(k<last-1)
    if first: m=m&(np.cumsum(m,1)==1)
    r,q=np.nonzero(m); e=o[r,q+1]; dist=side*(e-np.broadcast_to(st0,c.shape)[r,q]); z=(dist>.0008*e)&(dist<.9*atr[r]); r,q,e,dist=r[z],q[z],e[z],dist[z]; n=len(r)
    J=q[:,None]+1+np.arange(NB); v=J<=last-1; J=np.minimum(J,last-1); rr=r[:,None]
    fa=side*(np.where(side>0,h[rr,J],l[rr,J])-e[:,None]); ad=side*(np.where(side>0,l[rr,J],h[rr,J])-e[:,None]); cl=side*(c[rr,J]-e[:,None]); op=side*(o[rr,J]-e[:,None]); return r,q,e,dist,fa,ad,cl,op,v
def run(D,k,ex):
    r,q,e,dist,fa,ad,cl,op,v=D; n=len(r); R_=k*dist; st=-R_.copy(); tg={"1R":1,"1.5R":1.5,"2R":2,"3R":3,"4R":4}.get(ex); res=np.full(n,np.nan); best=np.zeros(n); hd=np.zeros(n)
    for j in range(v.shape[1]):
        w=np.isnan(res)&v[:,j]
        if not w.any(): break
        x=w&(ad[:,j]<=st); res[x]=np.minimum(st,op[:,j])[x] if j else st[x]; hd[x]=j+1
        if tg: x=np.isnan(res)&w&(fa[:,j]>=tg*R_); res[x]=(tg*R_)[x]; hd[x]=j+1
        best=np.where(w,np.maximum(best,cl[:,j]),best)
        if ex=="be1": st=np.where(best>=R_,np.maximum(st,0),st)
        elif ex=="tr1R": st=np.where(best>=R_,np.maximum(st,best-R_),st)
        elif ex=="trA": st=np.maximum(st,best-R_)
        en=np.isnan(res)&w&(~v[:,j+1] if j+1<v.shape[1] else True); res[en]=cl[en,j]; hd[en]=j+1
    return res/e,hd*MIN
def pf(x): L=-x[x<0].sum(); return x[x>0].sum()/L if L>0 else np.nan
ud=np.sort(np.unique(dday)); mid=ud[len(ud)//2]; out=[]
for nm,(ml,ms,sl,ss) in Sg.items():
    for side,m,st0 in((1,ml,sl),(-1,ms,ss)):
        for wn,win in {"all":(0,330),"am":(0,120),"mid":(120,240),"pm":(240,330)}.items():
            if nm.startswith("gap") and wn!="all": continue
            D=sim(m,side,st0,win,True); 
            for un,uu in(("shares",~isx),("index",isx)):
                z=uu[D[0]]; DD=tuple(x[z] for x in D)
                if len(DD[0])<(60 if un=="shares" else 20): continue
                for k in(.5,1,1.5,2.5):
                    for ex in("eod","1R","1.5R","2R","3R","4R","be1","tr1R","trA"):
                        x,hd=run(DD,k,ex); dd=dday[DD[0]]; i=dd<mid; cs=.0005 if un=="index" else .001; y=x-cs; gd=pd.Series(y).groupby(dd).mean()
                        out.append((TF,un,nm,"L" if side>0 else "S",wn,k,ex,len(y),len(gd),pf(y),pf(x-.0035),pf(x-.008),pf(y[i]),pf(y[~i]),(y>0).mean(),100*y.mean(),hd.mean(),gd.mean()/gd.std()*len(gd)**.5,pf(gd.sort_values().values[:-5])))
q=pd.DataFrame(out,columns="tf uni sig side win k ex n days pf pf35 pf80 is oos hit avg mins t m5".split()); q.to_pickle(f"/dev/shm/bk/pa_{TF}.pkl"); print(TF,len(q),"cells share>1 at 0.10%",round((q.pf>1).mean(),3),"at 0.35%",round((q.pf35>1).mean(),3),"at 0.8%",round((q.pf80>1).mean(),3),f"{time.time()-T0:.0f}s")
