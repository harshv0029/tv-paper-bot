"""B-1665: Elder RSI 80/20 reversal on the REAL main.py functions (elder_b3_entry_signal / _initial_stop / _exit_reason), traded list, both directions.
Usage: python3 b1665... TF SHARD NSHARDS OUT.json   (STORE_BARS = stored bars). Fill = next open, one position per stock and cell, 0.8% cost."""
import sys,json,os
sys.path[:0]=['.','scripts']
import numpy as np, run_on_store as rs, main as m, data_fetch
m.fetch_ohlc=data_fetch.fetch_ohlc=rs.fetch_ohlc
import elder_patterns_research as ep, elder_b3_main_replay as R
tf,sh,ns,out=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),sys.argv[4]
SRC='rev_rsi_20_80'; m.ELDER_B3_SOURCES[SRC]=('osc','reversal',{'osc':'rsi','lo':20,'hi':80})
KS=(0.5,1.0,1.5,2.0,2.5,3.0,4.0); EX=('rule','tgt1','tgt1d5','tgt2','tgt3','be0d5','be1','trailatr','trailatr1r','trailpct2','trailpct5')
for d in ('long','short'):
    for k in KS: m.ELDER_B3_TAG_INFO[f'{d}|{k}']=(SRC,d,k)
cost=m.ROUND_TRIP_COST_PCT/100; T={}
def trade(df,tag,ex,sig,e,A):
    o,h,l,c=A; d=1 if sig['direction']=='long' else -1; px=float(o[e]); st=m.elder_b3_initial_stop(px,sig)
    if st is None: return None
    risk=abs(px-st); best=px; n=len(o)
    for j in range(e,min(n,e+31)):
        if bad[j]: return ('bad',j)
        hit=l[j]<=st if d==1 else h[j]>=st   # same order as main.elder_b3_exit_reason: stop, rule exit, 30-bar hold (sample checked below)
        if hit: why,xp='stop_loss',(st if j==e else (min(o[j],st) if d==1 else max(o[j],st)))
        elif j>e and rx[d][j]: why,xp='rule_exit',c[j]
        elif j==e+30: why,xp='max_hold_timeout',c[j]
        else: why,xp=None,None
        if ex=='rule' and e%7==0:
            w2,x2=m.elder_b3_exit_reason(df.iloc[:j+1],tag,e,px,st); CHK[0]+=1; CHK[1]+=(w2!=why or (xp is not None and abs(x2-xp)>1e-9))
        if why=='bad_bar': return ('bad',j)
        if why=='stop_loss': return (d*(xp-px)/px,j)
        if ex.startswith('tgt'):
            t=px+d*risk*float(ex[3:].replace('d','.'))
            if (h[j]>=t if d==1 else l[j]<=t): return (d*((max(t,o[j]) if d==1 else min(t,o[j])) if j>e else t)/px-d,j) 
        if why: return (d*(xp-px)/px,j)
        best=max(best,c[j]) if d==1 else min(best,c[j]); run=d*(best-px)/risk; new=st   # stop for the NEXT bar
        if ex.startswith('be') and run>=float(ex[2:].replace('d','.')): new=px
        elif ex=='trailatr' or (ex=='trailatr1r' and run>=1): new=best-d*sig['stop_distance']
        elif ex.startswith('trailpct'): new=best*(1-d*float(ex[8:])/100)
        st=max(st,new) if d==1 else min(st,new)
    return (d*(c[min(n,e+31)-1]-px)/px,min(n,e+31)-1)
CHK=[0,0]
syms=[x for x in m.NSE_FULL_UNIVERSE if x.endswith('.NS')][sh::ns]; got=0
for s in syms:
    try: df=R.prep(ep.ri.fetch_interval(m,s,'max' if tf!='1d' else '10y',tf))
    except Exception as x: print('ERR',s,str(x)[:80]); continue
    if len(df)<120: continue
    got+=1; dt=df['Date'].astype(str).to_numpy(); A=[df[k].to_numpy(float) for k in ('Open','High','Low','Close')]; a=m.elder_b3_signal_arrays(df,SRC); rx={1:a['exit_long'],-1:a['exit_short']}; bad=m.elder_b3_bad_bar_mask(A[0],A[3],A[1],A[2])
    for d in ('long','short'):
        B=[i for i in np.flatnonzero(a[d]) if 60<=i<len(df)-1]
        for k in KS:
            tag=f'{d}|{k}'; sg={i:m.elder_b3_entry_signal(df.iloc[:i+1],tag) for i in B}
            for ex in EX:
                free=0
                for i in B:
                    if i<free or sg[i] is None: continue
                    r=trade(df,tag,ex,sg[i],i+1,A)
                    if r is None or (r[0]=='bad' and r[1]==i+1): continue
                    free=int(r[1])
                    if r[0]!='bad': T.setdefault(f'{d}|{k}|{ex}',[]).append((dt[i+1][:10],float(r[0]-cost),int(r[1]-i)))
json.dump({'tf':tf,'symbols':got,'trades':T},open(out,'w')); print('exit checks, mismatches',CHK,tf,sh,got,sum(map(len,T.values())))
