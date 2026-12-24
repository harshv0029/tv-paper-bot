"""Studies of 23-Dec-2026 on the trades of the wired book 7-12 rules (bot's own stocks, 0.8% cost). Run from the repo root with STUDY_DIR
set to the folder that holds the trade dumps and MARKET_DATA_CACHE to the store. The dumps come from
    python3 scripts/store_replay.py --set 789|1012 --tf 1d|4h|1h --dirs long|short --universe live --cost 0.8 --tags <wired tags> --dump d_<tf>_<set>.npz
sell_rules_costs_splits B-2138 B-2156 B-2139 | scaled_stops_metalabel B-2145 B-2155 | breakeven_reentry B-1705 B-2041 | flat_oi_ou_paths B-2117 B-2157
market_hours_breakout_reversal B-2137 B-2147 | seasonal B-2132 | view6_paper_windows B-1733 B-1734 B-2014 | fall_size_premium_filters B-2119 B-2121"""
import sys,json,numpy as np,pandas as pd
L=__import__("os").environ["STUDY_DIR"] + "/"; sys.path[:0]=[".", "scripts"]
import market_history as mh, book_ideas_daily as D
def pf(x): x=np.asarray(x,float); l=-x[x<0].sum(); return round(float(x[x>0].sum()/l),3) if l>0 else np.nan
def load(pre,tf):
    out=[]
    for s in("789","1012"):
        z=np.load(L+f"{pre}_{tf}_{s}.npz"); t=z["t"]
        out.append(pd.DataFrame(dict(tag=z["tags"][t[:,0].astype(int)],sym=z["syms"][t[:,1].astype(int)],ts=pd.to_datetime(t[:,2],unit="s"),xt=pd.to_datetime(t[:,3],unit="s"),g=t[:,4],held=t[:,5],stop=t[:,6],cr=t[:,9])))
    d=pd.concat(out); d["fam"]=d.tag.str.split("__").str[:2].str.join("__"); return d
