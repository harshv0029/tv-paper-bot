"""The shipped oi_washout.setup_lists against the research masks of daily24.py on 60 random days."""
exec(open("base.py").read())
import sys; sys.path.insert(0,sys.argv[1]); import oi_washout as W
TR,_c,_s=pickle.load(open("/dev/shm/b2/tr24.pkl","rb")); T=[]
for n in stk:
    x=SP[n].drop_duplicates("ts"); T.append(pd.DataFrame({"sym":n,"ts":x.ts,"o":x.Ao,"h":x.Ah,"l":x.Al,"c":x.Ac,"adj":x.Ac}))
T=pd.concat(T); ne_=elig.any(axis=1); ds=[d for d in cal[100:] if ne_[d]]; rng=np.random.default_rng(0); ds=sorted(rng.choice(ds,60,replace=False)); cnt={}; bad=[]
for d in ds:
    d=pd.Timestamp(d); i=cal.get_loc(d); syms=[k for k in stk if elig.loc[d,k]]; r=W.setup_lists({k:{"sym":k} for k in syms},T[(T.ts<=d)&(T.ts>d-pd.Timedelta(days=120))],d)
    for tag,v in W.SETUP_RULES.items():
        a={q["sym"] for q in r[v[0]]}; b={stk[j] for j in np.flatnonzero(TR[tag][i])}; z=cnt.setdefault(v[0],[0,0]); z[0]+=len(a&b); z[1]+=len(a|b)
        if a!=b: bad.append((str(d.date()),v[0],a^b))
print("match",cnt,len(bad),bad[:8])
