"""B-2267 index shorts on daily candles since 2007, trailing and held, and the mirror: buying the hardest-hit stocks (user 2026-12-30). Needs STORE_BARS, SYMS (json list of the 250 stocks), REPO."""
import os,sys,json; sys.argv=["x",os.environ["SYMS"],"/dev/null","1d"]
exec(open(os.environ["REPO"]+"/docs/research/share_breadth_b2266_20261230.py").read().split('if __name__=="__main__":')[0])
B_=B; ix=json.load(open(f"{B_}/idx1d.json")); its=np.load(f"{B_}/idx1d_ts.npy"); iv=np.load(f"{B_}/idx1d_v.npy")
print("A. DAILY index: short when price touches prev close x (1-L), out at close, cost 0.05%, no stop")
def wo(x,n=3): return round(pf(np.sort(x)[:-n]),2) if len(x)>n+5 else None
for s in("^NSEI","^NSEBANK"):
    if s not in ix: print(s,"none",list(ix)[:12]); continue
    i,j=ix[s]; d=pd.DataFrame(iv[i:j,:4],index=pd.to_datetime(its[i:j]),columns=list("ohlc")); d=d[~d.index.duplicated()].dropna(); pc=d.c.shift(); print(s,d.index[0].date(),len(d))
    at=((d.h-d.l)/d.c).rolling(14).mean().shift()
    for L in(.005,.0075,.01,.0125,.015,.02):
        lv=pc*(1-L); t=(d.l<=lv); e=np.minimum(d.o,lv)[t]; x=(1-d.c[t]/e-.0005).dropna(); y=x.index.year; g=(d.o>lv)[t].reindex(x.index)
        # touched during the day, not at the opening print
        print(f" L{L:.2%} n{len(x)} PF {pf(x.values):.2f} wo3 {wo(x.values)} | not a gap: n{g.sum()} {pf(x[g].values):.2f} | "+" ".join(f"{a}-{b}:{pf(x[(y>=a)&(y<=b)].values):.2f}" for a,b in((2008,2015),(2016,2020),(2021,2023),(2024,2026))))
    print("  close-to-close: day falls L or more, short at close, hold 1/2/3/5 days, 0.05% cost")
    r=d.c/pc-1
    for L in(.01,.015,.02,.03): 
        q=[]
        for h_ in(1,2,3,5): x=(1-d.c.shift(-h_)/d.c-.0005)[r<=-L].dropna(); q.append(f"{h_}d {pf(x.values):.2f}/{len(x)}")
        x=(1-d.c.shift(-1)/d.o.shift(-1)-.0005)[r<=-L].dropna(); print(f"  L{L:.1%}",*q,f"next open to close {pf(x.values):.2f}/{len(x)}")
print("B. 1h mirror and index with trailing / hold"); 
cols=list(c.columns); P=panel("1h"); I0=U; U=["^NSEI","^NSEBANK"]; X=panel("1h"); U=I0
idx=P["c"].index; dn=idx.normalize(); mins=idx.hour*60+idx.minute; days=dn.unique(); dday=pd.DatetimeIndex(cal.normalize()); P={k:x.reindex(columns=cols).values for k,x in P.items()}; X={k:x.reindex(idx).ffill().values for k,x in X.items()}
res={}; prev=None; end_={d:np.flatnonzero(dn==d)[-1] for d in days}; dl=list(days)
for a,dd in enumerate(dl):
    w=np.flatnonzero(dn==dd); q=dday.searchsorted(dd)-1; pv=prev; prev=w[-1]
    if pv is None or len(w)<6 or q<20: continue
    at=Aa[q]/Ca[q]; fired=set()
    for i in w[:-1]:
        if mins[i]+60>800: break
        mv=P["c"][i]/P["c"][pv]-1; ok=np.isfinite(mv)&np.isfinite(at)&(np.abs(mv)<.35)&np.isfinite(P["o"][i+1])
        if ok.sum()<60: continue
        b=(mv[ok]<0).mean(); ww=[z for z in w if z>i and mins[z]+60<=915]; H_=P["h"][ww];L_=P["l"][ww];O_=P["o"][ww];C_=P["c"][ww[-1]]; rk=np.flatnonzero(ok&np.isfinite(C_)); rk=rk[np.argsort(mv[rk])]
        for th in(.7,.75,.8,.85,.9):
            if b>=th and ("L",th) not in fired:
                fired.add(("L",th))
                for top in(3,5,10,20):
                    js=rk[:top]; e=O_[0,js]
                    for k in(.5,1,1.5,2.5):
                        st=e*(1-k*at[js]); hit=L_[:,js]<=st; px=np.where(hit.any(0),np.fmin(st,O_[hit.argmax(0),js]),C_[js]); 
                        for v in px/e-1-.001: res.setdefault(("BUY weakest",th,top,k),[]).append((dd,v))
        for m in(0,1):
            n=X["c"][i,m]/X["c"][pv,m]-1
            for th in(.0075,.01,.0125,.015):
                if n<=-th and (m,th) not in fired:
                    fired.add((m,th)); e=X["o"][i+1,m]
                    for hd in(0,1,2,3):
                        if a+hd>=len(dl): continue
                        last=ww[-1] if hd==0 else end_[dl[a+hd]]; rg=range(i+1,last+1)
                        for md in("fix","trail"):
                            for k in(.5,1):
                                D=k*.009; st=e*(1+D); g=None
                                for z in rg:
                                    if X["h"][z,m]>=st: g=1-max(st,X["o"][z,m])/e; break
                                    if md=="trail": st=min(st,X["c"][z,m]*(1+D))
                                if g is None: g=1-X["c"][last,m]/e
                                res.setdefault((("NIFTY","BANKNIFTY")[m]+" short",th,f"hold{hd}",md,k),[]).append((dd,g-.0005))
R=[]
for k,v in res.items():
    v=pd.DataFrame(v,columns=["d","x"]).dropna(); g=v.groupby("d").x.mean(); b=g.nlargest(3).index; y=v.d.dt.year
    R.append((" ".join(map(str,k)),len(v),len(g),pf(v.x.values),pf(v[~v.d.isin(b)].x.values),*[pf(v[y==u].x.values) for u in(2024,2025,2026)],100*v.x.mean(),pf(v.x.values+(.001 if k[0].startswith("BUY") else .0005)),100*(v.x>0).mean(),pf(v.x.values-(.007 if k[0].startswith("BUY") else .0075)),100*(v.x>(.007 if k[0].startswith("BUY") else .0075)).mean()))
R=pd.DataFrame(R,columns="cell n days pf wo3 y24 y25 y26 avg pfgross win pf_at_0d8 win_at_0d8".split()).round(2)
for s in("BUY","NIFTY","BANK"): z=R[R.cell.str.startswith(s)]; print(s,len(z),"above 1:",(z.pf>1).sum()); print(z.sort_values("wo3",ascending=False).head(14).to_string(index=False))
R.to_csv(os.environ.get("OUT","/dev/null"),index=False); print(f"{time.time()-T0:.0f}s")
