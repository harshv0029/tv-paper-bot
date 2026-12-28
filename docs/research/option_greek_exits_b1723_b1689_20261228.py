"""B-1723 (leave when delta falls under 0.30 or theta passes a cap) and B-1689 part 3 (stop width from the index's own move through Black-Scholes delta),
on the live quotes kept for View 6 paper trades, 19 days, one per contract, minute and trail. Greeks are recomputed at each 5-minute mark from the option's
own price and the index price (Black-Scholes, zero rate). Net of 0.8%. usage: python3 x.py idx5m_12.csv out.json"""
import sys,json,os,collections,math,datetime as dt
import numpy as np,pandas as pd
sys.path[:0]=['.','scripts',os.path.dirname(os.path.abspath(__file__))]
import option_real_prices_20261228 as R, run_on_store as S
new=pd.read_csv(sys.argv[1],names=['sym','ts','o','h','l','c','v','asof'])
def five(sym):
    a=S.bars(sym,'5m'); w={int((t-pd.Timedelta(hours=5,minutes=30)).timestamp())+300:p for t,p in zip(a.index,a.Close)}
    b=new[new.sym==sym]; w.update({int(t)+300:p for t,p in zip(b.ts,b.c)}); return w
px={u:five(s) for u,s in {'NIFTY':'^NSEI','SENSEX':'^BSESN','BANKNIFTY':'^NSEBANK','FINNIFTY':'NIFTY_FIN_SERVICE.NS','MIDCPNIFTY':'NIFTY_MID_SELECT.NS'}.items()}
Nc=lambda x:0.5*(1+math.erf(x/math.sqrt(2)))
def bs(S0,K,T,v,ce):
    s=v*math.sqrt(T); d1=(math.log(S0/K)+s*s/2)/s; d2=d1-s; n=math.exp(-d1*d1/2)/math.sqrt(2*math.pi)
    p=S0*Nc(d1)-K*Nc(d2); return (p if ce else p-S0+K),(Nc(d1) if ce else Nc(d1)-1),-S0*n*v/(2*math.sqrt(T))/365
def greeks(p,S0,K,T,ce):
    lo,hi=.02,2.5
    if T<=0 or p<=max(0,(S0-K) if ce else (K-S0))+.05: return None
    for _ in range(40):
        m=(lo+hi)/2
        if bs(S0,K,T,m,ce)[0]<p: lo=m
        else: hi=m
    _,d,t=bs(S0,K,T,m,ce); return abs(d),-t/p
T=json.load(open('docs/tables/fno_momo_paper_trades.json'))['rows']; P=collections.defaultdict(dict)
for t in T:
    for ts,p in json.loads(t.get('price_path') or '[]'):
        if p and p>0: P[(t['day'],t['contract'])][ts]=p
P={k:sorted(v.items()) for k,v in P.items()}
rows=[];seen=set()
for t in T:
    u=t['underlying']
    if t['status']=='open' or u not in px or t['tag'].startswith('gtt') or (t['day'],t['contract']) not in P: continue
    tr=t['tag'].split('__')[-2]; k=(t['contract'],int(t['opened_ts']//60),tr)
    if k in seen: continue
    M=json.loads(t.get('entry_meta') or '{}').get('metrics') or {}; o,e=t['opened_ts'],float(t['entry_price'])
    import re
    w=re.search(r'trail(\d+)',tr); h=re.search(r'hold(\d+)',tr); dte=M.get('days_to_expiry')
    if not w or not dte or not M.get('delta'): continue
    seen.add(k); w=int(w[1])/100; hold=int(h[1])*60 if h else 1e9; _,K,r=t['contract'].split()[:3]; K=float(K); ce=r=='CE'
    d=dt.date.fromisoformat(t['day']); eod=dt.datetime(d.year,d.month,d.day,15,10,tzinfo=R.IST).timestamp()
    q=[];last=o
    for ts,p in P[(t['day'],t['contract'])]:
        if ts<=o: continue
        if ts-last>600 : break
        q.append((ts,p)); last=ts
        if ts>=min(eod,o+hold): break
    if not q: continue
    b=int(o//300*300); hh=[px[u].get(b-300*i) for i in range(13)]
    sig=(np.std(np.diff(np.log(hh[::-1]))) if None not in hh else None); s0=px[u].get(b)
    g={}   # greeks at 5-minute marks, usable from the mark on
    def gk(ts,p):
        m=int(ts//300*300)
        if m<=o: return None
        if m not in g:
            sx=px[u].get(m); g[m]=greeks(p,sx,K,(dte-(m-o)/86400)/365,ce) if sx else None
        return g[m]
    def run(width,rule=None,arm=0):
        pk=e
        for ts,p in q:
            if p<=pk*(1-width): return p
            if rule:
                z=gk(ts,p)
                if z and rule(z): return p
            pk=max(pk,p)
        return q[-1][1]
    out={'own trail':run(w)}
    for c in (.35,.30,.25): out[f'own trail or delta under {c}']=run(w,lambda z,c=c:z[0]<c)
    for c in (.1,.2,.3,.5): out[f'own trail or theta over {c:.0%} of the premium a day']=run(w,lambda z,c=c:z[1]>c)
    out['trail 10%']=run(.10); out['trail 10% or delta under 0.3']=run(.10,lambda z:z[0]<.3)
    if sig and s0:
        for m in (1,2,3,4,6):
            wd=min(.5,m*abs(M['delta'])*sig*s0/e); out[f'trail = {m} x normal 5-minute index move x delta']=run(wd)
    rows.append((t['day'],w,{a:100*(p/e-1)-.8 for a,p in out.items()}))
res={}
full=[r for r in rows if len(r[2])==15]; days=sorted({r[0] for r in full}); mid=days[len(days)//2]
for k in full[0][2]:
    x=[(d,r[k]) for d,_,r in full]; s=R.stats([n for _,n in x]); bd=collections.defaultdict(float)
    for d,n in x: bd[d]+=n
    top=max(bd,key=bd.get); s.update(no_best_day=R.stats([n for d,n in x if d!=top])['pfnet'],first=R.stats([n for d,n in x if d<mid])['pfnet'],second=R.stats([n for d,n in x if d>=mid])['pfnet'],days_up=sum(v>0 for v in bd.values()),days=len(bd)); res[k]=s; print(k,s)
json.dump(res,open(sys.argv[2],'w'),indent=1)
