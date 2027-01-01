"""ob19.py / ev19.py = books 13-16's option engine (ob.py, ev.py) with the structures and entry filters of books 17 and 19."""
import re
t=open("../b16/ob.py").read()
new='''"bullcall_np":[C_(0,1),C_(1,-1),P_(1,-1)],"bullcall_np.5":[C_(0,1),C_(.5,-1),P_(.5,-1)],"bearput_nc":[P_(0,1),P_(1,-1),C_(1,-1)],"bearput_nc.5":[P_(0,1),P_(.5,-1),C_(.5,-1)],
     "riskrev_up":[C_(.5,1),P_(.5,-1)],"riskrev_dn":[P_(.5,1),C_(.5,-1)],"shortput_atm":[P_(0,-1)],"shortput.5":[P_(.5,-1)],"shortput1":[P_(1,-1)],"shortcall.5":[C_(.5,-1)],"shortcall1":[C_(1,-1)],
     "covcall_itm":[(0,"F",0,1),C_(-.5,-1)],"covcall_atm":[(0,"F",0,1),C_(0,-1)],"covcall1":[(0,"F",0,1),C_(1,-1)],"covput1":[(0,"F",0,-1),P_(1,-1)],"fut_put":[(0,"F",0,1),P_(.5,1)],"fut_call":[(0,"F",0,-1),C_(.5,1)],
     "callfly_w":[C_(0,1),C_(1,-2),C_(2,1)],"putfly_w":[P_(0,1),P_(1,-2),P_(2,1)],"jade":[P_(.5,-1),C_(.5,-1),C_(1,1)],"call_ladder_np":[C_(0,1),C_(1,-2),P_(1,-1)],
     "straddle":'''
assert t.count('"straddle":')==1; t=t.replace('"straddle":',new,1)
names=re.findall(r'"([^"]+)":\[',new)
t=re.sub(r'NAMES=\[.*?\]','NAMES='+repr(names),t,count=1,flags=re.S).replace('f"/dev/shm/bk/{SYM}.pkl"','f"/dev/shm/b2/{SYM}.pkl"')
t=t.replace('import pickle; pickle.dump(dict(','''import pickle
lo60=s.rolling(60).min(); hi60=s.rolling(60).max(); k14=((s-s.rolling(14).min())/(s.rolling(14).max()-s.rolling(14).min())).rolling(3).mean(); d14=k14.rolling(3).mean()
XF=dict(near_lo=(s<=lo60*1.01).values,near_hi=(s>=hi60*.99).values,sto_up=((k14>d14)&(d14<.3)).values,sto_dn=((k14<d14)&(d14>.7)).values,dip5=(s/s.shift(5)-1<-.02).values,pop5=(s/s.shift(5)-1>.02).values)
pickle.dump(dict(XF=XF,''',1); open("ob19.py","w").write(t)
e=open("../b16/ev.py").read(); e=e.replace("/dev/shm/bk/","/dev/shm/b2/").replace("ev.pkl","ev19.pkl")
e=e.replace('def filt(G,i,nm):','def filt(G,i,nm):\n    if nm in G["XF"]: return G["XF"][nm][i]',1).replace('FN=["all",','FN=["near_lo","near_hi","sto_up","sto_dn","dip5","pop5","all",',1); open("ev19.py","w").write(e)
