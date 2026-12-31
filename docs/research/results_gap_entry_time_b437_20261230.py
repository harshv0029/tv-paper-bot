# results-day gap up sold short, intraday bars: entry at open or later, out at the 14:45 bar's open (bot flattens 14:50)
import sys,os,json,gzip,collections
sys.path[:0]=[os.getcwd(),os.getcwd()+"/scripts",os.getcwd()+"/docs/research"]
import numpy as np,pandas as pd
import main as m, run_on_store as ROS, unwired_rules as U, results_gap_b437 as B
by=collections.defaultdict(list)
for r in json.load(gzip.open(sys.argv[1],"rt"))["items"]: by[r["symbol"]+".NS"].append(r["ist"])
live=[s for s in m.NSE_FULL_UNIVERSE if s in by]
def naive(d):
    i=pd.DatetimeIndex(d.index); d=d.copy(); d.index=i.tz_convert("Asia/Kolkata").tz_localize(None) if i.tz is not None else i; return d
for tf,ents in (("15m",("09:15","09:30","09:45","10:15","11:15")),("5m",("09:15","09:20","09:25","09:30","09:45")),("1h",("09:15","10:15","11:15"))):
    rows=collections.defaultdict(list); lo_d=None
    for s in live:
        d=ROS.bars(s,"1d"); f=ROS.bars(s,tf)
        if d is None or f is None or len(d)<120: continue
        d=naive(d.dropna()); f=naive(f.dropna()); d.index=d.index.normalize()
        o,h,l,c=(d[x].to_numpy(float) for x in("Open","High","Low","Close")); atr=U.atr14(h,l,c)
        gap=np.r_[np.nan,o[1:]/c[:-1]-1]; sd=pd.Series(gap).rolling(90).std().shift(1).to_numpy()
        op=d.index+pd.Timedelta(hours=9,minutes=15); days={k:g for k,g in f.groupby(f.index.normalize())}
        lo_d=min(filter(None,[lo_d,min(days)])) if days else lo_d
        for i in sorted({int(op.searchsorted(pd.Timestamp(t),side="right")) for t in by[s]}):
            if not 91<=i<len(c) or not np.isfinite(sd[i]) or gap[i]<.5*sd[i]: continue
            g=days.get(d.index[i])
            if g is None or len(g)<5: continue
            sc=float(g["Open"].iloc[0])/o[i]           # adjust for split-adjusted daily series
            if not .2<sc<5: continue
            last="14:15" if tf=="1h" else "14:45"
            T=g.index.strftime("%H:%M")
            for e in ents:
                w=g[(T>=e)&(T<=last)]
                if not len(w) or w.index[0].strftime("%H:%M")!=e: continue
                p=float(w["Open"].iloc[0]); 
                for k in(.5,1.,1.5,2.5):
                    st=p+k*atr[i-1]*sc; H=w["High"].to_numpy(float)[:-1] if tf!="1h" else w["High"].to_numpy(float)[:-1]; O=w["Open"].to_numpy(float)
                    hit=np.flatnonzero(H>=st); x=max(st,O[hit[0]]) if len(hit) else O[-1]
                    rows[e,k].append((str(d.index[i])[:10],-1,100*(1-x/p)))
    print(tf,"from",lo_d)
    for (e,k),r in rows.items():
        h=sorted(a[0] for a in r)[len(r)//2]; a=B.score(r,.17)
        byd=collections.defaultdict(float)
        for q in r: byd[q[0]]+=q[2]-.17
        top=set(sorted(byd,key=byd.get)[-5:])
        print(" ",e,k,a,"early",B.score([q for q in r if q[0]<h],.17)["pfnet"],"late",B.score([q for q in r if q[0]>=h],.17)["pfnet"],"ex5",B.score([q for q in r if q[0] not in top],.17)["pfnet"],"0.8:",B.score(r,.8)["pfnet"])
