"""B-2367: the 27 View 7 book cells as the real side would trade them: the shipped daily exits and hedge, plus a stop on the index level at which the
set has lost MULT x its base, seen all day (day's low / high of the near future, a gap costs its opening price). Usage: realrep.py <SYM> <out.pkl>"""
import sys,pickle,json,os,time
SYM=sys.argv[1]; OUT=sys.argv[2]; src=open(os.environ["OB19"]).read(); src=src[:src.index("\nNAMES=")]
exec(src)
sys.path.insert(0,os.environ["REPO"]); import fno_book_paper as BK, fno_ratio_paper as P
if os.path.exists(os.environ["REPO"]+"/fo_book_real.py") and os.environ.get("SHIPPED"): import fo_book_real as R; levels,vols,leg_at=R.levels,R.vols,R.leg_at
else: exec(open(os.environ["LEV"]).read())
f=[]
for y in range(2021,2027):
    d=pd.read_csv(f"{C}fno_nse__{y}.csv.gz",usecols="date sym typ exp o h l c".split()); f.append(d[(d.sym==SYM)&(d.typ=="IDF")&(d.c>0)&(d.l>0)])
f=pd.concat(f).sort_values(["date","exp"]).drop_duplicates("date").set_index("date"); k_=pd.Series(spot,days)/f.c.reindex(days); Od,Hd,Ld=((f[x].reindex(days)*k_).values for x in "ohl")
NM={"putladder":"putladder","put1x2":"put1x2","revironfly":"ironfly1","strangle05":"strangle0.5","straddle":"straddle","collar":"collar","covcall":"covcall","put05":"shortput.5","put1":"shortput1","jade":"jade","covcallitm":"covcall_itm","callspreadput":"bullcall_np","callratioput":"call_ladder_np","futput":"fut_put","riskrev":"riskrev_up"}
CR={"revironfly","strangle05","straddle"}; V={v["kind"]:v for v in BK.variants()}
lo60=s; pop=(s/s.shift(5)-1>.02).values; dip=(s/s.shift(5)-1<-.02).values; ON={None:np.ones(N,bool),"ivmad":ivs.values>mad30,"up":up,"pop5":pop,"dip5":dip}
BK.fut_leg=lambda u,side,sp: {"option_type":"FUT","side":side,"ref":sp,"last":0.0,"strike":0.0}
def one(v,i,mult):
    L=legs(NM[v["shape"]],i,v["dte"]); 
    if not L or len({(a,b,c) for a,b,c,_ in L})<len(L): return None
    z=EMs[(i,v["dte"])]; S=z[3]; b=min(ei[z[0]],N-1); sg=-1 if v["shape"] in CR else 1
    if b<=i or exps[z[0]]>days[-1]: return None
    G=[];M=[];prem=0;cost=0
    for e,cp,j,n in L:
        n*=sg
        if cp=="F": G.append({"option_type":"FUT","side":n,"strike":0.0}); M.append(spot[i:b+1].astype(float)); cost+=.0005*spot[i]; continue
        K,_,_,Vc,Vp=B[e]
        if not (Vc if cp=="C" else Vp)[i,j]>=20: return None
        m=mark(e,cp,j,i,b)
        if not np.isfinite(m).all(): return None
        G.append({"option_type":"CE" if cp=="C" else "PE","side":n,"strike":float(K[j])}); M.append(m); prem+=n*m[0]; cost+=.008*abs(n)*m[0]
    M=np.array(M); base=max(abs(prem),.35*S); bud=mult*(v["sl"] or 1)*base if v["sl"] else mult*base
    yr=lambda q: max((ed[z[0]]-dd[i+q]).days,.3)/365
    meta={"spot":spot[i],"straddle":S,"base":base,"sessions":b-i}; lg2=[]; lv=levels(G,M[:,0],spot[i],yr(0),bud); w0=lv["worst"]
    sd=np.array([g["side"] for g in G]); pnl=0.0; extra=0.0
    for q in range(1,b-i+1):
        d=i+q; allg=G+[x for x in lg2 if not x.get("out")]; px=list(M[:,q-1])+[spot[d-1]]*(len(allg)-len(G)); o_,l_,h_=(Od[d],Ld[d],Hd[d])
        hit=None
        if np.isfinite(o_):
            if lv["lo"] and l_<=lv["lo"]: hit=(min(o_,lv["lo"]),1.1)
            if lv["hi"] and h_>=lv["hi"]: hit=(max(o_,lv["hi"]),1.0) if hit is None or o_>spot[d-1] else hit
        if hit:
            x,sh=hit; vs=vols(allg,px,spot[d-1],yr(q-1)); t=yr(q); px2=[leg_at(g,p,None if u is None else u*sh,spot[d-1],t,x) for g,p,u in zip(allg,px,vs)]
            pnl+=sum(g["side"]*(b_-a_) for g,a_,b_ in zip(allg,px,px2)); extra=sum(.01*abs(g["side"])*b_ for g,b_ in zip(allg,px2) if g["option_type"]!="FUT"); pnl=max(pnl,-1e9); why="stop"; break
        px2=list(M[:,q])+[spot[d]]*(len(allg)-len(G)); pnl+=sum(g["side"]*(b_-a_) for g,a_,b_ in zip(allg,px,px2)); why="end"
        for g in lg2:
            if not g.get("out"): g["last"]=spot[d]-g["ref"]
        if q==b-i: break
        w=BK.daily_exit(v,meta,pnl,q)
        if w: why=w; break
        if v["hedge"]:
            n0=(len(lg2),sum(bool(g.get("out")) for g in lg2)); tmp=lg2; BK.hedge(v,meta,tmp,"X",spot[d])
            if (len(lg2),sum(bool(g.get("out")) for g in lg2))!=n0:
                al=G+[x for x in lg2 if not x.get("out")]; o1=lv; lv=levels(al,list(M[:,q])+[spot[d]]*(len(al)-len(G)),spot[d],yr(q),max(bud+pnl,.1*bud)); lv=dict(lv,lo=max((x for x in(o1['lo'],lv['lo']) if x),default=None),hi=min((x for x in(o1['hi'],lv['hi']) if x),default=None))   # Kotak's stops never move away from the price
    cost+=.0005*sum(g["ref"] for g in lg2); return (pnl-cost-extra)/spot[i],q,why,w0/spot[i],base/spot[i]
res=[]
for kind,v in V.items():
    a=np.flatnonzero(ON[v["filter"]]&np.array([(i,v["dte"]) in EMs for i in range(N)]))
    for mult in [float(x) for x in os.environ.get("MULTS","1,1.5,2,3").split(",")]:
        done={}
        for ph in range(5):
            free=ph
            for i in a:
                if i<free: continue
                if i not in done: done[i]=one(v,i,mult)
                r=done[i]
                if r is None: continue
                res.append((SYM,kind,mult,days[i],*r)); free=i+r[1]
pickle.dump(res,open(OUT,"wb")); print(SYM,len(res),f"{time.time()-T0:.0f}s")
