"""B-2269 (user 2026-12-30): NIFTY and India VIX together, buy side and sell side. Daily candles 2008 to 2026: signal at the close, trade at the
next open, held 0 (same day) to 10 sessions; index futures at 0.05%, weekly calls / puts and sold strangles on a Black-Scholes premium at VIX.
Then the 250 stocks (strongest / weakest 5 of the day) same day at 0.10% and 5-10 sessions at 0.8%. Needs STORE_BARS, SYMS, REPO; OUT = csv."""
import os,sys,json; sys.argv=["x",os.environ["SYMS"],"/dev/null","1d"]
exec(open(os.environ["REPO"]+"/docs/research/share_breadth_b2266_20261230.py").read().split('if __name__=="__main__":')[0])
from math import erf
ix=json.load(open(B+"/idx1d.json")); its=np.load(B+"/idx1d_ts.npy"); iv=np.load(B+"/idx1d_v.npy")
def get(s): i,j=ix[s]; d=pd.DataFrame(iv[i:j,:4],index=pd.to_datetime(its[i:j]).normalize(),columns=list("ohlc")); return d[~d.index.duplicated()].dropna()
V=get("^INDIAVIX"); NF=get("^NSEI"); BK=get("^NSEBANK"); I_=NF.index.intersection(V.index).intersection(BK.index); V,NF,BK=(x.loc[I_] for x in(V,NF,BK)); v=V.c; n=NF.c; rn=n.pct_change(); rv=v.pct_change()
ma=v.rolling(20).mean(); pr=v.rolling(250).rank(pct=True); up200=n>n.rolling(200).mean(); hi=NF.h.rolling(20).max().shift(); lo=NF.l.rolling(20).min().shift()
SG={"nifty up, vix up":(rn>.002)&(rv>.02),"nifty up, vix down":(rn>.002)&(rv<-.02),"nifty down, vix up":(rn<-.002)&(rv>.02),"nifty down, vix down":(rn<-.002)&(rv<-.02),
"vix spike 10%":rv>.10,"vix spike 10% nifty -1%":(rv>.10)&(rn<-.01),"vix drop 8%":rv<-.08,"vix drop 8% nifty +1%":(rv<-.08)&(rn>.01),"vix 20% over its 20d mean":v>1.2*ma,"vix 30% over mean, turns down":(v.shift()>1.3*ma.shift())&(rv<0),
"vix 15% under its 20d mean":v<.85*ma,"vix low fifth, uptrend":(pr<.2)&up200,"vix low fifth, downtrend":(pr<.2)&~up200,"vix high fifth, uptrend":(pr>.8)&up200,"vix high fifth, downtrend":(pr>.8)&~up200,
"20d high, vix falling 5d":(n>hi)&(v<v.shift(5)),"20d high, vix rising 5d":(n>hi)&(v>v.shift(5)),"20d low, vix rising 5d":(n<lo)&(v>v.shift(5)),"20d low, vix falling 5d":(n<lo)&(v<v.shift(5)),"vix up 3 days, nifty up 3 days":(rv>0).rolling(3).sum().eq(3)&(n>n.shift(3)),"vix down 3 days, nifty down 3 days":(rv<0).rolling(3).sum().eq(3)&(n<n.shift(3)),"any day":n>0}
N_=lambda x:.5*(1+erf(x/2**.5))
def bs(s,k,t,q,call):
    d=(np.log(s/k)+.5*q*q*t)/(q*t**.5); return s*N_(d)-k*N_(d-q*t**.5) if call else k*N_(q*t**.5-d)-s*N_(-d)
R_=[]; T_=len(n)
def rec(kind,sg,inst,side,hd,k,xs,ds,cost):
    x=np.array(xs); 
    if len(x)<30: return
    ds=pd.DatetimeIndex(ds); g=pd.Series(x).groupby(ds.values).mean(); b=g.nlargest(3).index; y=ds.year; nd=len(g)
    R_.append((kind,sg,inst,side,hd,k,len(x),nd,pf(x),pf(x[~np.isin(ds.values,b.values)]),*[pf(x[(y>=a)&(y<=z)]) if ((y>=a)&(y<=z)).sum()>9 else np.nan for a,z in((2008,2015),(2016,2020),(2021,2023),(2024,2026))],100*x.mean(),pf(x+cost),100*(x>0).mean()))
for sg,w in SG.items():
    ii=[i for i in np.flatnonzero(w.values) if i>=250]
    for inst,D_ in(("NIFTY",NF),("BANKNIFTY",BK)):
        o_,h_,l_,c_=(D_[x].values for x in"ohlc")
        for hd in(0,1,3,5,10):
            use=[]; last=-1
            for i in ii:                       # one position at a time
                if i+1+max(hd-1,0)>=T_ or i+1<=last: continue
                use.append(i); last=i+1+max(hd-1,0)
            for side,g in(("buy",1),("sell",-1)):
                for k in(1.,2.,4.):             # stop, % of price
                    xs=[]
                    for i in use:
                        e=o_[i+1]; end=i+1+max(hd-1,0); st=e*(1-g*k/100); px=c_[end]
                        for z in range(i+1,end+1):
                            if (l_[z]<=st if g>0 else h_[z]>=st): px=(min if g>0 else max)(st,o_[z]) if z>i+1 else st; break
                        xs.append(g*(px/e-1)-.0005)
                    rec("future",sg,inst,side,hd,k,xs,n.index[use],.0005)
                if inst=="NIFTY" and hd in(0,1,3):
                    xs=[]
                    for i in use: e=o_[i+1]; q=v.values[i]/100; end=i+1+max(hd-1,0); q2=v.values[end]/100; xs.append(max(bs(c_[end],e,max(5-max(hd,.94),.1)/252,q2,g>0)/bs(e,e,5/252,q,g>0)-1,-.5)-.013)
                    rec("option "+("call" if g>0 else "put"),sg,inst,side,hd,50,xs,n.index[use],.013)
# stocks: the 5 strongest / weakest of the signal day, bought or sold
pos=pd.DatetimeIndex(c.index.normalize()); r_=c.pct_change(fill_method=None)
for sg,w in SG.items():
    dd=[pos.searchsorted(x) for x in n.index[w.values]]; dd=[q for q in dd if 20<q<T-11]
    for sn in("strong5","weak5"):
        for hd in(0,5,10):
            for side,g in(("buy",1),("sell",-1)):
                if g<0 and hd: continue
                for k in(1.5,2.5):
                    xs=[];ds=[]
                    for q in dd:
                        z=r_.values[q]; ok=np.flatnonzero(np.isfinite(z)&(np.abs(z)<.35)&np.isfinite(Oa[q+1])&(Aa[q]>0)); js=ok[np.argsort(z[ok])]; js=js[-5:] if sn=="strong5" else js[:5]
                        e=Oa[q+1,js]; R0=np.minimum(k*Aa[q,js]/Ca[q,js],.05 if hd==0 else 1); st=e*(1-g*R0); res=np.full(5,np.nan)
                        for t in range(q+1,q+2+max(hd-1,0)):
                            hit=np.isnan(res)&((La[t,js]<=st) if g>0 else (Ha[t,js]>=st)); res[hit]=((np.minimum if g>0 else np.maximum)(st,Oa[t,js]) if t>q+1 else st)[hit]
                        res=np.where(np.isnan(res),Ca[t,js],res); x=g*(res/e-1)-(.001 if hd==0 else .008); x=x[np.isfinite(x)&(np.abs(x)<.6)]; xs+=list(x); ds+=[c.index[q]]*len(x)
                    rec("stock",sg,sn,side,hd,k,xs,ds,.001 if hd==0 else .008)
R_=pd.DataFrame(R_,columns="kind signal inst side hold stop n days pf wo3 y0815 y1620 y2123 y2426 avg pfgross win".split()).round(3); R_.to_csv(os.environ.get("OUT","/dev/null"),index=False); pd.set_option("display.width",230,"display.max_colwidth",40)
print(n.index[0].date(),n.index[-1].date(),len(n),"days"); per=["y1620","y2123","y2426"]
for (kd,sd),z in R_.groupby(["kind","side"]):
    ok=z[(z.signal!="any day")]; base=z[z.signal=="any day"].pf.max(); st_=ok[(ok[per].min(axis=1)>1)]; print("==",kd,sd,len(ok),"cells, above 1:",(ok.pf>1).sum(),"| in every period:",len(st_),"| any-day best",base); print(ok.assign(m=ok[per].min(axis=1)).sort_values("wo3",ascending=False)[["signal","inst","hold","stop","n","days","pf","wo3","y0815"]+per+["avg"]].head(6).to_string(index=False))
print(f"{time.time()-T0:.0f}s")
