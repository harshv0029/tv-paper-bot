import sys,glob,numpy as np,pandas as pd,warnings,time; warnings.filterwarnings("ignore"); T0=time.time(); S,part=sys.argv[1:3]; C0="/home/user/tv-paper-bot/.market_data_cache/"
I=pd.read_csv(C0+"idx1d__all.csv.gz"); I["date"]=pd.to_datetime(I.date,errors="coerce"); g=lambda s:I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); V=g("^INDIAVIX").c; BK=[0,11,13,15,17,20,25,99]; LB=["under 11","11-13","13-15","15-17","17-20","20-25","over 25"]; cut=lambda x:pd.cut(x,BK,labels=LB)
pf=lambda x:x[x>0].sum()/-x[x<0].sum() if (x<0).any() else np.nan
def tab(d,ttl): z=d.groupby("vix",observed=False).agg(n=("x","size"),hit=("hit",lambda h:round(100*h.mean(),1)),pf=("x",lambda x:round(pf(x),2)),avg=("x",lambda x:round(100*x.mean(),2))); print("\n"+ttl); print(z.T.to_string())
if part=="opt":
    R=[]
    for f in sorted(glob.glob(C0+"fno_nse__*.csv.gz")):
        d=pd.read_csv(f,usecols=["date","sym","typ","exp","strike","cp","o","h","l","c","vol","und"]); R.append(d[(d.typ=="IDO")&d.sym.isin(["NIFTY","BANKNIFTY"])&(d.vol>0)])
    d=pd.concat(R); d["date"]=pd.to_datetime(d.date); d["exp"]=pd.to_datetime(d.exp); spot={"NIFTY":g("^NSEI"),"BANKNIFTY":g("^NSEBANK")}; days=sorted(d.date.unique()); nx=dict(zip(days[:-1],days[1:])); nf=dict(zip(days[:-5],days[5:])); B=[];ST=[]
    idx=d.set_index(["sym","exp","strike","cp","date"]).sort_index(); K=idx[["o","h","l","c"]].to_dict("index")
    for (s,t),x in d.groupby(["sym","date"]):
        if t not in nf or t not in V.index or t not in spot[s].index: continue
        sp=spot[s].c[t]; v=V[t]; e=[q for q in sorted(x.exp.unique()) if 7<=(q-t).days<=40]
        if not e: continue
        y=x[x.exp==e[0]]; cand=set(y[y.cp=="CE"].strike)&set(y[y.cp=="PE"].strike)
        if not cand: continue
        k=min(cand,key=lambda q:abs(q-sp)); legs=[]; seq=days[days.index(t)+1:days.index(t)+6]
        for cp in("CE","PE"):
            b0=K.get((s,e[0],k,cp,seq[0])); 
            if not b0 or not b0["o"]>0: break
            legs.append([K.get((s,e[0],k,cp,q)) for q in seq])
            e0=b0["o"]; hit=b0["l"]<=.7*e0; B.append((v,s,"same day, 30% stop",hit,(-.3 if hit else b0["c"]/e0-1)-.008))
        if len(legs)==2 and all(all(z) for z in legs):
            cr=legs[0][0]["o"]+legs[1][0]["o"]; val=[a["c"]+b["c"] for a,b in zip(*legs)]; h=next((z for z in val if z>=1.3*cr),None); ST.append((v,s,"5 days",h is not None,(cr-(h if h else val[-1]))/cr-.016)) 
    for n,Z in(("bought at-the-money option, same day, 30% stop, 0.8%",B),("sold at-the-money straddle, 5 sessions, out when 30% dearer at a close, 0.8% a leg",ST)):
        q=pd.DataFrame(Z,columns="v s w hit x".split()); q["vix"]=cut(q.v); tab(q,n); q.to_pickle(S+f"/vix/opt{len(Z)}.pkl")
if part=="rules":
    sys.path.insert(0,S+"/wv11"); import json,pickle; exec(open("/dev/shm/b5/base.py").read().replace('"sp.pkl"','"/dev/shm/b5/sp.pkl"').replace("from math","from math")); import book_rules as K1, book_rules2 as K2; gg=lambda s:I[I.sym==s].drop_duplicates("date").set_index("date").sort_index(); vx=gg("^INDIAVIX").c.reindex(cal).ffill(limit=3); M=K1.masks(O,Hi,L,C,V_:=globals()["V"]); E=elig.values.astype(bool); R=[]
    D=dict(o=O,h=Hi,l=L,c=C,v=globals()["V"]); M2=K2.masks(D,[x[0] for x in K2.FUT.values() if x[0][0] in"nd"]); M={**M,**M2}; FU={**K1.FUT,**K2.FUT}; vc=vx.values
    for t,(key,k,hd,tg,sd) in FU.items():
        if key not in M: continue
        p=paths(M[key].values.astype(bool)&E,sd); x,dd=sim(p,k,{None:"time",1:"1R",1.5:"1.5R",3:"3R"}[tg],hd); i=p[5]; h=x<=-k*p[4]*.999; z=np.minimum(i+dd,T-1); R.append(pd.DataFrame({"tag":t,"sd":sd,"k":k,"v":vc[i],"x":x-.001,"hit":h,"chg":np.array([np.nanmax(vc[a+1:b+1])/vc[a]-1 if b>a else 0 for a,b in zip(i,z)]),"i":i}))
    q=pd.concat(R); q["vix"]=cut(q.v); q.to_pickle(S+"/vix/rules.pkl"); tab(q[q.sd>0],"the bot's book rules, buys on stock futures 2021-26"); tab(q[q.sd<0],"the same, sells"); q["vix"]=pd.cut(q.chg,[-1,0,.05,.1,.2,.4,9],labels=["no rise","0-5%","5-10%","10-20%","20-40%","over 40%"]); tab(q[q.sd>0],"buys, by the highest rise of VIX while open"); tab(q[q.sd<0],"sells, by the highest rise of VIX while open")
    # known at entry: yesterday's VIX change and its level against its own 60-day mean
    c1=(vx/vx.shift(5)-1).values; rel=(vx/vx.rolling(60).mean()).values; q["vix"]=pd.cut(c1[q.i],[-1,-.1,0,.1,.2,9],labels=["5-day fall >10%","fall 0-10%","rise 0-10%","10-20%",">20%"]); tab(q[q.sd>0],"buys, by VIX change in the 5 sessions before entry"); q["vix"]=pd.cut(rel[q.i],[0,.85,1,1.15,1.35,9],labels=["<0.85","0.85-1","1-1.15","1.15-1.35",">1.35"]); tab(q[q.sd>0],"buys, VIX against its own 60-day mean")
if part=="com":
    Q=[]
    for s,n in(("CL=F","crude"),("GC=F","gold"),("SI=F","silver"),("NG=F","gas"),("HG=F","copper")):
        d=g(s); d=d[(d.o>0)&(d.l>0)&(d.index>="2010")]; pc=d.c.shift(); a=((np.maximum(d.h,pc)-np.minimum(d.l,pc)).rolling(14).mean()/d.c).values; v=V.reindex(d.index).ffill(limit=3).values; o,h,l,c=(d[k].values for k in"ohlc")
        for i in range(20,len(d)-6):
            if not v[i]>0: continue
            for sd in(1,-1):
                e=o[i+1]; adv=(1-l[i+1:i+6].min()/e) if sd>0 else h[i+1:i+6].max()/e-1; hit=adv>=.03; Q.append((v[i],n,sd,hit,(-.03 if hit else sd*(c[i+5]/e-1))-.0008,adv>=2.5*a[i]))
    q=pd.DataFrame(Q,columns="v n sd hit x hitA".split()); q["vix"]=cut(q.v); tab(q,"crude, gold, silver, gas, copper, 5 sessions, 3% stop"); print("2.5 ATR stop hit %",(100*q.groupby("vix",observed=False).hitA.mean()).round(1).to_dict())
if part=="cor":
    n=g("^NSEI"); r=((n.h-n.l)/n.c.shift()); j=pd.DataFrame({"v":V,"n1":r.shift(-1),"n5":(n.h.rolling(5).max()-n.l.rolling(5).min()).shift(-5)/n.c,"chg":V.pct_change(),"ret":n.c.pct_change()}).dropna(); print("sessions",len(j),j.index[0].date()); print("NIFTY: VIX against next day's range",round(j.v.corr(j.n1),2),"next 5 days",round(j.v.corr(j.n5),2),"rank",round(j.v.rank().corr(j.n5.rank()),2),"| VIX change against NIFTY's move the same day",round(j.chg.corr(j.ret),2))
    b=g("^NSEBANK"); r=((b.h-b.l)/b.c.shift()).shift(-1); print("BANKNIFTY next day",round(V.corr(r),2)); print("today",V.tail(3).round(2).to_dict())
    import json; U=set(json.load(open(S+"/ob/syms.json"))); d=pd.concat([x[x.sym.isin(U)] for x in(pd.read_csv(f) for f in sorted(glob.glob(C0+"1d__*.csv.gz"))[3:])]); d["date"]=pd.to_datetime(d.date); d=d.sort_values(["sym","date"]); d["r"]=(d.h-d.l)/d.groupby("sym").c.shift(); d["rn"]=d.groupby("sym").r.shift(-1); d["v"]=d.date.map(V); m=d.dropna(subset=["rn","v"]); m=m[m.rn<.5]; cs=m.groupby("sym").apply(lambda x:x.v.corr(x.rn) if len(x)>500 else np.nan).dropna(); print("shares with 2+ years",len(cs),"correlation median",round(cs.median(),2),"positive",round((cs>0).mean(),3),"over 0.2",round((cs>.2).mean(),2)); dm=m.groupby("date").agg(r=("rn","mean"),v=("v","first")); print("average share range the next day against VIX",round(dm.r.corr(dm.v),2)); print("lowest",cs.sort_values().head(5).round(2).to_dict(),"highest",cs.sort_values().tail(5).round(2).to_dict())
print(part,f"{time.time()-T0:.0f}s")
