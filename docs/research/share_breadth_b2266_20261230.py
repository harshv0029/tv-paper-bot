"""B-2266: the two broad-day rules of B-2265 as SHARES on the bot's 250 real-money stocks (daily store 2016-2026, 1h/4h 2024-2026, 5m/15m
from Sep-2026). Breadth = share of these stocks up or down on the bar. Rank = nearness to the 250-day high, or least overnight less daytime
gain over 63 days, both known at the close before. Entry at the next bar's open. Costs: 0.8% delivery, 0.10% same day.
Usage: STORE_BARS=dir python3 share_breadth_b2266.py <symbols.json> <out.csv> <1d|4h|1h|15m|5m>"""
import json,os,sys,time,warnings,numpy as np,pandas as pd
warnings.filterwarnings("ignore"); T0=time.time(); B=os.environ["STORE_BARS"]; U=json.load(open(sys.argv[1])); TF=sys.argv[3]
def panel(ds,adj=False):
    ix=json.load(open(f"{B}/{ds}.json")); ts=np.load(f"{B}/{ds}_ts.npy",mmap_mode="r"); v=np.load(f"{B}/{ds}_v.npy",mmap_mode="r"); a=np.load(f"{B}/{ds}_adj.npy",mmap_mode="r") if adj else None
    d={}
    for s in U:
        if s not in ix: continue
        i,j=ix[s]; x=pd.DataFrame(np.array(v[i:j,:4]),index=pd.to_datetime(np.array(ts[i:j])),columns=list("ohlc")); x=x[~x.index.duplicated()]
        if adj:
            f=pd.Series(np.array(a[i:j]),index=pd.to_datetime(np.array(ts[i:j]))); f=f[~f.index.duplicated()]/x.c; x=x.mul(f,axis=0)
        d[s]=x
    return {k:pd.DataFrame({s:x[k] for s,x in d.items()}).sort_index() for k in "ohlc"}
D=panel("1d",True); full=D["c"].notna().sum(axis=1)>=60; D={k:x[full] for k,x in D.items()}
R=D["c"].pct_change(fill_method=None); N=D["o"]/D["c"].shift()-1; I=D["c"]/D["o"]-1; N=N.where(N.abs()<.35)
HI=D["c"]/D["h"].rolling(250,min_periods=200).max(); NG=(N.rolling(63).sum()-I.rolling(63).sum())
if TF=="1d": P=D; day=P["c"].index.normalize(); hi,ng=HI,NG
else:
    P=panel({"4h":"1h"}.get(TF,TF))
    if TF=="4h":
        g=P["c"].index; b=g.normalize()+pd.to_timedelta(np.where(g.hour*60+g.minute<13*60+15,555,795),unit="m")
        P={"o":P["o"].groupby(b).first(),"h":P["h"].groupby(b).max(),"l":P["l"].groupby(b).min(),"c":P["c"].groupby(b).last()}
    keep=P["c"].notna().sum(axis=1)>=60; P={k:x[keep] for k,x in P.items()}; day=P["c"].index.normalize(); dd=pd.DatetimeIndex(D["c"].index.normalize())
    pos=dd.searchsorted(day,"left")-1  # last daily close before this day
    hi,ng=(pd.DataFrame(np.where(pos[:,None]>=0,z.reindex(columns=P["c"].columns).values[np.maximum(pos,0)],np.nan),P["c"].index,P["c"].columns) for z in(HI,NG))
o,h,l,c=(P[k] for k in "ohlc"); r=c.pct_change(fill_method=None); r=r.where(r.abs()<.35); n=r.notna().sum(axis=1).clip(lower=1); up,dn=(r>0).sum(axis=1)/n,(r<0).sum(axis=1)/n
pc=c.shift(); tr=np.fmax(h-l,np.fmax((h-pc).abs(),(l-pc).abs())); atr=tr.rolling(14).mean(); cal=c.index; T=len(cal)
Oa,Ha,La,Ca,Aa=(x.values for x in(o,h,l,c,atr)); dv=day.values; per=int(np.median(pd.Series(1,cal).groupby(day).sum())); endbar=np.searchsorted(dv,dv,"right")-1
def fresh(w,k): w=w.fillna(False).astype(bool); return (w&~(w.astype(int).shift().rolling(k,min_periods=1).max().fillna(0)>0)).values
FR=5 if TF=="1d" else 5*per
EV={f"up{int(100*t)}":fresh(up>=t,FR) for t in(.8,.85,.9)}; EV.update({f"down{int(100*t)}x2":fresh((dn>=t)&(dn.shift()>=t),FR) for t in(.65,.7,.75)}); EV["any"]=np.arange(T)%(10*per)==0
def pick(ev,top):
    w=EV[ev]; m=np.zeros((T,c.shape[1]),bool); z=(hi if ev.startswith("up") else -ng).where((atr>0)).values
    if top==0: m[w]=(atr>0).values[w]; return m
    for i in np.flatnonzero(w):
        k=np.flatnonzero(np.isfinite(z[i]))
        if len(k)>=60: m[i,k[np.argsort(-z[i,k])[:top]]]=1
    return m
def paths(m,H):
    i,j=np.nonzero(m); k=i+H+1<T; i,j=i[k],j[k]; ix=i[:,None]+1+np.arange(H); q=[A[ix,j[:,None]] for A in(Oa,Ha,La,Ca)]
    e=q[0][:,0]; a=Aa[i,j]; ok=(e>0)&(a>0)&np.isfinite(q[3]).all(1)&np.isfinite(q[0]).all(1)&(np.abs(q[3]/e[:,None]-1)<.6).all(1)
    return [x[ok]/e[ok][:,None]-1 for x in q]+[(a/e)[ok],i[ok]]
def sim(pt,k,ex,hd):
    O,Hh,L,C,a,ts=pt; m=len(a); R0=k*a; st=-R0.copy(); res=np.full(m,np.nan); best=np.zeros(m); d=np.zeros(m); tg={"1R":1,"1.5R":1.5,"2R":2,"3R":3}.get(ex)
    last=np.minimum(hd-1,endbar[ts+1]-(ts+1)) if sd else np.full(m,hd-1)
    for j in range(min(hd,O.shape[1])):
        q=np.isnan(res)&(L[:,j]<=st); res[q]=np.minimum(st,O[:,j])[q]; d[q]=j+1
        if tg: q=np.isnan(res)&(Hh[:,j]>=tg*R0); res[q]=np.maximum(tg*R0,O[:,j])[q]; d[q]=j+1
        q=np.isnan(res)&(last==j); res[q]=C[q,j]; d[q]=j+1
        best=np.maximum(best,C[:,j])
        if ex=="trA": st=np.maximum(st,best-R0)
        elif ex=="tr1R": st=np.where(best>=R0,np.maximum(st,best-R0),st)
        elif ex in("tr2","tr5"): st=np.maximum(st,best-int(ex[2])/100)
        elif ex=="be.5": st=np.where(best>=.5*R0,np.maximum(st,0),st)
        elif ex=="be1": st=np.where(best>=R0,np.maximum(st,0),st)
    return res,d
def pf(x):
    b=-x[x<0].sum(); return x[x>0].sum()/b if b>0 else np.nan
if __name__=="__main__":
    print(TF,c.shape,cal[0].date(),cal[-1].date(),{k:int(w.sum()) for k,w in EV.items()}); rows=[]; yr=cal.year.values
    modes=[(False,x*per) for x in(1,3,5,10,15,20)] if TF!="1d" else [(False,x) for x in(2,3,5,10,15,20)]+[(True,1)]
    if TF!="1d": modes=[(True,per)]+(modes[1:4] if TF in("5m","15m") else modes)
    for ev in EV:
        for top in(5,10,20,0):
            m=pick(ev,top); pts={}
            for sd,hd in modes:
                pt=paths(m,hd)
                if len(pt[4])<20: continue
                for k in(.5,1,1.5,2.5,4):
                    for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                        g,dd_=sim(pt,k,ex,hd); y=yr[pt[5]]; x=g-(.001 if sd else .008); days=len(np.unique(pt[5])); z=pd.Series(x).groupby(pt[5]).mean()
                        rows.append((TF,ev,top,"same day" if sd else "delivery",k,ex,hd if TF=="1d" else hd//per,len(x),days,pf(x),pf(g-.0035),pf(x[y<=2020]),pf(x[(y>2020)&(y<2024)]),pf(x[y>=2024]),z.mean()/z.std()*days**.5,100*x.mean(),100*(x>0).mean()))
    pd.DataFrame(rows,columns="tf event top product k exit hold n days pf pf35 pf1620 pf2123 pf2426 t avg win".split()).round(3).to_csv(sys.argv[2],index=False); print(len(rows),f"{time.time()-T0:.0f}s")
