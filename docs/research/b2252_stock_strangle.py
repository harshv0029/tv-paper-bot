"""stk.py with compact arrays (memory) - same rule, same settings; only the fixed setting and its no-adjustment twin plus the grid of stk.one."""
import pandas as pd,numpy as np,glob,sys,itertools
from multiprocessing import Pool
import stk
def month(p):
    d=pd.read_csv(p,usecols=['date','sym','exp','strike','cp','c','settle','vol'],dtype={'c':'float32','settle':'float32','strike':'float32','vol':'float32'})
    f=FUT.merge(d[['date','sym']].drop_duplicates(),on=['date','sym']); d=d.merge(f,on=['date','sym'])
    d['px']=d.c.where((d.vol>0)&(d.c>0),d.settle).astype('float32'); d=d[(abs(d.strike/d.spot-1)<=.25)]
    di=lambda s:pd.to_datetime(s).values.astype('datetime64[D]').astype('int32')
    return d['sym'].to_numpy(str).astype('U12'),di(d.date),di(d.exp),d.strike.to_numpy('f4'),(d['cp']=='CE').to_numpy(),d.px.to_numpy('f4'),d.vol.to_numpy('f4'),d.spot.to_numpy('f4')
def run(s):
    a,b=IX[s];t=lambda x:np.datetime_as_string(x.astype('datetime64[D]'),unit='D')
    g=pd.DataFrame({'date':t(C[1][a:b]),'exp':t(C[2][a:b]),'strike':C[3][a:b],'cp':np.where(C[4][a:b],'CE','PE'),'px':C[5][a:b],'vol':C[6][a:b],'spot':C[7][a:b],'typ':'STO','sym':s})
    return stk.one((s,g))
if __name__=='__main__':
    f=[]
    for p in sorted(glob.glob('data/fno_nse__*.csv.gz')):
        for d in pd.read_csv(p,usecols=['date','sym','typ','exp','c','settle'],low_memory=False,chunksize=500000): f.append(d[d.typ=='STF'])
    f=pd.concat(f).sort_values('exp').drop_duplicates(['date','sym']); f['spot']=f.c.where(f.c>0,f.settle).astype('float32'); FUT=f[['date','sym','spot']]
    with Pool(3) as P: M=P.map(month,sorted(glob.glob('sto/sto_nse__*.csv.gz')),1)
    C=[np.concatenate([m[i] for m in M]) for i in range(8)]; del M; o=np.argsort(C[0],kind='stable'); C=[c[o] for c in C]
    u,i=np.unique(C[0],return_index=True); IX={s:(a,b) for s,a,b in zip(u,i,list(i[1:])+[len(C[0])])}; print('rows',len(C[0]),'stocks',len(u),flush=True)
    with Pool(4) as P: L=[x for r in P.imap_unordered(run,sorted(IX,key=lambda s:IX[s][0]-IX[s][1]),1) for x in r]
    d=pd.DataFrame(L,columns='sym ty prem R stuck sl tp w d0 d1 hold pnl turn cred adj why worst'.split()); d.to_pickle('stk_trades.pkl')
