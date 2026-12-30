import sys,os,json,gzip
sys.path[:0]=[os.getcwd(),os.getcwd()+"/scripts",os.getcwd()+"/docs/research"]
import numpy as np,pandas as pd,collections
import main as m, run_on_store as ROS, unwired_rules as U
import results_gap_b437 as B
by=collections.defaultdict(list)
for r in json.load(gzip.open(sys.argv[1],"rt"))["items"]: by[r["symbol"]+".NS"].append(r["ist"])
live=[s for s in m.NSE_FULL_UNIVERSE if s in by]
print("live",len(m.NSE_FULL_UNIVERSE),"with results",len(live))
def tr(df,times,k,fade):
    o,h,lo,c=(df[x].to_numpy(float) for x in("Open","High","Low","Close")); atr=U.atr14(h,lo,c)
    gap=np.r_[np.nan,o[1:]/c[:-1]-1]; sd=pd.Series(gap).rolling(90).std().shift(1).to_numpy()
    op=pd.DatetimeIndex(df.index)+pd.Timedelta(hours=9,minutes=15); out=[]
    for i in sorted({int(op.searchsorted(pd.Timestamp(t),side="right")) for t in times}):
        if not 91<=i<len(c) or not np.isfinite(sd[i]) or abs(gap[i])<.5*sd[i]: continue
        g=1 if gap[i]>0 else -1; side=-g if fade else g
        st=o[i]-side*k*atr[i-1]; hit=lo[i]<=st if side>0 else h[i]>=st
        px=st if hit else c[i]; out.append((str(df.index[i])[:10],side,100*side*(px/o[i]-1),"up" if g>0 else "down"))
    return out
bars={s:ROS.bars(s,"1d").dropna() for s in live}
res={}
for k in B.STOPS:
  for fade in(0,1):
    rows=[x for s in live if len(bars[s])>120 for x in tr(bars[s],by[s],k,fade)]
    for side in(1,-1):
        sel=[r for r in rows if r[1]==side]; half=sorted(r[0] for r in sel)[len(sel)//2]
        for cost in(.1,.17,.8):
            a=B.score(sel,cost); e=B.score([r for r in sel if r[0]<half],cost)["pfnet"]; l=B.score([r for r in sel if r[0]>=half],cost)["pfnet"]
            byd=collections.defaultdict(float)
            for r in sel: byd[r[0]]+=r[2]-cost
            top=set(sorted(byd,key=byd.get)[-5:]); x5=B.score([r for r in sel if r[0] not in top],cost)["pfnet"]
            res[f"{'fade' if fade else 'follow'}|{'long' if side>0 else 'short'}|{k}|{cost}"]=dict(a,early=e,late=l,ex5=x5)
for k,v in res.items():
    if "|0.17" in k or "|0.8" in k: print(k,v)
json.dump(res,open(sys.argv[2],"w"))
