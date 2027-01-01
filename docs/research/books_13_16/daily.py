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
import json
out=[]
for nm,tag,dr,k,ex,hd,sg in(("thrust@hl5","book14_fut__failedspike_hi5__short__1d__atr0d5_tp3R_h10__v1",-1,.5,"3R",10,"book 14: a failed spike (upper wick over 60% of a wide day) at the 5-day high"),("twobar@hl5","book14_fut__twobar_lo5__long__1d__atr4d0_exitfixed_h20__v1",1,4,"time",20,"book 14: a two-bar reversal (strong fall, then a strong rise near that day's open) at the 5-day low")):
    m=(G[nm][0 if dr>0 else 1].fillna(False).astype(bool)&elig).values; pt=paths(m,dr); r,d=sim(pt,k,ex,hd); x=r-.001; i=pt[5]; y=cal[i].year
    out.append({"tag":tag,"family":"fno_oi","grp":"stk","sig":sg,"src":"docs/research/books_13_16/daily.py (B-2353, B-2354)","dir":"long" if dr>0 else "short","k":k,"exit":ex,"hold":hd,"pfnet":round(float(pf(x)),4),"pf35":round(float(pf(r-.0035)),4),"pf_2123":round(float(pf(x[i<cut])),4),"pf_2426":round(float(pf(x[i>=cut])),4),"n_2426":int((i>=cut).sum()),"avg_net_pct":round(100*float(x.mean()),4),"win_pct":round(100*float((x>0).mean()),4),"n":len(x),"avg_hold_days":round(float(d.mean()),4),"ret_per_day_pct":round(100*float(x.sum()/d.sum()),4),"days":len(set(i.tolist())),"by_year":{int(a):round(float(pf(x[y==a])),2) for a in np.unique(y)}}); print(out[-1])
json.dump(out,open(sys.argv[1],"w"))
