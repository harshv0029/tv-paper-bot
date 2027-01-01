exec(open("base.py").read()); cut=cal.searchsorted(pd.Timestamp("2024-01-01")); H1,L1,O1,C1=Hi,L,O,C; rg=Hi-L; bo=C-O; s=lambda x,n=1:x.shift(n); br=rg.rolling(20).mean()
def shp(o,h,l,c):
    rg=h-l; bo=c-o; return {"thrust":((h-np.maximum(o,c))>.6*rg)&(rg>1.1*br),"twobar":(s(bo)>.55*s(rg))&(bo<-.55*rg)&(s(rg)>1.1*br)&(c<s(o)+.25*s(rg)),"doji":(s(bo,2)>.5*s(rg,2))&(s(rg,2)>br)&(s(bo).abs()<.25*s(rg))&(bo<-.5*rg)&(c<s(l))}
A_=shp(O,Hi,L,C); B_=shp(-O,-L,-Hi,-C); hi3=Hi.rolling(3).max(); lo3=L.rolling(3).min(); G={}
for w in(5,20,55):
    hh,ll=s(Hi.rolling(w).max(),3),s(L.rolling(w).min(),3)
    for k in A_: G[f"{k}@hl{w}"]=(B_[k]&(lo3<=ll*1.003)&(C>ll),A_[k]&(hi3>=hh*.997)&(C<hh))
for k in A_: G[f"{k}@nowhere"]=(B_[k],A_[k])
ins=(s(Hi)<=s(Hi,2))&(s(L)>=s(L,2)); G["insideday_break"]=(ins&(C>s(Hi)),ins&(C<s(L))); G["oops_day"]=((O<s(L))&(C>s(L)),(O>s(Hi))&(C<s(Hi)))
h20,l20=Hi.rolling(20).max(),L.rolling(20).min(); mv=h20-l20; up=(Hi.rolling(20).apply(np.argmax,raw=True)>L.rolling(20).apply(np.argmin,raw=True))
for n,a,b in(("fib382",.33,.45),("fib500",.45,.57),("fib618",.57,.70)): G[n]=(up&((h20-lo3)/mv>=a)&((h20-lo3)/mv<b)&(C>s(Hi)),~up&((hi3-l20)/mv>=a)&((hi3-l20)/mv<b)&(C<s(L)))
u10,d10=Hi.rolling(10).max(),L.rolling(10).min(); t10=(u10-d10)<4*ATR; G["range_break"]=(s(t10).fillna(False).astype(bool)&(C>s(u10)),s(t10).fillna(False).astype(bool)&(C<s(d10)))
rows=[]
for nm,(a,b) in G.items():
    for dr,m in((1,a),(-1,b)):
        pt=paths((m.fillna(False).astype(bool)&elig).values,dr)
        if len(pt[4])<150: continue
        ud,inv=np.unique(pt[5],return_inverse=True); i=pt[5]<cut; cs=.0035 if dr>0 else .001
        for k in(.5,1,1.5,2.5,4):
            for ex in("time","1R","1.5R","2R","3R","be.5","be1","trA","tr1R","tr2","tr5"):
                for hd in(1,3,5,10,20):
                    r,d=sim(pt,k,ex,hd); x=r-cs; g=np.bincount(inv,x)/np.bincount(inv); rows.append((nm,"L" if dr>0 else "S",k,ex,hd,len(x),len(ud),pf(x),pf(r-.001),pf(r-.008),pf(x[i]),pf(x[~i]),g.mean()/g.std()*len(g)**.5,100*x.mean()))
q=pd.DataFrame(rows,columns="sig side k ex hold n days pf pf10 pf80 is oos t avg".split()); q.to_pickle("/dev/shm/bk/pa_1d.pkl"); print(len(q),round((q.pf>1).mean(),3)); print(q.groupby(["sig","side"]).pf.median().unstack().round(2).T.to_string())
z=q[(q["is"]>1.05)&(q.oos>1.05)&(q.t>1.5)].sort_values("t",ascending=False).drop_duplicates(["sig","side"]).head(12); print(z.round(2).to_string(index=False))
