"""B-2361 to B-2364: book 24's four daily rules for View 8, one row each with the numbers by year. Usage: daily24.py <out.json>"""
import json,sys
exec(open("base.py").read()); from sig24 import setups
GL=setups(O,Hi,L,C); GS=setups(-O,-L,-Hi,-C); S50=C.rolling(50).mean(); tu=(C>S50)&(S50>S50.shift(10)); td=(C<S50)&(S50<S50.shift(10)); out=[]; TR={}
for nm,tag,dr,f,k,ex,hd,sg in(("doji80","book24_fut__rejectionday__long__1d__atr4d0_exitfixed_h20__v1",1,None,4,"time",20,"book 24: a wide day that opens and closes in its top fifth"),
    ("doji80","book24_fut__rejectionday_downtrend__short__1d__atr0d5_tp3R_h5__v1",-1,td,.5,"3R",5,"book 24: a wide day that opens and closes in its bottom fifth, in a falling share"),
    ("failednewlow","book24_fut__failednewlow_downtrend__long__1d__atr4d0_tp1d5R_h20__v1",1,td,4,"1.5R",20,"book 24: a new low inside the old low bar's range that fails, in a falling share"),
    ("popgun","book24_fut__popgun_downtrend__short__1d__atr0d5_tp3R_h20__v1",-1,td,.5,"3R",20,"book 24: popgun (inside day, outside day, close below it), in a falling share")):
    m=(GL if dr>0 else GS)[nm][0]&elig; m=(m if f is None else m&f).values; pt=paths(m,dr); r,d=sim(pt,k,ex,hd); x=r-.001; i=pt[5]; y=cal[i].year; TR[tag]=m
    out.append({"tag":tag,"family":"fno_oi","grp":"stk","sig":sg,"src":"docs/research/books_17_25/daily24.py (B-2361 to B-2364)","dir":"long" if dr>0 else "short","k":k,"exit":ex,"hold":hd,"pfnet":round(float(pf(x)),4),"pf35":round(float(pf(r-.0035)),4),"pf_2123":round(float(pf(x[y<2024])),4),"pf_2426":round(float(pf(x[y>=2024])),4),"n_2426":int((y>=2024).sum()),"avg_net_pct":round(100*float(x.mean()),4),"win_pct":round(100*float((x>0).mean()),3),"n":len(x),"avg_hold_days":round(float(d.mean()),4),"ret_per_day_pct":round(100*float(x.mean()/d.mean()),4),"days":int(len(np.unique(i))),"by_year":{str(a):round(float(pf(x[y==a])),2) for a in sorted(set(y))}})
    print(tag,out[-1]["pfnet"],out[-1]["pf35"],out[-1]["n"],out[-1]["win_pct"],out[-1]["avg_hold_days"],out[-1]["by_year"])
json.dump(out,open(sys.argv[1],"w")); pickle.dump((TR,cal,stk),open("/dev/shm/b2/tr24.pkl","wb"))
