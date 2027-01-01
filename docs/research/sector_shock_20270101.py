"""B-2343 to B-2346 (B-2022 daily discovery run 9, 1-Jan-2027): what happens after one sector falls far more than NIFTY in a day.
A sector = equal-weight mean move of its F&O stocks less NIFTY's move; shock = 2.5 standard deviations or more below zero (120 sessions before), not
within 5 sessions of its last shock. Also run that day and rejected: stock-option positioning (max pain, skew, put/call, implied volatility,
largest open-interest strikes), sector rank, dispersion and average correlation of the F&O stocks (scores in the learnings entry).
Needs sp.pkl (prep step of expiry_drift_20261224.py) and days.pkl (event_options_20261231.py). Usage: sector_shock_20270101.py <out.json>"""
import os, json, sys, pickle, warnings, numpy as np, pandas as pd
warnings.filterwarnings("ignore"); HERE=os.path.dirname(os.path.abspath(__file__))
SRC=open(os.path.join(HERE,"event_days_20261231.py")).read(); OPT=open(os.path.join(HERE,"event_options_20261231.py")).read(); OUT=sys.argv[1]
sys.argv=["x","sp.pkl","x","0","1"]; exec(SRC[SRC.index("import sys"):SRC.index("\nix=pd.read_csv")]); i=SRC.index("SEC=dict("); exec(SRC[i:SRC.index("SECM=")])
CACHE=os.environ.get("MARKET_DATA_CACHE","/home/user/tv-paper-bot/.market_data_cache")
SM={k:np.array([s in v.split() for s in stk]) for k,v in SEC.items()}; cut=cal.searchsorted(pd.Timestamp("2024-01-01"))
SR=pd.DataFrame({k:R.loc[:,SM[k]].mean(axis=1) for k in SEC}); rel=SR.sub(mk,axis=0); z=rel/rel.shift().rolling(120,min_periods=80).std()
def shock(th): h=z<=-th; return h&~(h.astype(int).shift().rolling(5).max().fillna(0).astype(bool))
def row(**k): return {a:(round(float(b),4) if isinstance(b,(float,np.floating)) else b) for a,b in k.items()}
if __name__=="__main__":
    rows=[]; h=shock(2.5); day=h.any(axis=1).values&(ne.values>=60); S_="docs/research/sector_shock_20270101.py (B-2343)"
    M_=np.zeros((T,len(stk)),bool)
    for k in SEC: M_|=h[k].values[:,None]&SM[k][None,:]
    pt=paths(M_&elig.values,1); r,d=sim(pt,4,"time",10); x=r-.001; i_=pt[5]
    rows.append(row(tag="sector_shock_fut__z2d5_members__long__1d__atr4d0_exitfixed_h10__v1",family="fno_oi",grp="stk",sig="a sector fell 2.5 standard deviations or more against NIFTY in a day, its F&O stocks",median_pf_of_cells=None,src=S_,dir="long",k=4.0,exit="time",hold=10,
        pfnet=pf(x),pf35=pf(x-.0025),pf_2123=pf(x[i_<cut]),pf_2426=pf(x[i_>=cut]),n_2426=int((i_>=cut).sum()),avg_net_pct=100*x.mean(),win_pct=100*(x>0).mean(),n=len(x),avg_hold_days=d.mean(),ret_per_day_pct=100*x.sum()/d.sum(),days=int(len(set(i_)))))
    # BANKNIFTY future with an at-the-money put, exchange prices, stop 4 ATR of the index on the future
    f=[]
    for y in range(2021,2027):
        q=pd.read_csv(f"{CACHE}/fno_nse__{y}.csv.gz",usecols="date sym typ exp strike cp o h l c settle vol".split()); q=q[(q.sym=="BANKNIFTY")&((q.typ=="IDF")|((q.typ=="IDO")&q.cp.str.startswith("P",na=False)))]; f.append(q)
    D_=pd.concat(f); D_["date"]=pd.to_datetime(D_.date); D_["exp"]=pd.to_datetime(D_.exp); fu=D_[D_.typ=="IDF"]; pu={k:g for k,g in D_[D_.typ=="IDO"].groupby("date")}; fd={k:g for k,g in fu.groupby("date")}
    bn=SP["BANKNIFTY"].drop_duplicates("ts").set_index("ts").atr.reindex(cal).values
    for sig,w in (("shock",day),("every 10th day",np.arange(T)%10==0)):
        tr=[]
        for i in np.flatnonzero(w):
            if i+11>=T: continue
            a,b=cal[i+1],cal[i+10]
            if a not in fd or b not in fd or a not in pu: continue
            g=fd[a][fd[a].exp>=b+pd.Timedelta(days=1)].sort_values("exp")
            if not len(g) or not g.iloc[0].o>0: continue
            e,ex=g.iloc[0].o,g.iloc[0].exp; p=pu[a]; p=p[(p.exp>=b+pd.Timedelta(days=5))&(p.vol>=50)&(p.o>0)]; p=p[p.exp==p.exp.min()]; p=p[(p.strike-e).abs()<=.01*e]
            if not len(p): continue
            p=p.iloc[(p.strike-e).abs().values.argmin()]; out=None
            for j in range(i+1,i+11):
                t=fd.get(cal[j]); t=None if t is None else t[t.exp==ex]
                if t is None or not len(t): continue
                hit=t.iloc[0].l>0 and t.iloc[0].l<=e-4*bn[i]; xp=min(e-4*bn[i],t.iloc[0].o) if hit else t.iloc[0].settle
                if hit or j==i+10:
                    o=pu[cal[j]]; o=o[(o.exp==p.exp)&(o.strike==p.strike)]
                    if len(o): out=(xp-e+o.iloc[0].settle-p.o-.008*p.o)/e-.0005
                    break
            if out is not None: tr.append((i,out))
        v=np.array([t[1] for t in tr]); ii=np.array([t[0] for t in tr]); print("BANKNIFTY + put,",sig,len(v),round(pf(v),3),round(pf(v[ii<cut]),2),round(pf(v[ii>=cut]),2),"without the 5 best",round(pf(np.sort(v)[:-5]),2))
        if sig=="shock": rows.append(row(tag="sector_shock_fut__banknifty_atmput__long__1d__atr4d0_exitfixed_h10__v1",family="fno_oi",grp="idx",sig="the session after a sector shock, BANKNIFTY future with a bought at-the-money put",median_pf_of_cells=None,src=S_,dir="long",k=4.0,exit="time",hold=10,
            pfnet=pf(v),pf35=pf(v-.0025),pf_2123=pf(v[ii<cut]),pf_2426=pf(v[ii>=cut]),n_2426=int((ii>=cut).sum()),avg_net_pct=100*v.mean(),win_pct=100*(v>0).mean(),n=len(v),avg_hold_days=10.0,ret_per_day_pct=10*v.mean(),days=len(v)))
    X=pd.read_pickle("days.pkl"); exec(OPT[OPT.index("C8=.008"):OPT.index('EV["every"]')]); prev={cal[q+1]:q for q in range(T-1)}; X["i"]=X.d.map(prev); X=X[X.i.notna()]; X["i"]=X.i.astype(int); X=X[day[X.i.values]&(X.sym=="NIFTY")]
    for c,tag,multi,say in (("CSP0.01","trend_debit__secshock_none_w5__long_opt__15m__atr4d0_close__v1",True,"NIFTY call spread, at the money / 1% above"),("CE","ivrv_gamma__secshock_none_c0945__long_opt__15m__atr4d0_close__v1",False,"NIFTY at-the-money call")):
        v=X[c].dropna(); i=X.loc[v.index,"i"]; print(c,len(v),round(pf(v),3),"without the 5 best",round(pf(v.sort_values()[:-5]),2))
        rows.append(row(tag=tag,family="event_opt",multi=multi,sig="the session after a sector shock, "+say,src=S_,pfnet=pf(v),pf_2123=pf(v[i<cut]),pf_2426=pf(v[i>=cut]),n=len(v),n_2426=int((i>=cut).sum()),win_pct=100*(v>0).mean(),avg_net_pct=v.mean()/100))
    json.dump({"ref":"B-2022 daily discovery run 9, 2027-01-01 (a sector falls far more than NIFTY in a day)","rows":rows},open(OUT,"w"),indent=1); print(json.dumps(rows,indent=0)[:3000])
