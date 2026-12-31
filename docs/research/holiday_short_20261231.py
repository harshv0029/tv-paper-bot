"""B-2315: the first session after an NSE holiday, index and 250 shares, open to close and from 10:15 / 11:15 / 12:15.
Usage: holiday_short_20261231.py <file with the list of share symbols>. Writes h1.pkl (hourly candles) for event_days_20261231.py."""
import pandas as pd,numpy as np,glob,sys
from concurrent.futures import ThreadPoolExecutor
P='/home/user/tv-paper-bot/.market_data_cache/'
ix=pd.read_csv(P+'idx1d__all.csv.gz',usecols=['sym','date','o','h','l','c']);ix['date']=pd.to_datetime(ix.date)
def pf(x):
    x=np.asarray(x);l=-x[x<0].sum();return x[x>0].sum()/l if l>0 else np.nan
cal=pd.DatetimeIndex(sorted(ix[ix.sym=='^NSEI'].date.unique()))
# days on which most NSE series traded
gap=pd.Series([(cal[i]-cal[i-1]).days if i else 1 for i in range(len(cal))],cal);wdp=pd.Series([cal[i-1].dayofweek if i else 0 for i in range(len(cal))],cal)
post=((wdp<=3)&(gap>1))|((wdp==4)&(gap>3)); post&=gap<=8
print('post-holiday days',post.groupby(cal.year).sum().to_dict())
for s in('^NSEI','^NSEBANK','^BSESN','^CNXIT','^NSEMDCP50','NIFTY_FIN_SERVICE.NS'):
    g=ix[ix.sym==s].drop_duplicates('date').set_index('date').reindex(cal); r=-(g.c/g.o-1)-.0005; ok=(g.o!=g.c)&g.o.notna()&((g.h-g.l)>0)
    out=[]
    for a,b in(('2008','2013'),('2014','2020'),('2021','2023'),('2024','2026')):
        x=r[post&ok][a:b];y=r[~post&ok][a:b];out.append(f"{a}-{b}: n{len(x)} short {pf(x):.2f} (other days {pf(y):.2f})")
    x=r[post&ok];out.append(f"all n{len(x)} {pf(x):.2f} win {(x>0).mean():.2f} avg {100*x.mean():.3f}% t {x.mean()/x.std()*len(x)**.5:.1f} -5b {pf(x.sort_values()[:-5]):.2f}")
    print(s,*out,sep=' | ')
    # with stop
    for sl in(.0045,.0075,.01):
        z=np.where(g.h/g.o-1>=sl,-sl-.0005,r); z=pd.Series(z,cal)[post&ok]; print('   stop',sl,round(pf(z),2),round(pf(z['2021':]),2),end='')
    print()

from concurrent.futures import ProcessPoolExecutor
syms=set(open(sys.argv[1]).read().replace('"','').strip('[]\n').replace(' ','').split(','))|{'NIFTYBEES.NS','BANKBEES.NS'}
def rd(f):
    d=pd.read_csv(f); k=[c for c in d.columns if c in('sym','symbol')][0]; t=[c for c in d.columns if c in('ts','date','time')][0]; d=d[d[k].isin(syms)].copy(); d['t']=pd.to_datetime(d[t],unit='s' if d[t].dtype!=object else None); return d.rename(columns={k:'sym'})[['sym','t','o','h','l','c']]
if __name__=='__main__':
    fs=sorted(glob.glob(P+'1h__*.csv.gz'))
    with ProcessPoolExecutor(4) as e: d=pd.concat(e.map(rd,fs))
    print(d.t.head(3).tolist(),d.sym.nunique()); h=d.t.dt.hour*60+d.t.dt.minute; off=555-h.min(); print('min',h.min(),h.value_counts().head(8).to_dict())
    d['t']=d.t+pd.Timedelta(minutes=int(off)); d['m']=d.t.dt.hour*60+d.t.dt.minute; d['day']=d.t.dt.normalize(); d.to_pickle('h1.pkl')
    last=d[d.m==855].set_index(['sym','day']).c; hd=post[post].index
    for m in(555,615,675,735):
        o=d[d.m==m].set_index(['sym','day']).o; r=-(last/o-1).dropna(); r=r[r.abs()<.2]
        for nm,q in(('NIFTYBEES.NS',r[r.index.get_level_values(0)=='NIFTYBEES.NS']),('BANKBEES.NS',r[r.index.get_level_values(0)=='BANKBEES.NS']),('250 shares',r[~r.index.get_level_values(0).str.contains('BEES')])):
            i=q.index.get_level_values(1).isin(hd); c=.0005 if 'BEES' in nm else .001; g=(q[i]-c).groupby(level=1).mean()
            print(f"{m//60}:{m%60:02d} short {nm:13s} after holiday n{i.sum()} days {len(g)} PF {pf(q[i]-c):.2f} other days {pf(q[~i]-c):.2f} avg {100*(q[i]-c).mean():.3f}% t {g.mean()/g.std()*len(g)**.5:.1f}")
