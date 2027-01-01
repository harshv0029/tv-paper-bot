"""Builds pa24.py = book 14's intraday engine (pa.py) with book 24's setups in place of its signals."""
src=open("../b16/pa.py").read(); a=src.index("hi3=np.fmax(h"); b=src.index("last=NB-2"); d=src.index("# ---- reversal shapes")
mine='''Sg={}
PAD=32
def DFs(x): return pd.DataFrame(np.concatenate([x,np.full((len(x),PAD),np.nan)],1).ravel())
def back(x): return x.values.reshape(-1,NB+PAD)[:,:NB]
from sig24 import setups,critical
import gc
CC=c.copy(); yc=p1["C"]; up_=(LV["DBYH"]<LV["YH"])&(LV["DBYL"]<LV["YL"]); dn__=(LV["DBYH"]>LV["YH"])&(LV["DBYL"]>LV["YL"])
GLx=setups(DFs(o),DFs(h),DFs(l),DFs(c)); GSx=setups(DFs(-o),DFs(-l),DFs(-h),DFs(-c))
for nm in GLx:
    if NB<30 and nm in("failednewlow","zone","island"): pass
    ml,sl_=(back(x) for x in GLx[nm]); ms,ss_=(back(x) for x in GSx[nm]); Sg[nm]=(ml.astype(bool),ms.astype(bool),sl_.astype(float),-ss_.astype(float))
    Sg[nm+"+tr"]=(ml.astype(bool)&up_[:,None],ms.astype(bool)&dn__[:,None],sl_.astype(float),-ss_.astype(float))
'''
t=src[:d]+mine+src[b:]; t=t.replace("/dev/shm/bk/pa_","/dev/shm/b2/pa24_"); open("pa24.py","w").write(t)
