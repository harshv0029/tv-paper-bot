"""Neighbouring lengths of the books' indicators, log prices, same conventions as sigb.sigs."""
import numpy as np,pandas as pd
def lens(O,H,L,C,V,cal,side=1):
    s=lambda x,n=1:x.shift(n); hh=lambda x,n:x.rolling(n).max(); ll=lambda x,n:x.rolling(n).min(); sma=lambda x,n:x.rolling(n).mean(); B=lambda m:m.fillna(False).astype(bool); R=H-L; pc=s(C); TR=np.maximum(H,pc)-np.minimum(L,pc); A=sma(TR,14); ch=C-pc; G={}
    first=lambda m,n:m&~B(s(m.astype(float)).rolling(n).max()>0); M={n:sma(C,n) for n in(1,2,3,5,8,10,15,20,30,50,75,100,125,150,175,200)}; xu=lambda a,b:B(a>b)&B(s(a)<=s(b))
    for a in(1,2,3,5,8,10,20):
        for b in(20,30,50,75,100,125,150,175,200):
            if a<b: G[f"cross{a}_{b}"]=xu(M[a],M[b])
    for n in(10,15,20,30,40,55,80,100,150,200,250): G[f"break{n}"]=first(B(C>s(hh(H,n))),max(5,n//2)); G[f"falsebreak{n}"]=B(s(L)<s(ll(L,n),2))&B(C>s(H))
    for n in(10,15,20,30,50,100,200): G[f"touch{n}"]=B(s((L>M[n]).astype(float)).rolling(20).min()>0)&B(L<=M[n])
    up,dn=ch.clip(lower=0),(-ch).clip(lower=0)
    for n in(2,3,5,9,14):
        r=100-100/(1+up.ewm(alpha=1/n,adjust=False).mean()/dn.ewm(alpha=1/n,adjust=False).mean())
        for z in(10,20,30,40): G[f"rsi{n}_{z}"]=B(r<z)&B(s(r)>=z); G[f"rsi{n}_{z}up"]=B(r>z)&B(s(r)<=z)
    for n in(5,9,14,21):
        k=sma(100*(C-ll(L,n))/(hh(H,n)-ll(L,n)),3)
        for z in(10,20,30): G[f"stoch{n}_{z}"]=B(k>z)&B(s(k)<=z)
    for n in(10,20,30,50):
        sd=C.rolling(n).std(); m=sma(C,n)
        for k in(1.5,2,2.5,3): G[f"boll{n}_{k}"]=B(C<m-k*sd)&B(s(C)>=s(m-k*sd)); G[f"bollback{n}_{k}"]=B(C>m-k*sd)&B(s(C)<=s(m-k*sd))
    for n in(2,3,4,5,6,7): G[f"down{n}"]=first(B((ch<0).astype(float).rolling(n).min()>0),n)
    for z in(.01,.02,.03,.04,.05,.07): G[f"fall{int(z*100)}"]=B(ch<-z); G[f"rise{int(z*100)}"]=B(ch>z)
    for z in(0,.005,.01,.015,.02,.03): G[f"gapfill{z*100:g}"]=B(O<s(L)-z)&B(C>s(L)); G[f"gapup{z*100:g}"]=B(O>s(H)+z)&B(C>O)
    for w in(5,8,13,20):
        for n in(2,3,4): G[f"gaps{n}_{w}"]=B(B(O<s(L)).astype(float).rolling(w).sum()>=n)&B(O<s(L))
    for a,b in((5,35),(8,17),(12,26),(19,39),(20,50)):
        e=lambda x,n:x.ewm(span=n,adjust=False,min_periods=n).mean(); m=e(C,a)-e(C,b); G[f"macd{a}_{b}"]=xu(m,e(m,9)); G[f"macd0_{a}_{b}"]=B(m>0)&B(s(m)<=0)
    for n in(5,10,20,40): G[f"outside{n}"]=B(H>s(H))&B(L<s(L))&B(C>s(H))&B(s(ll(L,1))<=s(ll(L,n)))
    return G
