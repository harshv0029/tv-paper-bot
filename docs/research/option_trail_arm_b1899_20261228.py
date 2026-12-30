"""B-1899 / B-860: arm delay of the option trail on REAL premiums. Prices = every live quote the bot stored for the contract that day
(price_path of all View 6 paper trades on it, median 3 s apart), 19 trading days 30-Nov to 24-Dec. One entry per contract, minute and trail width.
 tick  = trail on every quote (paper way). close = main._fno_v6_close_trail on 5-minute closes (the live way, B-1897) with its 8% catastrophe stop.
Arm delay a: no trail exit in the first a seconds, the catastrophe stop always works. Out: 15:10 IST, the rule's own hold time, or last quote (path_end;
a hole of over 10 minutes also ends the path). Net after 0.8% cost.  Usage: python3 b1899_price_path.py out.json"""
import sys,json,collections,statistics as S,datetime as dt
sys.path.insert(0,'scripts'); sys.path.insert(0,'.')
import b1899_v6_replay as B, sqlite3
main=B.main; ARMS=(0,30,60,120,300,600); CAT=1-main.FNO_V6_REAL_CATASTROPHE_PCT/100
T=json.load(open('docs/tables/fno_momo_paper_trades.json'))['rows']; V={v.get('tag'):v for v in main.FNO_MOMO_VARIANTS}
P=collections.defaultdict(dict)
for t in T:
    for ts,p in json.loads(t.get('price_path') or '[]'):
        if p and p>0: P[(t['day'],t['contract'])][ts]=p
P={k:sorted(v.items()) for k,v in P.items()}
c=sqlite3.connect(':memory:'); c.row_factory=sqlite3.Row
c.execute("CREATE TABLE fo_option_candles (instrument_token TEXT, underlying TEXT, right TEXT, strike REAL, expiry TEXT, bucket_start_ts REAL, open REAL, high REAL, low REAL, close REAL)")
for (d,k),v in P.items():
    b=collections.OrderedDict()
    for ts,p in v: b.setdefault(ts//300*300,[]).append(p)
    c.executemany("INSERT INTO fo_option_candles VALUES (?,?,?,?,?,?,?,?,?,?)",[(d+k,'','',0,'',s,x[0],max(x),min(x),x[-1]) for s,x in b.items()])
c.execute("CREATE INDEX i ON fo_option_candles (instrument_token,bucket_start_ts)")
def sim(t,var):
    o,e=float(t['opened_ts']),float(t['entry_price']); q=[]; last=o
    eod=dt.datetime.combine(dt.datetime.fromtimestamp(o,B.IST).date(),B.EOD,B.IST).timestamp()
    end=min(eod,o+float(var.get('max_hold_s') or 1e9)); full=False
    for ts,p in P.get((t['day'],t['contract']),[]):
        if ts<=o: continue
        if ts-last>600: break
        if ts>=end: full=True; break
        q.append((ts,p)); last=ts
    if not q: return None
    tr=main._fno_momo_trail(var); r={}; endwhy='time' if full else 'path_end'
    for a in ARMS:
        pk=e; px,why=q[-1][1],endwhy
        for ts,p in q:
            if p<=pk*(1-tr)*(1.0 if ts-o>=a else CAT): px,why=p,'stop'; break
            pk=max(pk,p)
        r[f'tick{a}']=(px,why)
    # live way: the state changes only at 5-minute closes
    row={"entry_price":e,"opened_at":o,"instrument_token":t['day']+t['contract']}
    st={}
    def ct(ts):
        s=ts//300*300
        if s not in st: st[s]=main._fno_v6_close_trail(c,row,var,now_ts=max(s+1,o))
        return st[s]
    out={a:None for a in ARMS}; rest=0
    for ts,p in q:
        x=ct(ts); rest=max(rest,x['resting'])
        for a in ARMS:
            if out[a]: continue
            if p<=rest: out[a]=(p,'catastrophe')
            elif ts-o>=a and x['last_close'] is not None and x['last_close']<=x['level']: out[a]=(p,'close_trail')
        if all(out.values()): break
    for a in ARMS: r[f'close{a}']=out[a] or (q[-1][1],endwhy)
    return {k:(100*(px/e-1)-B.COST_PCT,w) for k,(px,w) in r.items()}
rows=[];seen=set()
for t in T:
    v=V.get(t['tag'])
    if not v or t['status']=='open' or v.get('gtt'): continue
    k=(t['day'],t['contract'],int(float(t['opened_ts'])//60),main._fno_momo_trail(v),v.get('max_hold_s'))
    if k in seen: continue
    r=sim(t,v)
    if r: seen.add(k); rows.append({'day':t['day'],'und':t['underlying'],'ot':t['option_type'],'trail':k[3],'cells':r})
cells=[f'{m}{a}' for m in ('tick','close') for a in ARMS]; days=sorted({r['day'] for r in rows}); half=days[len(days)//2]
def tab(rs):
    o={}
    for k in cells:
        s=B.stats([r['cells'][k][0] for r in rs]); bd=collections.defaultdict(float)
        for r in rs: bd[r['day']]+=r['cells'][k][0]
        s['days_up']=sum(x>0 for x in bd.values()); s['days']=len(bd); s['exits']=dict(collections.Counter(r['cells'][k][1] for r in rs)); o[k]=s
    return o
done=[r for r in rows if all(r['cells'][k][1]!='path_end' for k in cells)]
G={'all':rows,'complete paths only':done,'first half':[r for r in rows if r['day']<half],'second half':[r for r in rows if r['day']>=half]}
for tr in sorted({r['trail'] for r in rows}): G[f'trail {tr:g}']=[r for r in rows if r['trail']==tr]
for u in ('NIFTY','SENSEX','BANKNIFTY','FINNIFTY','MIDCPNIFTY'): G[u]=[r for r in rows if r['und']==u]
for u in ('CE','PE'): G[u]=[r for r in rows if r['ot']==u]
res={g:tab(rs) for g,rs in G.items() if len(rs)>=20}
json.dump({'days':days,'cost_pct':B.COST_PCT,'arms_s':ARMS,'groups':res},open(sys.argv[1],'w'),indent=1)
for g,tb in res.items():
    print('==',g,tb['tick0']['n']); print('   PF  ',{k:v['pfnet'] for k,v in tb.items()}); print('   avg%',{k:v['avg_net_pct'] for k,v in tb.items()})
    if g in('all','complete paths only'): [print('     ',k,v['win_pct'],v['days_up'],'/',v['days'],v['exits']) for k,v in tb.items()]
