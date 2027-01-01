"""Book 24 (Kennedy): the setups as masks. Works on DataFrames time x share (daily). Long form; the short is the same on negated prices."""
import numpy as np,pandas as pd
def setups(O,H,L,C):
    s=lambda x,n=1:x.shift(n); F=lambda m:m.fillna(False).astype(bool); G={}
    for lo,hi,nm in((2,2,"mib2"),(3,8,"mib3")):
        m=None
        for n in range(lo,hi+1):
            mh,ml=s(H,n+1),s(L,n+1); q=F((s(H).rolling(n).max()<=mh)&(s(L).rolling(n).min()>=ml)&(C>mh)); m=q if m is None else m|q
        G[nm]=(m,s(L))
    d=F((L<s(L))&(C>s(C))&(C>s(C,2))); G["dkr"]=(d,L)
    def later(base,top,stop,w):     # first close above `top` of the base bar within w bars, its stop
        m=pd.DataFrame(False,C.index,C.columns); st=pd.DataFrame(np.nan,C.index,C.columns)
        for j in range(1,w+1):
            q=F(s(base.astype(float),j)==1)&F(C>s(top,j))&F(s(stop,j)<L.rolling(j).min()+1e-9)
            if j>1: q&=~F(s(C).rolling(j-1).max()>s(top,j))
            st=st.where(~(q&~m),s(stop,j)); m|=q
        return m,st
    G["dkr_conf"]=later(d,H,L,3)
    ins=F((H<=s(H))&(L>=s(L))); out=F((H>s(H))&(L<s(L))); G["popgun"]=later(out&F(s(ins.astype(float))==1),H,L,5)
    h34,l34=np.maximum(s(H,2),s(H,3)),np.minimum(s(L,2),s(L,3)); G["arrow"]=later(ins&F(s(H)<h34)&F(s(L)>l34),h34,L,5)
    up=F((O>s(H))|(L>s(H))); G["softgap_hold"]=(F((L>s(C))&(C>O)&((C-L)>.8*(H-L))),s(C))
    G["close80"]=(F((C-L)>.8*(H-L))&F((H-L)>(H-L).rolling(20).mean()),L)
    G["doji80"]=(F((C-L)>.8*(H-L))&F((O-L)>.8*(H-L))&F((H-L)>(H-L).rolling(20).mean()),L)
    # swing low = the lowest bar of the 20 before the last 5; its range makes the zone
    P=s(L,5).rolling(20).min(); rg=pd.DataFrame(np.nan,C.index,C.columns); ph=rg.copy()
    for j in range(5,25):
        q=F(s(L,j)==P); rg=rg.where(~q,s(H-L,j)); ph=ph.where(~q,s(H,j))
    lo5=L.rolling(6).min(); hb=pd.DataFrame(np.nan,C.index,C.columns)
    for j in range(5,-1,-1): hb=hb.where(~F(s(L,j)==lo5),s(H,j))
    first=F(s(C)<=s(hb).fillna(hb))
    G["failednewlow"]=(F((lo5<P)&(lo5>=P-rg)&(C>hb)&(s(C)<=hb)),lo5); G["zone"]=(F((lo5>=P)&(lo5<=ph)&(C>ph)&(s(C)<=ph)),P)
    isl=None; st=None
    for n in range(1,8):
        top=s(H).rolling(n).max(); q=F((top<s(L,n+1))&(L>top)); isl=q if isl is None else isl|q
    G["island"]=(isl,L.rolling(8).min())
    return G
def critical(H,L,C,w):   # close above the second last swing high (pivot of w bars each side) after lower highs
    h=H.values; c=C.values; T,N=h.shape; m=np.zeros((T,N),bool); st=np.full((T,N),np.nan); pv=(H==H.rolling(2*w+1,center=True).max()).values; l=L.rolling(2*w+1).min().values
    for j in range(N):
        a=b=np.nan
        for t in range(w,T):
            if pv[t-w,j] and h[t-w,j]!=a: b,a=a,h[t-w,j]
            if b>a and c[t,j]>b: m[t,j]=True; st[t,j]=l[t,j]; b=np.nan
    return pd.DataFrame(m,C.index,C.columns),pd.DataFrame(st,C.index,C.columns)
