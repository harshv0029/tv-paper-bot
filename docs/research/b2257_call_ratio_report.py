import pandas as pd,numpy as np
d=pd.read_pickle('ratio.pkl');d['net']=d.pnl-.008*d.turn;d['n3']=d.pnl-.03*d.turn;d['yr']=d.d0.str[:4].astype(int);rng=np.random.default_rng(1)
pf=lambda x:x[x>0].sum()/max(-x[x<0].sum(),1e-9)
def ln(nm,g,ci=False):
    n=g.net.values
    if len(n)<15: print(nm,'n',len(n));return
    e=''
    if ci: q=[pf(rng.choice(n,len(n))) for _ in range(1500)];e=f"95% {np.quantile(q,.025):.2f}-{np.quantile(q,.975):.2f}"
    print(f"{nm:44} n{len(n):4} win {100*(n>0).mean():3.0f}% stop {100*(g.why=='stop').mean():3.0f}% PFnet {pf(n):.2f} {e} 21-23 {pf(n[g.yr<=2023]):.2f} 24-26 {pf(n[g.yr>=2024]):.2f} 3%cost {pf(g.n3.values):.2f} avg {n.mean():+.3f}% worst {n.min():.2f}% maxprofit {g.mx.mean():.2f}% stopdist {g.be.mean():.1f}%")
b=(d.a==.6)&(d['cp']=='CE')&(d.tg==0)&(d['last']==0)
print('AS SPOKEN: NIFTY weekly calls 0.6/1.6 widths, to expiry')
for m in(-.4,0,.5,1.):
    for n in(5,4,3,2,1):
        for st in('BE','none'):
            if n in(5,4) or st=='BE': ln(f'NIFTY m{m} n{n} stop {st}',d[b&(d['sym']=='NIFTY')&(d.ty=='weekly')&(d.m==m)&(d.n==n)&(d.st==st)],m==.5 and n in(4,5))
print('other indices, 0.5, n 4-5, stop BE')
for ty,ns in(('weekly',(4,5)),('monthly',(10,)),('monthly',(20,)),('monthly',(5,))):
    for s in d['sym'].unique(): 
        for cp in('CE','PE'): ln(f'{s} {ty}{ns} {cp}',d[(d.a==.6)&(d['cp']==cp)&(d.tg==0)&(d['last']==0)&(d['sym']==s)&(d.ty==ty)&(d.m==.5)&d.n.isin(ns)&(d.st=='BE')])
S=d.groupby(['ty','n','cp','m','a','st','tg','last']).agg(N=('net','size'),win=('net',lambda x:(x>0).mean()),PF=('net',pf),PF3=('n3',pf),worst=('net','min'),avg=('net','mean')).reset_index()
for nm,k in(('A',d.yr<=2023),('B',d.yr>=2024)): S=S.merge(d[k].groupby(['ty','n','cp','m','a','st','tg','last']).net.agg(pf).rename(nm).reset_index())
S=S[S.N>=60];print('POOLED cells',len(S),'>1',(S.PF>1).sum(),'both halves',((S.A>1)&(S.B>1)).sum(),'and 3%',((S.A>1)&(S.B>1)&(S.PF3>1)).sum());print(S.groupby(['ty','cp','st']).agg(cells=('PF','size'),med=('PF','median'),over1=('PF',lambda x:(x>1).mean())).round(2))
S['mn']=S[['A','B']].min(axis=1);print(S.sort_values('mn',ascending=False).head(14).round(2).to_string())
