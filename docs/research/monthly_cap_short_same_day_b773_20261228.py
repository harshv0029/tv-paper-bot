"""B-773: does a monthly loss cap (stop entering once the month has lost 4, 6 or 8% of the money) help SHORT and SAME-DAY trades?
Lists: daily and 4h shorts and longs = the dated trades of portfolio_overlay_research (20-day breakouts and dip buys, full NSE list; collect files of 24-Dec);
same-day = 20-bar breakout / breakdown on 1h candles, Jan-2024 to Dec-2026, in at the next open, 2 ATR stop, out at the day's last close, 0.8% cost.
The rule itself is scripts/monthly_loss_cap_backtest.simulate, unchanged. usage: x.py out.json collect_1d.json collect_4h.json"""
import sys,json,os
import numpy as np,pandas as pd
sys.path[:0]=['.','scripts']
import monthly_loss_cap_backtest as M, run_on_store as S
def intraday():
    ds=S._dataset('1h'); rows=[]
    for s in ds[0]:
        if not s.endswith('.NS'): continue
        d=S.bars(s,'1h')
        if len(d)<200: continue
        o,h,l,c,v=(d[k].to_numpy() for k in ('Open','High','Low','Close','Volume')); day=d.index.normalize().asi8; n=len(c)
        if np.median(c*v)*6<1e8: continue        # over Rs 10 crore a day, tradable the same day
        tr=np.maximum(h-l,np.maximum(abs(h-np.r_[c[0],c[:-1]]),abs(l-np.r_[c[0],c[:-1]]))); a=pd.Series(tr).rolling(14).mean().to_numpy()
        H=pd.Series(h).rolling(20).max().shift(1).to_numpy(); L=pd.Series(l).rolling(20).min().shift(1).to_numpy(); last=np.r_[day[1:]!=day[:-1],True]
        lastday={'long':0,'short':0}
        for i in np.nonzero((c>H)|(c<L))[0]:
            j=i+1
            if j>=n or day[j]!=day[i] or last[j] or not a[i]>0: continue
            side='long' if c[i]>H[i] else 'short'
            if lastday[side]==day[i]: continue
            lastday[side]=day[i]; sg=1 if side=='long' else -1; e=o[j]; st=e-sg*2*a[i]; k=j
            while True:
                if (l[k]<=st if sg>0 else h[k]>=st): x=(min if sg>0 else max)(st,o[k]); break
                if last[k]: x=c[k]; break
                k+=1
            r=2*a[i]/e
            if not .001<r<.2: continue
            dt=str(d.index[j])[:10]; rows.append(dict(strategy='same-day 1h '+side,entry=dt,exit=dt,net_r=(sg*(x/e-1)-.008)/r,risk_frac=r,side=side,_t=str(d.index[j])))
    rows.sort(key=lambda z:z['_t']); return rows
L={}
z=intraday(); L['same-day 1h long']=[t for t in z if t['side']=='long']; L['same-day 1h short']=[t for t in z if t['side']=='short']
for f,tf in zip(sys.argv[2:],('1d','4h')):
    d=json.load(open(f))['streams']; pass
    for k,v in d.items():
        if '|short|' not in k: continue
        g=lambda x:pd.Timestamp(x,unit='s').strftime('%Y-%m-%d')
        v=sorted(v,key=lambda t:t[0])
        for lab,ok in (('all stocks',lambda t:True),('over 10 crore a day',lambda t:t[6]>=1e8)):
            L[f'{tf} {k} {lab}']=[dict(strategy=k,entry=g(t[0]),exit=g(t[1]),net_r=t[2]/t[3],risk_frac=t[3],side='short') for t in v if t[3]>.002 and ok(t)]
    del d
json.dump({k:len(v) for k,v in L.items()},open(sys.argv[1]+'.n','w'))
out={}
for k,tr in L.items():
    if len(tr)<100: continue
    for r in (0.5,1.0):
        for cap in (0,4,6,8):
            x=M.simulate(tr,cap,r,max_open=10); out[f'{k} | risk {r}% | cap {cap}%']={a:(round(b,3) if isinstance(b,float) else b) for a,b in x.items() if a!='per_strategy'}
            if r==1.0: print(k,r,cap,{a:out[f'{k} | risk {r}% | cap {cap}%'][a] for a in ('n_taken','n_skipped','pfnet','total_return_pct','max_dd_pct')})
json.dump(out,open(sys.argv[1],'w'),indent=1)
