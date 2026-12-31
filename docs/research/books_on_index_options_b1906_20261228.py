"""B-1906: books 7-12 signals on index candles, bought as REAL option premiums (nearest strike with prices, nearest expiry).
Entry: premium at the close of the signal bar (5m, 15m). Exit at 5-minute closes: trail 3/5/8/10/15% of the best close, hold 15/30/60 min or to 15:10.
Net of 0.8%. Compared with buying at every bar (no rule) on the same days, and without the best day. usage: python3 x.py idx5m_12.csv out.json"""
import sys,json,os,collections,datetime as dt
import numpy as np,pandas as pd
sys.path[:0]=['.','scripts',os.path.dirname(os.path.abspath(__file__))]
import option_real_prices_20261228 as R, run_on_store as S, book789 as A, book1012 as B
P=R.load()
cov=collections.Counter(); 
for k,v in P.items(): cov[(k[0])]+=len(v)
print('prices per day',dict(sorted(cov.items())),flush=True)
SY={'NIFTY':'^NSEI','SENSEX':'^BSESN','BANKNIFTY':'^NSEBANK','FINNIFTY':'NIFTY_FIN_SERVICE.NS','MIDCPNIFTY':'NIFTY_MID_SELECT.NS'}
new=pd.read_csv(sys.argv[1],names=['sym','ts','o','h','l','c','v','asof'])
def bars(sym):
    a=S.bars(sym,'5m'); b=new[new.sym==sym].copy()
    b.index=pd.to_datetime(b.ts,unit='s')+pd.Timedelta(hours=5,minutes=30)
    b=b[['o','h','l','c','v']].set_axis(['Open','High','Low','Close','Volume'],axis=1)
    x=pd.concat([a[a.index<b.index[0]],b]) if a is not None else b
    return x[~x.index.duplicated()].sort_index()
D5={u:bars(s) for u,s in SY.items()}; print({u:(len(d),str(d.index[0]),str(d.index[-1])) for u,d in D5.items()},flush=True)
ag={'Open':'first','High':'max','Low':'min','Close':'last','Volume':'sum'}
BY=collections.defaultdict(list)
for k in P: BY[(k[0],k[1],k[2])].append(k)
def leg(u,day,side,spot,T):
    best=None
    for k in BY.get((day,u,side),()):
        if T in P[k] and abs(k[3]-spot)/spot<0.01 and P[k][T]>=5:
            q=(k[4],abs(k[3]-spot)); 
            if best is None or q<best[0]: best=(q,k)
    return best and best[1]
TR=(.03,.05,.08,.10,.15); HO=(900,1800,3600,99999)
memo={}
def trade(u,day,side,spot,T):
    m=memo.get((u,day,side,T))
    if m is not None: return m
    out={}; k=leg(u,day,side,spot,T)
    d=dt.date.fromisoformat(day); eod=dt.datetime(d.year,d.month,d.day,15,10,tzinfo=R.IST).timestamp()
    if k and T<eod-600:
        e=P[k][T]; q=[]; last=T
        for b,p in P[k].items():
            if b<=T: continue
            if b>eod or b-last>900: break
            q.append((b,p)); last=b
        for t in TR:
            for h in HO:
                pk=e; r=None
                for b,p in q:
                    if p<=pk*(1-t) or b-T>=h or b>=eod: r=p;break
                    pk=max(pk,p)
                if r is not None: out[(t,h)]=100*(r/e-1)-0.8     # path must reach a real exit
    memo[(u,day,side,T)]=out; return out
cells=collections.defaultdict(list); base=collections.defaultdict(list)
for tf,mn in (('5m',5),('15m',15)):
    for u,d in D5.items():
        x=d if tf=='5m' else d.resample('15min').agg(ag).dropna(subset=['Open'])
        ix=[(i,t.strftime('%Y-%m-%d'),int((t-pd.Timedelta(hours=5,minutes=30)).timestamp())+mn*60) for i,t in enumerate(x.index)]
        days={k[0] for k in P}; ix=[z for z in ix if z[1] in days]; c=x.Close.to_numpy()
        for i,day,T in ix:
            for s in ('CE','PE'):
                for q,v in trade(u,day,s,c[i],T).items(): base[(tf,)+q].append((day,v))
        bench=(D5['NIFTY'] if u!='NIFTY' else D5['SENSEX']); bench=(bench if tf=='5m' else bench.resample('15min').agg(ag).dropna(subset=['Open'])).Close
        for M in (A,B):
            for f,(vs,pn,pv) in M.FAMILIES.items():
                for v in vs:
                    for p in pv:
                        try: sig=M.precompute(x,tf,f,v,p,bench)['sig']
                        except Exception as ex: print('ERR',u,tf,f,v,p,repr(ex)[:90]); continue
                        for i,day,T in ix:
                            if sig[i]:
                                for q,r in trade(u,day,'CE' if sig[i]>0 else 'PE',c[i],T).items(): cells[(f,v,f'{pn}{p}','long' if sig[i]>0 else 'short',tf)+q].append((day,r))
    print(tf,'done',len(cells),flush=True)
res=[]
for k,x in cells.items():
    s=R.stats([r for _,r in x]); bd=collections.defaultdict(float)
    for d,r in x: bd[d]+=r
    top=max(bd,key=bd.get); s.update(days=len(bd),days_up=sum(v>0 for v in bd.values()),pfnet_no_best_day=R.stats([r for d,r in x if d!=top]).get('pfnet'))
    s['base_pfnet']=R.stats([r for _,r in base[(k[4],)+k[5:]]])['pfnet']; res.append(dict(cell='__'.join(map(str,k)),**s))
bs={str(k):R.stats([r for _,r in x]) for k,x in base.items()}
json.dump(dict(prices_per_day=dict(sorted(cov.items())),every_bar=bs,cells=sorted(res,key=lambda r:-(r['pfnet'] or 0))),open(sys.argv[2],'w'),indent=0)
for mn in (1,20,50):
    g=[r for r in res if r['n']>=mn and r['pfnet']]; 
    print('n>=',mn,'cells',len(g),'median PF',np.median([r['pfnet'] for r in g]),'above 1',sum(r['pfnet']>1 for r in g),'above 1 without best day',sum((r['pfnet_no_best_day'] or 0)>1 for r in g))
print('every bar',{k:(v['n'],v['pfnet']) for k,v in bs.items()})
ok=[r for r in res if r['n']>=20 and (r['pfnet_no_best_day'] or 0)>1]; print(len(ok)); [print(r) for r in sorted(ok,key=lambda r:-r['pfnet_no_best_day'])[:12]]
