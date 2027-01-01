"""Books 58 (Goodwin) and 44 (Angell): their coded rules on NIFTY and BANKNIFTY, daily candles 2008-2026, 0.05% cost. Every rule also with a stop of
k x ATR14 (the books use none). A same-day trade whose stop and entry are both inside the day's range counts as stopped (the order is unknown)."""
import numpy as np,pandas as pd,itertools,json,warnings; warnings.filterwarnings("ignore")
C="/home/user/tv-paper-bot/.market_data_cache/"; I=pd.read_csv(C+"idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I["date"] if I["date"].dtype==object else I["date"],errors="coerce")
def one(s): d=I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); d=d[(d.o>0)&(d.h>=d.l)&(d.c>0)]; return d
pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9); K=(.5,1,1.5,2.5,4,None); R=[]
vix=one("^INDIAVIX").c; tnx=one("^TNX").c; inr=one("INR=X").c; px=pd.read_pickle(S+"/ad.pkl") if False else None
for u,s in(("NIFTY","^NSEI"),("BANKNIFTY","^NSEBANK")):
    d=one(s); d=d[(d.h-d.l)/d.c>.0005]; o,h,l,c=d.o,d.h,d.l,d.c; n=len(d); r=h-l; sh=lambda x,k=1:x.shift(k); pct=lambda p:c*p/100
    pc=sh(c); atr=pd.concat([r,(h-pc).abs(),(l-pc).abs()],axis=1).max(axis=1).rolling(14).mean(); dow=pd.Series(d.index.dayofweek+1,d.index)
    O,H,L,Cc,A=(x.values for x in(o,h,l,c,atr)); HI=lambda x,k:x.rolling(k).max(); LO=lambda x,k:x.rolling(k).min()
    def day(name,sig,side,trig,ok=None):    # entry next day at a stop price (None = open), out at that day's close
        t=sig.fillna(False).values.astype(bool); tr=None if trig is None else trig
        for k in K:
            x=[];dt_=[]
            for i in np.flatnonzero(t[:-1]):
                if i<30: continue
                j=i+1; p=O[j] if tr is None else tr(i,j)
                if p is None or not np.isfinite(p): continue
                p=max(p,O[j]) if side>0 else min(p,O[j])
                if (H[j]<p) if side>0 else (L[j]>p): continue
                st=None if k is None else p-side*k*A[i]; g=side*(Cc[j]/p-1)
                if st is not None and ((L[j]<=st) if side>0 else (H[j]>=st)): g=side*(st/p-1)
                x.append(g-.0005);dt_.append(d.index[j].year)
            add(name,side,"1d",k,x,dt_)
    def hold(name,sig,side,mode,days,exitsig=None,trig=None):   # mode close: in at the signal's close; stop: next day at trig
        t=sig.fillna(False).values.astype(bool); ex=None if exitsig is None else exitsig.fillna(False).values.astype(bool)
        for k in K:
            x=[];dt_=[];free=0
            for i in np.flatnonzero(t):
                if i<30 or i<free or i+2>=n: continue
                if mode=="close": p=Cc[i]; b=i+1
                else:
                    b=i+1; p=trig(i,b); p=max(p,O[b]) if side>0 else min(p,O[b])
                    if (H[b]<p) if side>0 else (L[b]>p): continue
                st=None if k is None else p-side*k*A[i]; g=None; e=min(n-1,i+(days if days else 250))
                for q in range(b,e+1):
                    if st is not None and ((L[q]<=st) if side>0 else (H[q]>=st)): f=(min(st,O[q]) if side>0 else max(st,O[q])) if q>b or mode=="close" else st; g=side*(f/p-1); break
                    if ex is not None and ex[q]: g=side*(Cc[q]/p-1); break
                if g is None: g=side*(Cc[e]/p-1); q=e
                x.append(g-.0005);dt_.append(d.index[i].year); free=q+1
            add(name,side,f"{days or 'sig'}",k,x,dt_)
    def add(name,side,hd,k,x,y):
        if len(x)<15: return
        x=np.array(x);y=np.array(y); m=y<2018; R.append((u,name,"L" if side>0 else "S",hd,k or 0,len(x),pf(x),pf(x[m]) if m.any() else np.nan,pf(x[~m]) if (~m).any() else np.nan,(x>0).mean(),100*x.mean(),100*x.min(),pf(np.sort(x)[:-3]) if len(x)>20 else np.nan))
    ch=c.diff(); up,dn=ch.clip(lower=0),(-ch).clip(lower=0); rs=100-100/(1+up.ewm(alpha=1/8,adjust=False).mean()/dn.ewm(alpha=1/8,adjust=False).mean()); xa=lambda v:(rs>v)&(sh(rs)<=v); xb=lambda v:(rs<v)&(sh(rs)>=v)
    hold("RSI8 up through 30, out below 65",xa(30),1,"close",None,xb(65)); w=tnx.reindex(d.index,method="ffill"); wf=-w; good=(wf>wf.rolling(200).mean()); hold("RSI8 up through 40 with falling US 10-year yield, out below 75",xa(40)&good,1,"close",None,xb(75)|~good)
    v=vix.reindex(d.index).ffill(); vm=v.rolling(40).mean(); hold("VIX 2 points over its 40-day mean: buy index",(v>vm+2)&~(sh(v)>sh(vm)+2),1,"close",10,v<vm); hold("VIX 2 points under its 40-day mean: sell index",(v<vm-2)&~(sh(v)<sh(vm)-2),-1,"close",10,v>vm)
    fr=pd.Series(d.index.to_period("W"),d.index); wk=fr!=fr.shift(-1); ty=w[wk]; fx=(1/inr).reindex(d.index,method="ffill")[wk]; cr=((ty>ty.shift(1).rolling(10).max())&(fx<fx.shift(1).rolling(8).min())).reindex(d.index).fillna(False); hold("crash filter: US yield 10-week high and rupee 8-week low: sell",cr,-1,"close",20); hold("crash filter, 40 days",cr,-1,"close",40)
    for nm,day_ in(("monthly expiry",3),):
        last=pd.Series(d.index,d.index).groupby([d.index.year,d.index.month]).apply(lambda q:[z for z in q if z.dayofweek==(3 if z<pd.Timestamp("2025-09-01") else 1)][-1:] ); pos=[d.index.get_loc(z[0]) for z in last if z]; m5=pd.Series(False,d.index); m5.iloc[[p-5 for p in pos if p>=5]]=True; av=sh(r.rolling(3).mean())
        hold("odd range 5 days before expiry: buy to expiry",m5&((r<.7*av)|(r>1.4*av)),1,"close",5); hold("5 days before expiry: buy to expiry, every month",m5,1,"close",5)
    hold("D1 big down Friday at a 10-day low: sell to Monday's close",(dow==5)&(o>c)&(r>sh(r))&(c<sh(LO(c,10))),-1,"close",1)
    hold("D2 down Monday: buy for Tuesday",(dow==1)&(c<sh(c))&(c<c.rolling(10).mean()),1,"close",1); hold("D3 wide up Tuesday, 4-day high close: sell",(dow==2)&(r>sh(HI(r,3)))&(c>sh(HI(c,4)))&(l<sh(l)),-1,"stop",3,None,lambda i,j:O[j]*.9995)
    day("D4 reaction day breakout",(c<sh(LO(c,3)))&(c<o)&(sh(h)-h<pct(.7))&(sh(h)>sh(HI(h,3),2)),1,lambda i,j:H[i]); rv,hv,lv=r.values,h.values,l.values
    day("D5 pick up the plunger",(sh(h,2)<sh(l,5))&(h>sh(HI(h,2)))&(c<o),1,lambda i,j:O[j]+.45*min(rv[i],rv[i-1]))
    day("D6 fakeout follow-up",(dow!=2)&(o>sh(h))&(c<sh(c))&(h-c>c-l),1,lambda i,j:O[j]+.3*max(rv[i-2:i+1])); day("D7 fakeout inside the day",(h>sh(h))&(c<sh(c)+pct(.1)),1,lambda i,j:O[j]+1.05*(max(hv[i],hv[i-1])-min(lv[i],lv[i-1])))
    day("D8 two up closes, narrow day, up open Fri/Mon",((dow==4)|(dow==5))&(sh(c)>sh(c,2))&(c>sh(c))&(r<.75*sh(r)),1,lambda i,j:O[j] if O[j]>Cc[i] else None); day("D9 win/loss shocker",(l<sh(LO(l,2)))&(dow!=2)&(h>sh(c)),1,lambda i,j:O[j]+.25*rv[i] if O[j]>Cc[i]*1.001 else None)
    day("D10 leveraged Monday",(l>sh(h,2))&(dow==5)&(r<.95*sh(r)),1,lambda i,j:O[j]+.6*min(rv[i],rv[i-1])); day("D11 early bird",(h<sh(l,2)*.9985)&(dow<4)&(r<.75*sh(r)),1,lambda i,j:O[j]+.45*rv[i])
    day("D12 Tuesday/Friday narrow",((dow==2)|(dow==5))&(r<sh(r.rolling(3).mean()))&(h<sh(c)),1,None); day("D13 streaking",(l<sh(LO(l,2)))&(dow<4)&(sh(l)<sh(l,2))&(r>sh(r)),1,lambda i,j:lv[i-1] if lv[i]*1.001<O[j]<lv[i-1] else None)
    day("D14 short sale filter",(dow==2)&(c>sh(c)),-1,lambda i,j:O[j]*.999 if O[j]>max(hv[i-2:i+1]) else None); cv=c.values
    hold("6-day reversal up",c<sh(LO(l,6)),1,"stop",5,None,lambda i,j:max(cv[i-3:i])); hold("6-day reversal down",c>sh(HI(h,6)),-1,"stop",5,None,lambda i,j:min(cv[i-3:i]))
    hold("silver fakeout: Monday 6-day low, buy",(dow==1)&(c<sh(LO(c,6))),1,"close",5)
    X=(h+l+c)/3; day("LSS breakout buy",c>0,1,lambda i,j:(2*X.values[i]-lv[i])); day("LSS breakout sell",c>0,-1,lambda i,j:(2*X.values[i]-hv[i])); mid=(c-l)/r; tr=c>c.rolling(50).mean()
    day("Monday buy in a strong market",tr&(dow==5)&(mid>.5),1,None); day("Thursday sell after 3 up days",(dow==3)&(c>sh(c))&(sh(c)>sh(c,2)),-1,None); day("Thursday buy after 3 down days",(dow==3)&(c<sh(c))&(sh(c)<sh(c,2)),1,None); g=lambda i,j:(O[j]/Cc[i]-1)*100
    for a,b in((.2,.5),(.5,1),(1,9)): day(f"fade a gap up {a}-{b}%",c>0,-1,lambda i,j,a=a,b=b:O[j] if a<=g(i,j)<b else None); day(f"fade a gap down {a}-{b}%",c>0,1,lambda i,j,a=a,b=b:O[j] if -b<g(i,j)<=-a else None)
q=pd.DataFrame(R,columns="idx rule side hold k n pf pf_0817 pf_1826 win avg worst m3".split()); q.to_csv("/dev/shm/b3/idx58.csv",index=False); print(len(q),"cells >1:",round((q.pf>1).mean(),2))
z=q[q.k>0].copy(); g=z.groupby(["rule","side","k"]).agg(n=("n","sum"),lo=("pf","min"),pf=("pf","mean"),a=("pf_0817","min"),b=("pf_1826","min"),m3=("m3","min"),avg=("avg","mean"),worst=("worst","min"),c=("idx","count")).reset_index(); g=g[g.c==2].sort_values("lo",ascending=False).drop_duplicates(["rule","side"]); print(g.round(2).head(26).to_string(index=False))
