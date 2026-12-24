import sys,os,numpy as np,pandas as pd,json
L=__import__("os").environ["STUDY_DIR"] + "/"
def pf(x):
    x=np.asarray(x,float); l=-x[x<0].sum(); return round(float(x[x>0].sum()/l),3) if l>0 else np.nan
PR=pd.read_pickle(L+"prem.pkl"); PR["sym"]=PR.sym+".NS"; PR["d"]=pd.to_datetime(PR.ts).dt.normalize(); IXP=PR[PR.sym=="NIFTY.NS"].set_index("d").prem.sort_index()
res=[]; rank=[]
for pre,side in(("d","long"),("ds","short")):
  for tf in("1d","4h","1h"):
    for s in("789","1012"):
      p=L+f"{pre}_{tf}_{s}.npz"
      if not os.path.exists(p): continue
      z=np.load(p); t=z["t"]; tg=np.array([str(x) for x in z["tags"]]); rule=np.array(["__".join(x.split("__")[:2])+"__"+"_".join(q for q in x.split("__")[4].split("_") if not q.startswith(("atr","exit","hold"))) for x in tg])
      # one observation per rule, stock and signal bar: the mean over its stop / exit cells
      d=pd.DataFrame(dict(rule=rule[t[:,0].astype(int)],sym=z["syms"][t[:,1].astype(int)],ts=t[:,2],net=t[:,4]-.8,f20=t[:,7],f60=t[:,8],held=t[:,5])).groupby(["rule","sym","ts"],as_index=False).mean()
      d["day"]=pd.to_datetime(d.ts,unit="s").dt.normalize(); d["y"]=d.day.dt.year; key=d.day if tf=="1d" else d.day-pd.tseries.offsets.BDay(1)
      m=d.assign(d=key).merge(PR[["sym","d","prem","resid","z","chg5"]],on=["sym","d"],how="left"); m["ix"]=IXP.reindex(m.d).ffill(limit=3).values
      for r,g in m.groupby("rule"):
        if len(g)<60: continue
        cut=g.y.quantile(.5)
        G=g
        def add(name,sel,has=None):
            g=G if has is None else G[has]  # premium filters: compared with the trades that have a premium at all
            if len(g)<60: return
            cut=g.y.quantile(.5); h=G[sel]
            if len(h)>=30: res.append((side,tf,r,name,len(g),pf(g.net),len(h),pf(h.net),pf(h.net[h.y<=cut]),pf(h.net[h.y>cut]),pf(g.net[g.y<=cut]),pf(g.net[g.y>cut]),round(100*float((h.net>0).mean()),2),round(float(h.net.mean()),4),round(float(h.held.mean()),2)))
        for w in("f20","f60"):
            for a,b in((0,1),(1,3),(3,6),(6,99)): add(f"{w}:{a}-{b}",(g[w]>=a)&(g[w]<b))
        add("prem<0",g.prem<0,g.prem.notna()); add("prem>0",g.prem>0,g.prem.notna()); add("resid<0",g.resid<0,g.resid.notna()); add("resid>0",g.resid>0,g.resid.notna()); add("z<-1",g.z<-1,g.z.notna()); add("z>1",g.z>1,g.z.notna()); add("chg5<0",g.chg5<0,g.chg5.notna()); add("chg5>0",g.chg5>0,g.chg5.notna()); add("nifty_prem<0",g.ix<0,g.ix.notna()); add("nifty_prem>0",g.ix>0,g.ix.notna())
        for w in("f20","f60"):
            q=g.dropna(subset=[w]).sort_values(w); c=q.groupby("ts").sym.transform("size"); q=q[c>=2]
            if q.ts.nunique()<20: continue
            f=q.groupby("ts").net; lo,hi=f.first(),f.last(); df=(lo-hi); rank.append((side,tf,r,w,len(df),pf(lo),pf(hi),round(df.mean(),3),round(df.mean()/(df.std()/np.sqrt(len(df))),2)))
R=pd.DataFrame(res,columns="side tf rule filter n pf n_f pf_f early_f late_f early late win avg held".split()); K=pd.DataFrame(rank,columns="side tf rule fall bars pf_small pf_big diff_pct t".split())
R.to_csv(L+"out_1223/b2119_b2121_filters.csv",index=False); K.to_csv(L+"out_1223/b2119_ranking.csv",index=False)
g=R.assign(better=(R.pf_f>R.pf),both=(R.early_f>R.early)&(R.late_f>R.late),up=(R.pf_f-R.pf),gt1=(R.pf_f>1)&(R.early_f>1)&(R.late_f>1),lift=(R.pf<=1)&(R.early_f>1)&(R.late_f>1))
print(g.groupby(["side","filter"]).agg(rules=("rule","size"),better=("better","sum"),both=("both","sum"),med=("up","median"),gt1=("gt1","sum"),lift=("lift","sum")).round(3).to_string())
print(K.groupby(["side","tf","fall"]).agg(rules=("rule","size"),small_better=("diff_pct",lambda v:int((v>0).sum())),med=("diff_pct","median"),t2=("t",lambda v:int((v>2).sum())),tm2=("t",lambda v:int((v<-2).sum()))).to_string())
