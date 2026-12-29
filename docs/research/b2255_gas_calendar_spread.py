"""B-2255: calendar spread on Henry Hub contract months. Prices: dfwide.rda and expiry_table.rda of github.com/cran/rtl (2007 to 20-May-2026), read with pyreadr; gas/ng.pkl = date, NG01, NG02, NG03."""
import pandas as pd,numpy as np,pyreadr,itertools,datetime as dt
e=list(pyreadr.read_r('/home/user/cran/rtl/data/expiry_table.rda').values())[0]; e=e[e['tick.prefix']=='NG'].sort_values('Last.Trade')
LT=[pd.Timestamp(x) for x in e['Last.Trade']]; MO=list(zip(e['Year'].astype(int),e['Month'].astype(int)))
w=pd.read_pickle('gas/ng.pkl'); w['date']=pd.to_datetime(w['date']); w=w.sort_values('date').reset_index(drop=True)
dates=list(w.date); W=w[['NG01','NG02','NG03']].values
fi=np.searchsorted(np.array(LT,dtype='datetime64[ns]'),np.array(dates,dtype='datetime64[ns]'))  # front contract index
# check the roll day: does NG01(t)~NG02(t-1) best right after LT?
for sh in (-2,-1,0,1,2):
    err=[]
    for i in range(3,len(dates)-3):
        if fi[i]!=fi[i-1] and 0<=i+sh-1: err.append(abs(np.log(W[i+sh,0]/W[i+sh-1,1])))
    print('roll shift',sh,round(np.median(err),4),end=' | ')
print()
P={}  # contract -> {day idx: price}
for i in range(len(dates)):
    for k in range(3): P.setdefault(fi[i]+k,{})[i]=W[i,k]
dte=np.array([np.busday_count(dates[i].date(),LT[fi[i]].date()) for i in range(len(dates))])
gap=(W[:,0]-W[:,1])/W[:,0]*100   # near minus next, % of near
print('gap% quantiles',np.round(np.quantile(gap,[.05,.25,.5,.75,.95]),2),'days near above next %',round(100*(gap>0).mean()))
def sim(sig,side,hold,stop,tgt,cost,flat=5,delay=1):
    """side -1 = sell near, buy next. sig[i] bool at close i; entry at close i+delay; pnl in % of near price at entry; stop/target checked on closes"""
    out=[];i=0;n=len(dates)
    while i<n-delay-1:
        if not sig[i]: i+=1;continue
        j=i+delay;c=fi[j]
        if dte[j]<=flat+1 or fi[i]!=c: i+=1;continue
        a,b=P[c][j],P[c+1][j];k=j
        while True:
            k+=1
            if k>=n or k not in P[c] : k-=1;break
            r=side*((P[c][k]-a)-(P[c+1][k]-b))/a*100
            if r<=-stop or r>=tgt or k-j>=hold or dte[k]<=flat: break
        if k==j: i=j+1;continue
        r=side*((P[c][k]-a)-(P[c+1][k]-b))/a*100
        out.append((dates[j],r-cost,r,k-j,MO[c][1])); i=k
    return out
def pf(x):
    x=np.array(x);g=x[x>0].sum();l=-x[x<0].sum();return g/l if l else 9.99
def show(name,o):
    if len(o)<20: print(name,'n',len(o));return
    net=[x[1] for x in o]; y=[x[0].year for x in o]
    pr=[pf([a for a,b in zip(net,y) if lo<=b<=hi]) for lo,hi in((2007,2013),(2014,2019),(2020,2026))]
    print(f"{name:46} n{len(o):5} win{100*np.mean(np.array(net)>0):3.0f}% PFgross {pf([x[2] for x in o]):.2f} PFnet {pf(net):.2f} avg {np.mean(net):+.2f}% worst {min(net):.1f}% hold {np.mean([x[3] for x in o]):.1f}d  periods {pr[0]:.2f}/{pr[1]:.2f}/{pr[2]:.2f}")
if __name__=='__main__':
    INF=1e9;T=np.ones(len(dates),bool)
    print('== as taught: sell near, buy next, near above next')
    for g in (0,1,2,3,5):
        for h in (1,3,5,10,40): show(f'gap>{g}% hold{h}',sim(gap>g,-1,h,INF,INF,.2))
    print('== with stop/target, gap>1 / >2');
    for g,s,t in itertools.product((1,2),(1,2,4),(1,2,4)): show(f'gap>{g}% stop{s} tgt{t} hold40',sim(gap>g,-1,40,s,t,.2))
    print('== any gap / next above near, sell near buy next')
    for h in (1,5,40): show(f'always hold{h}',sim(T,-1,h,INF,INF,.2)); show(f'gap<0 hold{h}',sim(gap<0,-1,h,INF,INF,.2)); show(f'gap<0 REVERSE hold{h}',sim(gap<0,1,h,INF,INF,.2))
    show('gap>2 REVERSE hold40',sim(gap>2,1,40,INF,INF,.2))
    print('== January/February pair only (front = Jan)')
    M=np.array([MO[f][1]==1 for f in fi]); 
    for g in(-99,0,1,2): show(f'Jan-Feb gap>{g} hold40',sim(M&(gap>g),-1,40,INF,INF,.2)); show(f'Jan-Feb gap>{g} hold1',sim(M&(gap>g),-1,1,INF,INF,.2))
    o=sim(M,-1,40,INF,INF,.2);print([(x[0].strftime('%d%b%y'),round(x[1],1)) for x in o])
    g=gap[M];print('Jan-Feb gap quantiles',np.round(np.quantile(g,[.05,.25,.5,.75,.95]),2))
    print('== full sweep count'); n=0;ok=0;best=[]
    for side,g,h,s,t,c in itertools.product((-1,1),('>0','>1','>2','>3','<0','<-1','<-2','<-3'),(1,3,5,10,40),(1,2,4,INF),(1,2,4,INF),(.2,)):
        sig=gap>float(g[1:]) if g[0]=='>' else gap<float(g[1:]); o=sim(sig,side,h,s,t,c); n+=1
        if len(o)<30: continue
        net=[x[1] for x in o];y=[x[0].year for x in o];p=[pf([a for a,b in zip(net,y) if lo<=b<=hi]) for lo,hi in((2007,2015),(2016,2026))]
        best.append((round(pf(net),2),round(min(p),2),len(o),side,g,h,s,t,round(pf([x-.2 for x in net]),2),round(min(net),1)))
    print(n,'cells, usable',len(best),'PFnet>1:',sum(b[0]>1 for b in best),'both halves>1:',sum(b[1]>1 for b in best)); 
    for sd in(-1,1): print('side',sd,'>1',sum(b[0]>1 for b in best if b[3]==sd),'both',sum(b[1]>1 for b in best if b[3]==sd))
    for b in sorted(best,key=lambda b:-b[1])[:10]: print('(PFnet,min half,n,side,gap,hold,stop,tgt,PFnet@0.4%,worst)',b)
