"""B-2316 / B-2317: bought options, debit spreads, straddles and iron flies on NIFTY, BANKNIFTY, FINNIFTY and MIDCPNIFTY, open to close, after the events of
event_days_20261231.py (its EV table is read from there). P&L in index points per 10,000 (percent of premium let bad prints and cheap options decide:
selling an iron fly every day showed 1.54 that way and 0.65 in points). io.pkl = nearest-expiry index options of the F&O store, 1+ days left.
Usage: event_options_20261231.py <sp.pkl> x 0 1"""
import os
SRC=open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"event_days_20261231.py")).read()
exec(SRC[:SRC.index("NSEL=[")])
o=pd.read_pickle("io.pkl"); o=o[(o.o>0)&(o.c>0)&(o.vol>=200)]
rowsd=[]
for (sym,d),g in o.groupby(["sym","date"]):
    p=g.pivot_table(index="strike",columns="cp",values=["o","h","l","c"],aggfunc="first")
    if ("o","CE") not in p or ("o","PE") not in p: continue
    b=p.dropna()
    if len(b)<5: continue
    k=(b["o","CE"]-b["o","PE"]).abs().idxmin(); S=k+b.loc[k,("o","CE")]-b.loc[k,("o","PE")]
    if abs(b.loc[k,("o","CE")]-b.loc[k,("o","PE")])>.01*k: continue
    r=dict(sym=sym,d=d,dte=int(g.dte.iloc[0]),S=S,ce=b.loc[k,("o","CE")],cec=b.loc[k,("c","CE")],cel=b.loc[k,("l","CE")],pe=b.loc[k,("o","PE")],pec=b.loc[k,("c","PE")],pel=b.loc[k,("l","PE")])
    for w in(.01,.02):
        up=b.index[b.index>=k+w*S]; dnn=b.index[b.index<=k-w*S]
        if len(up) and len(dnn):
            u_,d_=up[0],dnn[-1]; r.update({f"cw{w}":b.loc[u_,("o","CE")],f"cwc{w}":b.loc[u_,("c","CE")],f"pw{w}":b.loc[d_,("o","PE")],f"pwc{w}":b.loc[d_,("c","PE")],f"wid{w}":max(u_-k,k-d_)})
    rowsd.append(r)
pd.DataFrame(rowsd).to_pickle("days.pkl")
X=pd.read_pickle("days.pkl"); C8=.008
Sc=X.S  # P&L in basis points of the index, so a cheap option or a bad print can not dominate
bad=(X.ce>.06*Sc)|(X.pe>.06*Sc)|(X.cec>.12*Sc)|(X.pec>.12*Sc)|((X.cec-X.pec)-(X.ce-X.pe)).abs().gt(.08*Sc); print("bad prints dropped",int(bad.sum()),"of",len(X)); X=X[~bad].copy()
def add(nm,o,c,g): X[nm]=((c-o)-C8*g)/X.S*1e4
add("CE",X.ce,X.cec,X.ce); add("PE",X.pe,X.pec,X.pe)
for sl in(.3,.5):
    X[f"CEsl{sl}"]=np.where(X.cel<=X.ce*(1-sl),-(sl+C8)*X.ce/X.S*1e4,X.CE); X[f"PEsl{sl}"]=np.where(X.pel<=X.pe*(1-sl),-(sl+C8)*X.pe/X.S*1e4,X.PE)
add("STRB",X.ce+X.pe,X.cec+X.pec,X.ce+X.pe)
for w in(.01,.02):
    cw,cwc,pw,pwc=(X[f"{k}{w}"] for k in("cw","cwc","pw","pwc")); ok=(X.ce>cw)&(X.pe>pw)&(X.cec>=cwc)&(X.pec>=pwc)&(X[f"wid{w}"]<1.6*w*X.S)
    add(f"CSP{w}",X.ce-cw,X.cec-cwc,X.ce+cw); add(f"PSP{w}",X.pe-pw,X.pec-pwc,X.pe+pw); add(f"FLY{w}",-(X.ce+X.pe-cw-pw),-(X.cec+X.pec-cwc-pwc),X.ce+X.pe+cw+pw); add(f"FLYB{w}",(X.ce+X.pe-cw-pw),(X.cec+X.pec-cwc-pwc),X.ce+X.pe+cw+pw)
    for k in("CSP","PSP","FLY","FLYB"): X.loc[~ok,f"{k}{w}"]=np.nan
ST=[c for c in X.columns if c in("CE","PE","STRB") or c[:4] in("CEsl","PEsl") or c[:3] in("FLY","CSP","PSP")]
EV["every"]=pd.Series(True,cal); prev={cal[i+1]:i for i in range(T-1)}
X["i"]=X.d.map(prev); X=X[X.i.notna()].copy(); X["i"]=X.i.astype(int); cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
res=[]
for e,w in EV.items():
    w=np.asarray(w) if (e.startswith("wd_") or e=="every") else first(w)
    h=X[w[X.i.values]]
    for sym in("NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY","ALL"):
        q=h if sym=="ALL" else h[h.sym==sym]
        for c in ST:
            v=q[c].replace([np.inf,-np.inf],np.nan).dropna(); 
            if v.index.size<25: continue
            i=q.loc[v.index,"i"]; b=v.sort_values()[:-5]
            res.append((e,sym,c,len(v),i.nunique(),pf(v),pf(v[i<cut]),pf(v[i>=cut]),pf(b),(v>0).mean(),v.mean(),v.groupby(i).mean().pipe(lambda z:z.mean()/z.std()*len(z)**.5)))
R_=pd.DataFrame(res,columns="ev sym st n days pf is oos m5 win avg t".split()); R_.to_csv("opt2.csv",index=False)
print(len(R_),(R_.pf>1).mean()); print(R_[R_.ev=="every"].round(2).to_string(index=False))
z=R_[(R_.pf>1.1)&(R_["is"]>1)&(R_.oos>1)&(R_.m5>1)&(R_.days>=30)]; print(z.sort_values("t",ascending=False).head(45).round(2).to_string(index=False))

# neighbours of the finalists
prev={cal[i+1]:i for i in range(T-1)}; X["i"]=X.d.map(prev); X=X[X.i.notna()].copy(); X["i"]=X.i.astype(int); cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
def line(lab,w,st,syms=("ALL","NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY"),fr=True):
    w=first(w) if fr else np.asarray(w.fillna(False) if hasattr(w,"fillna") else w); h=X[w[X.i.values]]; out=[]
    for sy in syms:
        q=(h if sy=="ALL" else h[h.sym==sy]); v=q[st].dropna()
        if len(v)>=10: i=q.loc[v.index,"i"]; out.append(f"{sy[:5]} n{len(v)} {pf(v):.2f} ({pf(v[i<cut]):.2f}/{pf(v[i>=cut]):.2f}) -5b {pf(v.sort_values()[:-5]):.2f}")
    print(lab,st,*out,sep=" | ")
hn=hol_next.fillna(False)
long3=pd.Series(gap.values>=4,cal)
for st in("PE","PEsl0.3","PSP0.02","CE"):
    line("first day after holiday, no cool-down",hn,st,fr=False); line("  cool 5",hn,st)
wk=(gap==3)&(wd==4); line("ordinary Monday",wk,"PE",fr=False)
line("holiday midweek (gap 2)",hn&(gap==2),"PE",fr=False); line("holiday long weekend (gap>=4)",hn&(gap>=4),"PE",fr=False); 
line("last day before holiday",EV["prehol_eve"],"PE",fr=False); line("last day before holiday",EV["prehol_eve"],"CE",fr=False); line("2nd day after",EV["posthol"],"PE",fr=False)
for t_ in(1,1.25,1.5,1.75,2,2.25,2.5): line(f"us fall {t_}",u<=-t_/100,"CE"); 
for t_ in(1,1.5,2): line(f"us fall {t_}",u<=-t_/100,"CSP0.02"); line(f"us rise {t_}",u>=t_/100,"PE"); line(f"us rise {t_}",u>=t_/100,"PSP0.02")
for t_ in(3,4,5,6): line(f"nifty {t_} up days",(mk>0).rolling(t_).sum()==t_,"CSP0.02"); line(f"nifty {t_} up days",(mk>0).rolling(t_).sum()==t_,"CE")
h=X[hn.values[X.i.values]&(X.sym=="NIFTY")]; print("years",h.groupby(h.d.dt.year).PE.agg(["size",pf]).round(2).T.to_string()); print("dates 2026",[str(x.date()) for x in h.d if x.year==2026])
