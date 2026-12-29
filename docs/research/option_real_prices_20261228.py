"""Shared: every real index option price the bot kept, on a 5-minute grid. {(day, und, 'CE'/'PE', strike, 'YYYY-MM-DD' expiry): {bucket_end_ts: price}}
Sources: 5-minute candles (docs/backtest_data/fo_option_candles, bucket close), minute tape (docs/fno_tape), quotes along View 6 paper trades."""
import json,glob,gzip,collections,datetime as dt,sys,os
IST=dt.timezone(dt.timedelta(hours=5,minutes=30)); IDX=('NIFTY','BANKNIFTY','FINNIFTY','MIDCPNIFTY','SENSEX')
def load(root='.',candles=True,tape=True,paths=True):
    raw=collections.defaultdict(dict)   # last print in each bucket
    def put(k,ts,p):
        b=(int(ts)//300+1)*300; q=raw[k].get(b)
        if p and p>0 and (q is None or ts>=q[0]): raw[k][b]=(ts,float(p))
    def key(c,day):
        u,s,r,e=c.split()[:4]; return (day,u,r,float(s),dt.datetime.strptime(e,'%d-%b-%Y').strftime('%Y-%m-%d'))
    if candles:
        for f in glob.glob(root+'/docs/backtest_data/fo_option_candles/*.gz'):
            for r in json.load(gzip.open(f,'rt'))['rows']:
                if r['underlying'] not in IDX or r.get('right') not in ('call','put') or not r.get('strike'): continue
                s=r['bucket_start_ts']; t=dt.datetime.fromtimestamp(s,IST)
                if not (9,15)<=(t.hour,t.minute)<=(15,25) or t.weekday()>4: continue
                put((t.strftime('%Y-%m-%d'),r['underlying'],{'call':'CE','put':'PE'}[r['right']],float(r['strike']),r['expiry'][:10]),s+299,r['close'])
    if tape:
        for f in glob.glob(root+'/docs/fno_tape/*.gz'):
            d=json.load(gzip.open(f,'rt')); day=dt.date.fromisoformat(d['day'])
            for m in d['tape']:
                h,mi=map(int,m['minute'].split(':')); ts=dt.datetime(day.year,day.month,day.day,h,mi,tzinfo=IST).timestamp()
                for u,rr in m['rows'].items():
                    if u in IDX:
                        for r in rr: put(key(r[0],d['day']),ts,r[1])
    if paths:
        for t in json.load(open(root+'/docs/tables/fno_momo_paper_trades.json'))['rows']:
            if t['underlying'] not in IDX: continue
            k=key(t['contract'],t['day'])
            for ts,p in json.loads(t.get('price_path') or '[]'): put(k,ts,p)
    return {k:{b:x[1] for b,x in sorted(v.items())} for k,v in raw.items()}
def stats(x):
    w=sum(a for a in x if a>0); l=-sum(a for a in x if a<=0)
    return dict(n=len(x),win=round(100*sum(a>0 for a in x)/len(x),1),avg=round(sum(x)/len(x),3),pfnet=round(w/l,3) if l else None) if x else dict(n=0)
