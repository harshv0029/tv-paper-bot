import sys; sys.path.insert(0,sys.argv[1]); from sigb import sigs,moon; import numpy as np,pandas as pd,warnings; warnings.filterwarnings("ignore")
I=pd.read_csv("/home/user/tv-paper-bot/.market_data_cache/idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I.date,errors="coerce"); print(I.sym.nunique())
pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9); R=[]
F={}
for nm,s in(("NIFTY","^NSEI"),("BANKNIFTY","^NSEBANK")):
    d=I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); d=d[(d.o>0)&(d.h-d.l>.0005*d.c)]; F[nm]=d
for nm,d in F.items():
    lg=np.log; fr=lambda x:x.to_frame(nm); cal=d.index; V=fr(pd.Series(1.,cal)); GL=sigs(*(lg(fr(d[k])) for k in"ohlc"),V,cal); GS=sigs(-lg(fr(d.o)),-lg(fr(d.l)),-lg(fr(d.h)),-lg(fr(d.c)),V,cal,-1)
    a=moon(cal); nx=a.shift(-1)
    newm=(a>29.53-3-1)&(a<=29.53-3+1); mm={}
    mm["67_newmoon-3"]=newm&~newm.shift(1,fill_value=False); f14=(a>=14)&(a.shift()<14); mm["67_fullmoon"]=f14
    pc=d.c.shift(); A=(np.maximum(d.h,pc)-np.minimum(d.l,pc)).rolling(14).mean().values; o,h,l,c=(d[k].values for k in"ohlc"); S200=d.c.rolling(200).mean(); n=len(d); y=cal.year.values
    for dr,G in((1,GL),(-1,GS)):
        G={**{k:v[nm] for k,v in G.items()},**mm}
        for r,m in G.items():
            for tr in("all","up","down"):
                q=(m if tr=="all" else m&((d.c>S200) if tr=="up" else (d.c<S200))).values
                for hd in(1,3,5,10,13,20):
                    for k in(1,1.5,2.5,4):
                        x=[];yy=[];free=0
                        for i in np.flatnonzero(q):
                            if i<30 or i<free or i+hd+1>=n or not A[i]>0: continue
                            e=o[i+1]; st=e-dr*k*A[i]; g=None
                            for z in range(i+1,i+1+hd):
                                if (l[z]<=st if dr>0 else h[z]>=st): g=dr*((st if z==i+1 else (min(st,o[z]) if dr>0 else max(st,o[z])))/e-1);break
                            if g is None: g=dr*(c[i+hd]/e-1);z=i+hd
                            free=z; x.append(g-.0005);yy.append(y[i])
                        if len(x)<12: continue
                        x=np.array(x);yy=np.array(yy); R.append((nm,r,dr,tr,hd,k,len(x),pf(x),pf(x[yy<2018]),pf(x[yy>=2018]),pf(np.sort(x)[:-3]),(x>0).mean(),100*x.mean()))
q=pd.DataFrame(R,columns="idx rule dr trend hold k n pf a b m3 win avg".split()); q.to_pickle("/dev/shm/b5/idxb.pkl")
g=q.groupby(["rule","dr","trend","hold","k"]).agg(n=("n","sum"),lo=("pf","min"),pf=("pf","mean"),a=("a","min"),b=("b","min"),m3=("m3","min"),avg=("avg","mean"),c=("idx","count")).reset_index(); g=g[(g.c==2)&(g.n>=60)]
for dr in(1,-1): print(g[(g.dr==dr)&(g.a>1)&(g.b>1)&(g.m3>1)].sort_values("lo",ascending=False).drop_duplicates("rule").round(2).head(28).to_string(index=False))
print(g[g.rule.str.startswith("67")].sort_values("lo",ascending=False).groupby(["rule","dr"]).head(2).round(2).to_string(index=False)); print("baseline long/any", {hd:round(pf((F['NIFTY'].c.shift(-hd)/F['NIFTY'].c-1-.0005).dropna().values),2) for hd in(1,3,5,10,13,20)})
