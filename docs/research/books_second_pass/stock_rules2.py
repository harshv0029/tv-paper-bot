"""B-2386 / B-2387: the second pass over the 68 books (book_rules2.py, the functions the bot runs): other lengths, weekly and 4-hour candles. Stock futures
2021-26 (4-hour rules 2024-26) at 0.10% and the 250 real-money shares 2016-26 at 0.8%. In at the next morning's open and, 2024-26, at 10:15. Control: other
shares of the same trend on the same days, same stop and exit. Usage: as docs/research/books_26_68/stock_rules.py"""
import sys,glob,json,pickle; REPO,BASE,SPK,SYM,OUT=sys.argv[1:6]; sys.path.insert(0,REPO)
exec(open(BASE).read().replace('"sp.pkl"',repr(SPK))); import book_rules2 as K
C0="/home/user/tv-paper-bot/.market_data_cache/"; h=[]
for f in sorted(glob.glob(C0+"1h__*.csv.gz")):
    x=pd.read_csv(f,usecols=["sym","ts","o"]); t=x.ts+19800; x["m"]=(t%86400)//60; x["day"]=pd.to_datetime(t//86400,unit="D"); h.append(x[x.m.isin([555,615])])
h=pd.concat(h).drop_duplicates(["sym","ts"])
def ratio(idx,cols,sfx=""):
    g=lambda m:h[h.m==m].pivot(index="day",columns="sym",values="o").reindex(index=idx,columns=[c+sfx for c in cols]).values
    return g(615)/g(555)
rng=np.random.default_rng(1)
def run(O_,H_,L_,C_,A_,m,sd,k,hold,tg,cost,rt=None):
    T=len(C_); R=[];I=[];D=[]; i,j=np.nonzero(m); w=(i+hold<T)&(i>20); ex=[]
    for a,b in zip(i[w],j[w]):
        q=slice(a+1,a+1+hold); o,hh,l,c=O_[q,b],H_[q,b],L_[q,b],C_[q,b]; at=A_[a,b]
        if not(o[0]>0 and at>0 and np.isfinite(c).all()) or (np.abs(c/o[0]-1)>.6).any() or abs(o[0]/C_[a,b]-1)>.2: continue
        e=o[0]
        if rt is not None:
            if not np.isfinite(rt[a+1,b]): continue
            e*=rt[a+1,b]
        st=e-sd*k*at; tp=None if tg is None else e+sd*tg*k*at; g=None
        for z in range(hold):
            lo,hi=(l[z],hh[z]) if sd>0 else (hh[z],l[z])
            if rt is not None and z==0: lo=hi=c[0]      # the range before 10:15 is not ours: only the close is judged on the first day
            if (lo-st)*sd<=0: g=st if z==0 else (min(st,o[z]) if sd>0 else max(st,o[z])); break
            if tp and (hi-tp)*sd>=0: g=tp if z==0 else (max(tp,o[z]) if sd>0 else min(tp,o[z])); break
        if g is None: g=c[-1]
        R.append(sd*(g/e-1)-cost); I.append(a); D.append(z+1)
    return np.array(R),np.array(I),np.array(D)
def others(m,al):
    c=np.zeros_like(m); n=m.sum(1)
    for t in np.flatnonzero(n): w=np.flatnonzero(al[t]&~m[t]); c[t,rng.choice(w,min(len(w),max(10,int(n[t]))),replace=False)]=True
    return c
S50=lambda c:c.rolling(50).mean(); UP=lambda c:(c>S50(c))&(S50(c)>S50(c).shift(10)); DN=lambda c:(c<S50(c))&(S50(c)<S50(c).shift(10)); res={"futures":[],"shares":{}}
def conc(x,i):
    w=pd.Series(x).groupby(i).sum().sort_values(ascending=False); dm=pd.Series(x).groupby(i).mean().values
    return {"without_5_best_days":round(float(pf(x[~np.isin(i,w.index[:5])])),3),"one_trade_a_day":round(float(pf(dm)),3),"signal_days":int(len(dm))}
def block(tag,key,m,days,fr,A_,sd,k,hold,tg,cost,rt,al):
    o,hh,l,c=(x.values for x in fr); x,i,d=run(o,hh,l,c,A_,m,sd,k,hold,tg,cost); y,_,_=run(o,hh,l,c,A_,others(m,al),sd,k,hold,tg,cost); z,_,_=run(o,hh,l,c,A_,m,sd,k,hold,tg,cost,rt); yr=days[i].year
    return x,i,d,y,z,yr
names=list(C.columns); fr=lambda o,h,l,c,v:dict(o=o,h=h,l=l,c=c,v=v); SP_=fr(O,Hi,L,C,V)
d=pd.concat([x[x.sym.isin({n+".NS" for n in names})] for x in(pd.read_csv(f) for f in sorted(glob.glob(C0+"1d__*.csv.gz")))]); d["sym"]=d.sym.str.replace(".NS","",regex=False); tc="ts" if "ts" in d else "date"
d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P_=lambda q:(d[q]*r).groupby([d.ts,d.sym]).last().unstack(); LONG=fr(*(P_(q) for q in"ohlc"),d.groupby(["ts","sym"]).v.last().unstack()); ok=LONG["c"].notna().sum(axis=1)>90; LONG={k:x[ok] for k,x in LONG.items()}
H1=pd.concat([pd.read_csv(f,usecols=["sym","ts","o","h","l","c","v"]) for f in sorted(glob.glob(C0+"1h__*.csv.gz"))]); H1["sym"]=H1.sym.str.replace(".NS","",regex=False); H1=H1[H1.sym.isin(names)]
keys=[x[0] for x in K.FUT.values()]; M=K.masks(SP_,[k for k in keys if k[0]!="w"],H1); wm=K.masks(LONG,[k for k in keys if k[0]=="w"]); M.update({k:m.reindex(index=cal,columns=names).fillna(False).astype(bool) for k,m in wm.items()}); print("masks",len(M),flush=True)
el=elig.values.astype(bool); rt=ratio(cal,names,".NS"); u,d_=UP(C).values,DN(C).values
def one(z_):
    tag,(key,k,hold,tg,sd)=z_; m=M[key].values&el; al=el&(u if key.endswith("_up") else d_ if key.endswith("_down") else True)
    x,i,d,y,z,yr=block(tag,key,m,cal,(O,Hi,L,C),Aa,sd,k,hold,tg,.001,rt,al); by={int(a):round(float(pf(x[yr==a])),2) for a in sorted(set(yr))}
    return {"tag":tag,"family":"fno_oi","grp":"stk","sig":f"book {tag[4:6]}: {K.SAY[key]}","src":"docs/research/books_second_pass/stock_rules2.py (B-2386)","dir":"long" if sd>0 else "short","k":k,"exit":"time" if tg is None else f"{tg:g}R","hold":hold,"pfnet":round(float(pf(x)),4),"pf35":round(float(pf(x-.0025)),4),"pf_2123":round(float(pf(x[yr<2024])),4) if (yr<2024).any() else None,"pf_2426":round(float(pf(x[yr>=2024])),4),"n_2426":int((yr>=2024).sum()),"avg_net_pct":round(100*float(x.mean()),4),"win_pct":round(100*float((x>0).mean()),3),"n":len(x),"avg_hold_days":round(float(d.mean()),4),"ret_per_day_pct":round(100*float(x.mean()/d.mean()),4),"days":int(len(np.unique(i))),"by_year":by,"same_day_others_pf":round(float(pf(y)),3),"pf_1015_since2024":round(float(pf(z)),3),"worst_pct":round(100*float(x.min()),2),**conc(x,i)}
import multiprocessing as mp
with mp.get_context("fork").Pool(4) as po: res["futures"]=po.map(one,list(K.FUT.items()),chunksize=1)
for r in res["futures"]: print(f"F {r['tag'][:62]:62s} n {r['n']:5d} PF {r['pfnet']:.2f} others {r['same_day_others_pf']:.2f} 21-23 {r['pf_2123'] or 0:.2f} 24-26 {r['pf_2426']:.2f} 10:15 {r['pf_1015_since2024']:.2f} w/o5 {r['without_5_best_days']:.2f} one-a-day {r['one_trade_a_day']:.2f} win {r['win_pct']:.0f} hold {r['avg_hold_days']:.1f}",r["by_year"],flush=True)
U=set(json.load(open(SYM))); d=pd.concat([x[x.sym.isin(U)] for x in(pd.read_csv(f) for f in sorted(glob.glob(C0+"1d__*.csv.gz")))]); tc="ts" if "ts" in d else "date"
d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P_=lambda q:(d[q]*r).groupby([d.ts,d.sym]).last().unstack(); O,Hi,L,C=(P_(q) for q in"ohlc"); V=d.groupby(["ts","sym"]).v.last().unstack(); ok=C.notna().sum(axis=1)>100; O,Hi,L,C,V=(x[ok] for x in(O,Hi,L,C,V)); cal=C.index; pc=C.shift(); A_=(np.fmax(Hi,pc)-np.fmin(L,pc)).rolling(14).mean().values; M=K.masks(fr(O,Hi,L,C,V),[x[0] for x in K.SHARE.values()]); rt=ratio(cal,list(C.columns)); u,d_=UP(C).values,DN(C).values
for tag,(key,k,hold) in K.SHARE.items():
    al=C.notna().values&(d_ if key.endswith("_down") else u if key.endswith("_up") else True); x,i,dd,y,z,yr=block(tag,key,M[key].values,cal,(O,Hi,L,C),A_,1,k,hold,None,.008,rt,al); by={int(a):round(float(pf(x[yr==a])),2) for a in sorted(set(yr))}
    res["shares"][tag]={"n":len(x),"pf10":float(pf(x+.007)),"pf35":float(pf(x+.0045)),"pf80":float(pf(x)),"win80":float((x>0).mean()),"win35":float((x>-.0045).mean()),"win10":float((x>-.007).mean()),"hold":float(dd.mean()),"avg80":100*float(x.mean()),"avg10":100*float((x+.007).mean()),"by_year":by,"others80":float(pf(y)),"late":{"n":len(z),"pf80":float(pf(z))},"worst_pct":100*float(x.min()),**conc(x,i)}
    q=res["shares"][tag]; print(f"S {key:18s} n {q['n']:5d} PF .80 {q['pf80']:.2f} .35 {q['pf35']:.2f} others {q['others80']:.2f} 10:15 {q['late']['pf80']:.2f} w/o5 {q['without_5_best_days']:.2f} one-a-day {q['one_trade_a_day']:.2f} win {100*q['win80']:.0f}",by,flush=True)
json.dump(res,open(OUT,"w"),indent=0)
