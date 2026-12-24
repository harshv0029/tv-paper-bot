import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from common import *
d=load("d","1d"); d["net"]=d.g-.8
# B-2145: the family's own recent closed trades set the stop: at most half the average gain of the last 20 / 50, tighter stop when it wins under half
p=d.tag.str.split("__").str[4]; d["k"]=p.str.extract(r"atr(\d+d\d+)")[0].str.replace("d",".").astype(float); d["ex"]=p.str.extract(r"exit([^_]+)")[0]
d["rule"]=d.fam+"|"+p.str.replace(r"atr\d+d\d+_?","",regex=True)
out=[]
for r,g in d.groupby("rule"):
    ks=sorted(g.k.unique())
    if len(ks)<3: continue
    w=g.pivot_table(index=["ts","sym"],columns="k",values=["net","stop"]); xt=g.groupby(["ts","sym"]).xt.max()
    w=w.dropna(); 
    if len(w)<200: continue
    N,S=w["net"].to_numpy(),w["stop"].to_numpy(); ts=w.index.get_level_values(0).to_numpy(); x=xt.reindex(w.index).to_numpy(); base=ks.index(2.5) if 2.5 in ks else len(ks)//2
    o=np.argsort(x,kind="stable"); xs=x[o]; b=N[o,base]
    for look in(20,50):
        pos=np.searchsorted(xs,ts,side="left"); pick=np.full(len(w),base); tight=np.zeros(len(w),bool)
        for i,q in enumerate(pos):
            if q<look: continue
            z=b[q-look:q]; gain=z[z>0].mean() if (z>0).any() else 0
            ok=np.flatnonzero(S[i]<=.5*gain); pick[i]=ok[-1] if len(ok) else 0
            if (z>0).mean()<.5: pick[i]=max(0,min(pick[i],base)-1)
        i=np.arange(len(w)); use=pos>=look; y=N[i,pick][use]; f=N[i,base][use]; late=ts[use]>=np.datetime64("2022-01-01")
        out.append((r,look,use.sum(),pf(f),pf(y),pf(f[late]),pf(y[late]),max(pf(N[use][:,j]) for j in range(len(ks)))))
R=pd.DataFrame(out,columns="rule look n fixed scaled fixed22 scaled22 best_k".split())
print("B-2145 rules",len(R)); 
for l,g in R.groupby("look"): print(l,"median fixed",g.fixed.median(),"scaled",g.scaled.median(),"better",(g.scaled>g.fixed).sum(),"/",len(g),"since 2022 fixed",g.fixed22.median(),"scaled",g.scaled22.median(),"better",(g.scaled22>g.fixed22).sum(),"best single stop",g.best_k.median())
# B-2155 meta-label
u=pd.read_pickle(L+"u1d.pkl"); syms=sorted(u.sym.unique()); q=mh.load("1d",syms,"2016-01-01","2026-12-21"); C=q.pivot(index="ts",columns="sym",values="c").sort_index()
ix=mh.load("idx1d",["^NSEI","^INDIAVIX"]); I=ix.pivot(index="ts",columns="sym",values="c").reindex(C.index).ffill()
ft={"r20":C/C.shift(20)-1,"r120":C/C.shift(120)-1,"vol20":C.pct_change(fill_method=None).rolling(20).std(),"d200":C/C.rolling(200).mean()-1}
for k,z in ft.items(): u[k]=z.stack().reindex(pd.MultiIndex.from_arrays([u.ts,u.sym])).to_numpy()
n=I["^NSEI"]; M=pd.DataFrame({"vix":I["^INDIAVIX"],"n20":n/n.shift(20)-1,"n200":n/n.rolling(200).mean()-1,"br":(C>C.rolling(50).mean()).sum(axis=1)/C.notna().sum(axis=1)})
for k in M: u[k]=M[k].reindex(u.ts).to_numpy()
import json as J
sec={k:v["sector"] for k,v in J.load(open("docs/sector_map.json"))["map"].items()}; u["sec"]=u.sym.map(sec).fillna("none")
u["crl"]=np.log(u.cr.clip(lower=.01)); F=["r20","r120","vol20","d200","vix","n20","n200","br","crl","stop"]
ED={}
def design(z,fit):
    X=[np.ones(len(z))]
    for f in F:
        if fit: ED[f]=np.nanquantile(z[f],np.linspace(0,1,9)[1:-1])
        b=np.digitize(z[f].fillna(np.nanmedian(z[f])),ED[f]); X+= [(b==k).astype(float) for k in range(1,8)]
    for s in sorted(set(sec.values())): X.append((z.sec==s).astype(float).to_numpy())
    return np.column_stack(X)
def fitlog(X,y,w,lam=3.0):
    b=np.zeros(X.shape[1]); 
    for _ in range(25):
        p_=1/(1+np.exp(-X@b)); g=X.T@(w*(y-p_))-lam*b; H=(X*(w*p_*(1-p_))[:,None]).T@X+lam*np.eye(len(b)); s=np.linalg.solve(H,g); b+=s
        if abs(s).max()<1e-5: break
    return b
print("B-2155 walk forward: train on all earlier years (30-day gap), test the next year")
T=[]
for fam,g in [("all",u)]+list(u.groupby("fam")):
    if len(g)<3000: continue
    pr=[]
    for y in range(2020,2027):
        tr=g[g.ts<f"{y}-01-01"]; tr=tr[tr.ts<pd.Timestamp(f"{y}-01-01")-pd.Timedelta(days=45)]; te=g[g.ts.dt.year==y]
        if len(tr)<1500 or len(te)<30: continue
        w=1/tr.groupby("ts").net.transform("size").to_numpy(); w=w/w.mean()
        b=fitlog(design(tr,True),(tr.net>0).to_numpy(float),w); te=te.assign(p=1/(1+np.exp(-design(te,False)@b))); cut=np.median(1/(1+np.exp(-design(tr,False)@b))); pr.append(te.assign(cut=cut))
    z=pd.concat(pr); hi=z.p>z.cut; per=[(pf(q.net[q.p>q.cut]),pf(q.net)) for _,q in z.groupby(z.ts.dt.year)]
    T.append((fam,len(z),pf(z.net),hi.mean(),pf(z.net[hi]),pf(z.net[~hi]),sum(a>b for a,b in per),len(per)))
R=pd.DataFrame(T,columns="family n all kept_share kept skipped years_better years".split()); print(R.round(3).to_string(index=False)); u.to_pickle(L+"u1d.pkl")
