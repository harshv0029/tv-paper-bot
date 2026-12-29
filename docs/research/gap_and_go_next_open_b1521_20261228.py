"""B-1521: the live gap-and-go sells a rate-of-change exit at the NEXT OPEN, the replay at the close of the signal bar. Measured on every such exit of the
real main.py rule on the full NSE list, 5 years of stored daily bars, instead of waiting for 20 live ones. usage: x.py out.json"""
import sys,json,os
import numpy as np
sys.path[:0]=['.','scripts']
import main as m, run_on_store as S, gap_and_go_exitfamily_replay as G
S.main=m
tag=[t for t in m.GAP_AND_GO_EXITFAMILY_CELLS if 'xroc' in t][0]; cell=m.GAP_AND_GO_EXITFAMILY_CELLS[tag]; C=m.ROUND_TRIP_COST_PCT
rows=[];ns=0
for s in m._load_nse_universe_from_file():
    try: d=S.fetch_ohlc(s,'5y','1d').reset_index(drop=True)
    except Exception: continue
    if len(d)<33: continue
    ns+=1; o,c,v=(d[k].to_numpy(float) for k in ('Open','Close','Volume')); day=d['Date'].astype(str).str[:10].to_numpy(); free=0
    for i,(sig,atr) in sorted(G.entry_signals(m,d).items()):
        if i<free or not atr>0: continue
        ep=float(sig['entry_price']); r=m.exitfamily_walk(d,day[i],ep,float(atr),cell); j=min(i+r['held'],len(d)-1); free=j+1
        px=r['fill'] if r['reason'] else c[-1]
        nx=o[j+1] if r['reason'] and 'stop' not in r['reason'] and j+1<len(d) else px
        rows.append((day[i],r['reason'] or 'open',100*(px/ep-1)-C,100*(nx/ep-1)-C,100*(nx/px-1),float(np.mean(c[max(0,i-19):i+1]*v[max(0,i-19):i+1]))))
def st(x):
    x=np.array(x); return dict(n=len(x),win=round(100*float((x>0).mean()),1),avg=round(float(x.mean()),3),pfnet=round(float(x[x>0].sum()/-x[x<=0].sum()),3))
R={}
for lab,f in (('all',lambda r:1),('over 10 crore a day',lambda r:r[5]>=1e8),('from 2025',lambda r:r[0]>='2025')):
    q=[r for r in rows if f(r)]; k=[r for r in q if r[1] not in('open',) and 'stop' not in r[1]]; g=np.array([r[4] for r in k])
    rs={}
    for r in q: rs[r[1]]=rs.get(r[1],0)+1
    R[lab]=dict(close=st([r[2] for r in q]),next_open=st([r[3] for r in q]),rule_exits=len(k),gap_mean_pct=round(float(g.mean()),3),gap_median_pct=round(float(np.median(g)),3),gap_p10=round(float(np.percentile(g,10)),2),gap_p90=round(float(np.percentile(g,90)),2),rule_exit_close=st([r[2] for r in k]),rule_exit_next_open=st([r[3] for r in k]),reasons=rs); print(lab,R[lab])
json.dump(dict(tag=tag,stocks=ns,result=R),open(sys.argv[1],'w'),indent=1)
