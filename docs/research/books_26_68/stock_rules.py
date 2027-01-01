"""B-2375 / B-2376: the stock rules of books 26 to 68 (book_rules.py, the functions the bot runs) on stock futures 2021-26 (0.10%) and on the 250 real-money
shares 2016-26 (0.8%). Entry at the next open and, where hourly candles exist (2024-26), at 10:15. Control: other shares on the same days, same stop and exit.
Usage: stock_rules.py <repo> <base.py of books_17_25's engine> <sp.pkl> <symbols.json> <out.json>"""
import sys,glob,json,pickle; REPO,BASE,SPK,SYM,OUT=sys.argv[1:6]; sys.path.insert(0,REPO)
exec(open(BASE).read().replace('"sp.pkl"',repr(SPK))); import book_rules as K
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
M=K.masks(O,Hi,L,C,V); el=elig.values; rt=ratio(cal,list(C.columns),".NS"); u,d_=UP(C).values,DN(C).values
for tag,(key,k,hold,tg,sd) in K.FUT.items():
    m=(M[key]&elig).values; al=el&(u if "_up" in tag.split("__")[1] or key in("b26_reclaim200","b68_touch20","b60_up3break") else d_ if "downtrend" in tag else True)
    x,i,d,y,z,yr=block(tag,key,m,cal,(O,Hi,L,C),Aa,sd,k,hold,tg,.001,rt,al); by={int(a):round(float(pf(x[yr==a])),2) for a in sorted(set(yr))}
    res["futures"].append({"tag":tag,"family":"fno_oi","grp":"stk","sig":f"book {key[1:3]}: {K.SAY[key]}","src":"docs/research/books_26_68/stock_rules.py (B-2375)","dir":"long" if sd>0 else "short","k":k,"exit":"time" if tg is None else f"{tg:g}R","hold":hold,"pfnet":round(float(pf(x)),4),"pf35":round(float(pf(x-.0025)),4),"pf_2123":round(float(pf(x[yr<2024])),4),"pf_2426":round(float(pf(x[yr>=2024])),4),"n_2426":int((yr>=2024).sum()),"avg_net_pct":round(100*float(x.mean()),4),"win_pct":round(100*float((x>0).mean()),3),"n":len(x),"avg_hold_days":round(float(d.mean()),4),"ret_per_day_pct":round(100*float(x.mean()/d.mean()),4),"days":int(len(np.unique(i))),"by_year":by,"same_day_others_pf":round(float(pf(y)),3),"pf_1015_since2024":round(float(pf(z)),3),"worst_pct":round(100*float(x.min()),2),**conc(x,i)})
    r=res["futures"][-1]; print(f"F {key:18s} n {r['n']:5d} PF {r['pfnet']:.2f} others {r['same_day_others_pf']:.2f} 21-23 {r['pf_2123']:.2f} 24-26 {r['pf_2426']:.2f} 10:15 {r['pf_1015_since2024']:.2f} w/o5 {r['without_5_best_days']:.2f} one-a-day {r['one_trade_a_day']:.2f} win {r['win_pct']:.0f} hold {r['avg_hold_days']:.1f}",by,flush=True)
U=set(json.load(open(SYM))); d=pd.concat([x[x.sym.isin(U)] for x in(pd.read_csv(f) for f in sorted(glob.glob(C0+"1d__*.csv.gz")))]); tc="ts" if "ts" in d else "date"
d["ts"]=pd.to_datetime(d[tc].astype(str).str[:10]) if d[tc].dtype==object else pd.to_datetime(d[tc],unit="s").dt.normalize(); d=d.drop_duplicates(["sym","ts"],keep="last"); r=d.adj/d.c; P_=lambda q:(d[q]*r).groupby([d.ts,d.sym]).last().unstack(); O,Hi,L,C=(P_(q) for q in"ohlc"); V=d.groupby(["ts","sym"]).v.last().unstack(); ok=C.notna().sum(axis=1)>100; O,Hi,L,C,V=(x[ok] for x in(O,Hi,L,C,V)); cal=C.index; pc=C.shift(); A_=(np.fmax(Hi,pc)-np.fmin(L,pc)).rolling(14).mean().values; M=K.masks(O,Hi,L,C,V); rt=ratio(cal,list(C.columns)); u,d_=UP(C).values,DN(C).values
for tag,key in K.SHARE.items():
    al=C.notna().values&(d_ if "downtrend" in tag else u); x,i,dd,y,z,yr=block(tag,key,M[key].values,cal,(O,Hi,L,C),A_,1,4,20,None,.008,rt,al); by={int(a):round(float(pf(x[yr==a])),2) for a in sorted(set(yr))}
    res["shares"][tag]={"n":len(x),"pf10":float(pf(x+.007)),"pf35":float(pf(x+.0045)),"pf80":float(pf(x)),"win80":float((x>0).mean()),"win35":float((x>-.0045).mean()),"win10":float((x>-.007).mean()),"hold":float(dd.mean()),"avg80":100*float(x.mean()),"avg10":100*float((x+.007).mean()),"by_year":by,"others80":float(pf(y)),"late":{"n":len(z),"pf80":float(pf(z))},"worst_pct":100*float(x.min()),**conc(x,i)}
    q=res["shares"][tag]; print(f"S {key:18s} n {q['n']:5d} PF .80 {q['pf80']:.2f} .35 {q['pf35']:.2f} others {q['others80']:.2f} 10:15 {q['late']['pf80']:.2f} w/o5 {q['without_5_best_days']:.2f} one-a-day {q['one_trade_a_day']:.2f} win {100*q['win80']:.0f}",by,flush=True)
json.dump(res,open(OUT,"w"),indent=0); pickle.dump((O.tail(600),Hi.tail(600),L.tail(600),C.tail(600),V.tail(600)),open("/dev/shm/b5/sh_tail.pkl","wb"))
