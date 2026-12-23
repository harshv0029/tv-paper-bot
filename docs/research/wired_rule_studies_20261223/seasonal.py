import sys; sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from common import *
x=mh.load("idx1d",None); C=x.pivot(index="ts",columns="sym",values="c").sort_index().ffill(limit=5); print(C.apply(lambda c:c.first_valid_index()).dt.date.to_dict())
def jan(s):
    s=s.dropna(); out=[]
    for y in sorted(set(s.index.year))[1:]:
        q=s[s.index.year==y]; p=s[s.index.year==y-1]
        if len(q)<100 or not len(p): continue
        j=q[q.index.month==1].iloc[-1]; f5=q.iloc[4]; out.append((y,j/p.iloc[-1]-1,q.iloc[-1]/j-1,f5/p.iloc[-1]-1,q.iloc[-1]/f5-1))
    return pd.DataFrame(out,columns="y jan rest f5 rest5".split())
for s in("^NSEI","^BSESN","^NSEBANK","^NSEMDCP50","^CNXIT"):
    d=jan(C[s]); a=lambda c,r:(f"{r} after up {d[r][d[c]>0].mean()*100:.1f}% ({(d[c]>0).sum()} y, {(d[r][d[c]>0]>0).sum()} up) after down {d[r][d[c]<=0].mean()*100:.1f}% ({(d[c]<=0).sum()} y, {(d[r][d[c]<=0]>0).sum()} up)")
    print(s,len(d),a("jan","rest"),"|",a("f5","rest5"))
M=C.resample("ME").last().pct_change(fill_method=None)*100; M=M[M.index<"2026-12-01"]
sec=[c for c in C if c.startswith("^CNX")]+["^NSEBANK","^NSEI","^NSEMDCP50"]; t=[]
for s in sec:
    m=M[s].dropna()
    for k in range(1,13):
        v=m[m.index.month==k]; o=m[m.index.month!=k]
        if len(v)<8: continue
        half=v.index.year<=np.median(v.index.year); t.append((s,k,len(v),v.mean(),(v>0).sum(),v.mean()/(v.std()/len(v)**.5),v[half].mean(),v[~half].mean(),o.mean()))
T=pd.DataFrame(t,columns="idx month years avg up t first later other".split()); print(len(T),"cells, |t|>2:",(T.t.abs()>2).sum(),"expected by luck about",round(len(T)*.06,1)); print(T[(T.t.abs()>2)].sort_values("t").round(2).to_string(index=False))
print("same sign and beats other months in both halves:",((np.sign(T["first"]-T.other)==np.sign(T.later-T.other))).sum(),"of",len(T))
import main
syms=[s for s in main._load_nse_universe_from_file() if s.endswith(".NS")]; d=mh.load("1d",syms,"2016-01-01"); c=d.pivot(index="ts",columns="sym",values="c").sort_index(); v=d.pivot(index="ts",columns="sym",values="v").sort_index(); val=(c*v).rolling(60).median()
r=[]
for y in range(2017,2027):
    e=c.index[c.index.year==y-1][-1]; w=val.loc[e].dropna(); w=w[w>1e6]; q=w.rank(pct=True); m=(c[c.index.year==y][lambda z:z.index.month==1].iloc[-1]/c.loc[e]-1)*100; r.append((y,m[q.index[q>.9]].median(),m[q.index[q<.3]].median()))
r=pd.DataFrame(r,columns="y large small".split()); print(r.round(1).T.to_string()); print("small beat large in January:",(r.small>r.large).sum(),"of",len(r))
