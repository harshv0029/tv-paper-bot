"""B-1689 (Black-Scholes rules) and B-1724 (VIX last 5/15 minutes). Part A: 5 years of daily index options (NSE store), at-the-money bought at the
open, sold at the close, by yesterday's implied over 20-day realised volatility. Part B: View 6 paper trades with real quotes, one per contract, minute and trail."""
import sys,json,os,collections,math,datetime as dt
import numpy as np,pandas as pd
sys.path[:0]=['.','scripts',os.path.dirname(os.path.abspath(__file__))]
import option_real_prices_20261228 as R, run_on_store as S
os.environ.setdefault('X','')
out={}
def grp(name,rows,edges):   # rows (day,x,net)
    o={}
    lab=[]
    for lo,hi in zip((-9e9,)+edges,edges+(9e9,)):
        g=[(d,n) for d,x,n in rows if lo<x<=hi]
        if len(g)<20: continue
        s=R.stats([n for _,n in g]); bd=collections.defaultdict(float)
        for d,n in g: bd[d]+=n
        top=max(bd,key=bd.get); s['no_best_day']=R.stats([n for d,n in g if d!=top]).get('pfnet'); ds=sorted(bd); mid=ds[len(ds)//2]
        s['halves']=[R.stats([n for d,n in g if d<mid]).get('pfnet'),R.stats([n for d,n in g if d>=mid]).get('pfnet')]; s['days']=len(bd)
        o[f'{lo:g}..{hi:g}'.replace('-9e+09','').replace('9e+09','')]=s
    out[name]=o; print('==',name); [print('  ',k,v) for k,v in o.items()]
# A
import market_history as mh
d=pd.read_pickle(sys.argv[1]); print(d.columns.tolist(),len(d))
q=mh.load('idx1d',['^NSEI','^NSEBANK'],'2020-01-01'); m={'^NSEI':'NIFTY','^NSEBANK':'BANKNIFTY'}
N=lambda x:0.5*(1+math.erf(x/math.sqrt(2)))
allr=[]
for s,g in q.groupby('sym'):
    u=m[s]; g=g.set_index('ts').sort_index(); c,o=g.c,g.o; rv=np.log(c).diff().rolling(20).std()*np.sqrt(252)
    x=d[(d.sym==u)&(d.vol>0)].copy(); x=x[(x.exp-x.date).dt.days>=1]; x=x[x.exp==x.groupby('date').exp.transform('min')]
    sp=c.reindex(x.date).to_numpy(); x['gap']=np.abs(x.strike-sp); a=x.sort_values('gap').groupby(['date','cp']).first().reset_index()
    pv=a.pivot(index='date',columns='cp',values='c').dropna(); ex=a.groupby('date').exp.first()
    T=((ex-ex.index).dt.days/365).reindex(pv.index); iv=(pv.C+pv.P)/2/(0.3989*2/1*c.reindex(pv.index)*np.sqrt(T))*1.0  # straddle/2 = 0.399 S iv sqrt(T)
    iv=(pv.C+pv.P)/(2*0.3989*c.reindex(pv.index)*np.sqrt(T)); ratio=(iv/rv.reindex(iv.index)).shift(1)
    x['gapo']=np.abs(x.strike-o.reindex(x.date).to_numpy()); b=x[x.o>0].sort_values('gapo').groupby(['date','cp']).first().reset_index()
    for r in b.itertuples():
        z=ratio.get(r.date)
        if z==z and z is not None: allr.append((str(r.date)[:10],float(z),100*(r.c/r.o-1)-0.8))
grp('A daily 2021-2026: implied / realised, NIFTY and BANKNIFTY at-the-money, bought at the open, sold at the close',allr,(0.7,0.85,1.0,1.2,1.5))
# B
new=pd.read_csv(sys.argv[2],names=['sym','ts','o','h','l','c','v','asof'])
def five(sym):
    a=S.bars(sym,'5m'); b=new[new.sym==sym]; e=dict(zip(b.ts,b.c)); w={}
    for t,p in zip(a.index,a.Close): w[int((t-pd.Timedelta(hours=5,minutes=30)).timestamp())+300]=p
    w.update({t+300:p for t,p in e.items()}); return w
SY={'NIFTY':'^NSEI','SENSEX':'^BSESN','BANKNIFTY':'^NSEBANK','FINNIFTY':'NIFTY_FIN_SERVICE.NS','MIDCPNIFTY':'NIFTY_MID_SELECT.NS'}
px={u:five(s) for u,s in SY.items()}; vix=five('^INDIAVIX')
rvd={u:None for u in SY}
for u,s in SY.items():
    try: g=mh.load('idx1d',[s],'2026-08-01').set_index('ts').c.sort_index(); rvd[u]=(np.log(g).diff().rolling(20).std()*np.sqrt(252)*100).shift(1)
    except Exception as e: print(u,repr(e)[:80])
T=json.load(open('docs/tables/fno_momo_paper_trades.json'))['rows']; seen=set(); B={k:[] for k in ('iv_rv','proj','v5','v15')}; pers={k:[] for k in B}
for t in T:
    if t['status']=='open' or t.get('net_pct') is None or t['underlying'] not in SY: continue
    tr=t['tag'].split('__')[-2]; k=(t['contract'],int(t['opened_ts']//60),tr)
    if k in seen: continue
    seen.add(k); M=json.loads(t.get('entry_meta') or '{}').get('metrics') or {}; o=t['opened_ts']; n=float(t['net_pct']); u=t['underlying']; b=int(o//300*300)
    day=pd.Timestamp(t['day'])
    rv=rvd[u].asof(day) if rvd[u] is not None and len(rvd[u].dropna()) else None
    if M.get('iv_pct') and rv and rv==rv: B['iv_rv'].append((t['day'],M['iv_pct']/rv,n))
    h=[px[u].get(b-300*i) for i in range(13)]
    if M.get('delta') and None not in h and M.get('gamma') is not None:
        sd=np.std(np.diff(np.log(h[::-1])))*math.sqrt(6)*h[0]      # one-sigma index move of the next 30 minutes from the last hour
        pr=abs(M['delta'])*sd+0.5*M['gamma']*sd*sd+(M.get('theta_per_day') or 0)*0.5/6.25
        B['proj'].append((t['day'],100*pr/float(t['entry_price']),n))
    v=[vix.get(b-300*i) for i in (0,1,3)]
    if None not in v: B['v5'].append((t['day'],100*(v[0]/v[1]-1),n)); B['v15'].append((t['day'],100*(v[0]/v[2]-1),n))
print({k:len(v) for k,v in B.items()},len(seen))
grp('B1 implied / 20-day realised volatility at entry',B['iv_rv'],(0.6,0.8,1.0,1.2,1.5))
grp('B2 Black-Scholes projected 30-minute gain (delta, gamma, theta) in % of the premium',B['proj'],(0.8,2.0,4.0,7.0,12.0))
grp('C1 India VIX change over the last 5 minutes %',B['v5'],(-0.3,-0.1,0.0,0.1,0.3))
grp('C2 India VIX change over the last 15 minutes %',B['v15'],(-0.6,-0.2,0.0,0.2,0.6))
json.dump(out,open(sys.argv[3],'w'),indent=1)
