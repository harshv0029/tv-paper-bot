"""Books 26 to 68: every coded daily rule as a mask. Input: LOG prices, frames time x share (the short is the same on negated logs), volume V, side.
name = <book>_<rule>. Only data up to the signal day's close is used."""
import numpy as np,pandas as pd
def sigs(O,H,L,C,V,cal,side=1):
    s=lambda x,n=1:x.shift(n); hh=lambda x,n:x.rolling(n).max(); ll=lambda x,n:x.rolling(n).min(); sma=lambda x,n:x.rolling(n).mean(); ema=lambda x,n:x.ewm(span=n,adjust=False,min_periods=n).mean()
    B=lambda m:m.fillna(False).astype(bool); xu=lambda a,b:B(a>b)&B(s(a)<=s(b)) if not np.isscalar(b) else B(a>b)&B(s(a)<=b)
    R=H-L; pc=s(C); TR=np.maximum(H,pc)-np.minimum(L,pc); A=sma(TR,14); ch=C-pc; G={}; vr=V/sma(V,20); rg20=sma(R,20); E20=ema(C,20); S50=sma(C,50); S200=sma(C,200); E100=sma(C,100); pos=(C-L)/R.where(R>0)
    up,dn=ch.clip(lower=0),(-ch).clip(lower=0); rsi=lambda n:100-100/(1+up.ewm(alpha=1/n,adjust=False).mean()/dn.ewm(alpha=1/n,adjust=False).mean()); K=100*(C-ll(L,14))/(hh(H,14)-ll(L,14)); Ks=sma(K,3); D=sma(Ks,3)
    macd=ema(C,12)-ema(C,26); sig=ema(macd,9); pdm=(H-s(H)).clip(lower=0).where((H-s(H))>(s(L)-L),0); ndm=(s(L)-L).clip(lower=0).where((s(L)-L)>(H-s(H)),0); w=lambda x:x.ewm(alpha=1/14,adjust=False).mean(); pdi,ndi=100*w(pdm)/w(TR),100*w(ndm)/w(TR); adx=w(100*(pdi-ndi).abs()/(pdi+ndi))
    first=lambda m,n:m&~B(s(m.astype(float)).rolling(n).max()>0)
    # 39 Brock, Lakonishok, LeBaron
    for a,b in((1,50),(1,150),(5,150),(1,200),(2,200)):
        for bd in(0,.01): G[f"39_ma{a}_{b}_band{int(bd*100)}"]=xu(sma(C,a),sma(C,b)+bd)
    for n in(50,150,200):
        for bd in(0,.01): G[f"39_range{n}_band{int(bd*100)}"]=first(B(C>s(hh(C,n))+bd),10)
    # 33 Kaufman
    for n in(20,40,80): G[f"33_breakout{n}_upclose"]=first(B(H>s(hh(H,n)))&B(C>pc),n//2)
    G["33_two_trend"]=first(B(sma(C,10)>s(sma(C,10)))&B(S50>s(S50))&B(C>S50),10)
    G["33_upthrust"]=B(C>s(H))&B(H>s(hh(H,20))); G["33_reversal_day"]=B(L<s(L))&B(H>s(H))&B(C>s(H)); G["33_reversal_low20"]=B(L<s(ll(L,20)))&B(C>pc)&B(pos>.5)
    for k in(1,1.5,2): G[f"33_volatility_{k}atr"]=B(ch>k*s(A))
    G["33_stoch_trend"]=xu(Ks,20)&B(C>S50); G["33_macd_extreme"]=xu(macd,sig)&B(macd<-s(A)); G["33_three_narrow_break"]=B(s(hh(R,3))<.7*s(rg20,1))&B(C>s(hh(H,3)))
    # 57 Abraham
    G["57_donch20"]=first(B(C>s(hh(H,20)))&B(C>ema(C,200)),20); arm=B(macd<0)&B(C>ema(C,200)); G["57_retrace_2barhigh"]=B(s(arm.astype(float)).rolling(3).max()>0)&B(H>s(hh(H,2)))&B(C>s(hh(H,2)))&B(C>ema(C,200))
    G["57_retrace_2barhigh"]=first(G["57_retrace_2barhigh"],5)
    # 54 and 27 Arms
    pb=B(R>1.5*rg20)&B(vr>1.5)&B(C>s(hh(H,20)))&B(pos>.6); G["54_power_box"]=pb
    for n in(2,3,5):
        q=B(s(pb.astype(float),n)>0)&B(s(hh(H,n-1))<=s(H,n)+.01)&B(s(sma(V,n-1))<s(V,n)*.7)&B(s(C)<=s(C,n))&B(H>s(H))&B(C>pc); G["54_pullback"]=G.get("54_pullback",q)|q
    gp=B(L>s(H)); G["54_breakaway_gap"]=gp&B(vr>1.5)&B(C>s(hh(H,20))); G["54_power_reversal"]=B(R>1.5*rg20)&B(vr>1.5)&B(s(ll(L,1))<=ll(L,20))&B(C>s(H))
    mid=(H+L)/2; emv=((mid-s(mid))*R/vr).rolling(13).mean(); G["54_ease_of_move"]=xu(emv,0); vw=(C*V).rolling(13).sum()/V.rolling(13).sum(); vw2=(C*V).rolling(55).sum()/V.rolling(55).sum(); G["54_vol_ma_cross"]=xu(vw,vw2); G["27_oversquare_base"]=B(s(sma(R,5))<.6*s(rg20,1))&B(s(sma(vr,5))>1.1)&B(C>s(hh(H,5)))
    # 60 Gujral
    e5,e8,e13=sma(C,5),sma(C,8),sma(C,13); G["60_5_8_13"]=first(B(e5>e13)&B(e8>e13),5); G["60_adx30_20ma"]=B(adx>30)&B(pdi>ndi)&B(s(ll(L,3))<=E20)&B(C>E20)&B(C>s(H)); G["60_reclaim20"]=B(pc<s(E20))&B(C>E20)&B(S50>s(S50,10))
    fK=100*(C-ll(L,5))/(hh(H,5)-ll(L,5)); G["60_two_stoch_low"]=B(s(Ks)<20)&B(s(fK)<20)&B(C>s(H))&B(C>S200); G["60_rsi5_u40_trend"]=xu(40-rsi(5),0)&B(C>S50)&B(S50>s(S50,10)); G["60_3bar"]=B(s(R,2)>1.5*s(rg20,2))&B(s(pos,2)>.7)&B(s(R)<.5*s(R,2))&B(s(L)>s(mid,2))&B(C>s(H))
    lo1=s(ll(L,10),2); G["60_2b"]=B(ll(L,2)<lo1)&B(ll(L,2)>lo1-.02)&B(C>lo1)&B(C>pc); nr=B(s(hh(H,10))-s(ll(L,10))<4*s(A)); G["60_narrow_3pct"]=nr&B(ch>.03)&B(C>s(hh(H,10)))&B(vr>1.5); G["60_pivot_3pct"]=B(ch>.03)&B(C>s(hh(H,20)))&B(vr>1.5)
    G["60_gapfill"]=B(O<s(L)-.02)&B(C>s(L)); G["60_di_cross_adx"]=xu(pdi,ndi)&B(adx>20)
    # 47 Fischer and 26 Fibonacci: an upswing of 3 ATR or more in 40 days, the pullback, then a close over the high of the lowest day
    hi=hh(H,40); hp=H.rolling(40).apply(np.argmax,raw=True,engine="numba") if False else None
    h20=hh(H,20); base=ll(L,40); sw=h20-base; lo5=ll(L,5); hl=None
    hl=pd.DataFrame(np.nan,C.index,C.columns)
    for j in range(4,-1,-1): hl=hl.where(~B(s(L,j)==lo5),s(H,j))
    rt=(h20-lo5)/sw; trig=B(C>hl)&B(s(C)<=s(hl))&B(sw>5*A); trend=B(s(h20,0)>=hh(H,40)-1e-9)
    for a,b in((.3,.45),(.45,.55),(.55,.7),(.7,.85)): G[f"47_retrace{int(a*100)}_{int(b*100)}"]=trig&B(rt>=a)&B(rt<b)&trend
    G["26_heisenberg200"]=B(s(ll(L,5))<S200)&B(s(C)<=s(S200))&B(C>S200)&B(S200>s(S200,20)); dd=(s(h20)-C)/s(A); G["26_ext_reversal"]=B(s(lo5)<=s(ll(L,40)))&B(C>hl)&B(s(C)<=s(hl))&B((s(h20)-lo5)>6*A)
    c5=ch.rolling(5).min() ; G["47_3wave_ext"]=B(s(ch.rolling(8).sum())<-1.618*3*s(A))&B(C>s(hh(H,2)))
    # 62 Kroll
    for n,(a,b,c_) in {"10_20_50":(10,20,50),"4_9_18":(4,9,18),"9_18_50":(9,18,50)}.items(): G["62_"+n]=first(B(C>sma(C,a))&B(sma(C,a)>sma(C,b))&B(sma(C,b)>sma(C,c_)),5)
    G["62_rsi50"]=xu(rsi(14),50)&B(C>S50); G["62_8_35"]=xu(sma(C,8),sma(C,35))
    # 59 Michalowski, 43 DraKoln
    G["59_100ma"]=xu(C,E100)&B(C>S200); G["59_flat100_break"]=xu(C,E100)&B((E100-s(E100,20)).abs()<A); G["59_382hold"]=trig&B(rt<.4)&B(C>E100); G["43_50ma"]=xu(C,S50)
    # 49 Darvas, 56 O'Neil, 45 Oz, 53, 51
    bt=s(hh(H,5),3); box=B(s(hh(H,3))<=bt)&B(bt>=s(hh(H,250))-1e-9); G["49_darvas"]=box&B(C>bt)&B(s(C)<=bt); dep=s(hh(H,30))-s(ll(L,30)); G["56_base_vol"]=B(C>s(hh(H,30)))&B(s(C)<=s(hh(H,30)))&B(dep<.33)&B(dep>.08)&B(vr>1.5)&B(C>s(hh(H,250))-.05)&B(S50>S200)
    G["45_52wk_high"]=B(s(H)>=s(hh(H,250)))&B(C>s(H)); G["45_near52_dip"]=B(s(hh(H,10))>=hh(H,250))&B(ch<0)&B(pc<s(C,2))&B(s(C,2)<s(C,3))&B(C>S50)
    # 61 and 68 Brooks
    above=B(s(ll(L-E20,20))>0); G["68_20gapbar"]=above&B(L<=E20); gb=B(H<E20); G["68_first_ma_gap"]=B(s(gb.astype(float))>0)&~B(s(gb.astype(float),2).rolling(20).max()>0)&B(C>s(H))&B(S50>s(S50,10))
    bo=B(H>s(H)); h1=bo&B(s(H)<s(H,2)); cnt=h1.astype(float).rolling(8).sum(); pull=B(s(hh(H,20),1)>=hh(H,20)); G["68_high2_ema"]=h1&B(cnt>=2)&B(ll(L,3)<=E20+.25*A)&B(E20>s(E20,5))&pull&B(C>s(H)); G["68_high2_ema"]=first(G["68_high2_ema"],5)
    ins=B(H<=s(H))&B(L>=s(L)); G["68_ii"]=B(s(ins.astype(float))>0)&B(s(ins.astype(float),2)>0)&B(C>s(H,1)); rev=B(pos>.7)&B(C>O)&B(L<s(L)); G["68_reversal_bar20"]=rev&B(L<=ll(L,20))&B(R>rg20)
    G["68_two_bar_rev"]=B(s(C)-s(O)<-.6*s(R))&B(C-O>.6*R)&B(s(R)>rg20)&B(C>=s(O)-.1*R)&B(ll(L,2)<=ll(L,20)); cl=B(s(O)-s(C)>.7*s(R))&B(s(R)>1.3*rg20); G["68_sell_climax"]=B(s(cl.astype(float),0).rolling(5).sum()>=2)&B(C>O)&B(C>s(mid))
    p1,p2,p3=s(ll(L,5),0),s(ll(L,5),6),s(ll(L,5),12); G["68_wedge"]=B(p1<p2)&B(p2<p3)&B((p2-p1)<(p3-p2))&B(C>s(H))&B(s(C)<=s(H,2)); mc=B(s((B(L>=s(L))).astype(float)).rolling(6).min()>0); G["68_micro_first_pull"]=mc&B(L<s(L))
    fb=B(s(L)<s(ll(L,20),2)); G["68_failed_break"]=fb&B(C>s(H)); spk=B(((C-O)>.6*R).astype(float).rolling(3).min()>0)&B(C-s(C,3)>2.5*A); G["68_spike"]=first(spk,5); G["68_spike_pull"]=B(s(spk.astype(float)).rolling(5).max()>0)&B(s(L)<s(L,2))&B(C>s(H)); G["68_db_pull"]=B((ll(L,5)-s(ll(L,10),6)).abs()<.3*A)&B(C>s(hh(H,3)))&B(ll(L,5)<=ll(L,40)+.5*A)
    tb=B(C-O>.7*R)&B(R>1.5*rg20); G["68_trend_bar"]=tb
    # 34 and 35 Volman on any candle
    dj=B((C-O).abs()<.35*R)&B(R<rg20); nE=B((L-E20).abs()<.35*A); G["34_double_doji"]=B(s(dj.astype(float))>0)&B(s(dj.astype(float),2)>0)&B(s((L-E20).abs())<.5*A)&B(E20>s(E20,5))&B(C>s(hh(H,2))); G["34_first_break"]=B(s(hh(C-E20,10),2)>2*A)&B(s(ll(L,3))<=E20+.3*A)&B(C>s(H))&B(E20>s(E20,5))&B(s(H)<s(H,2)); blk=s(hh(H,5))-s(ll(L,5)); G["34_block_break"]=B(blk<1.6*A)&B(s(C)>s(E20))&B(E20>s(E20,5))&B(C>s(hh(H,5)))
    # 65, 31, 38, 32
    G["65_inside_break"]=B(s(ins.astype(float))>0)&B(C>s(H,2))&B(C>E20); pin=B(np.minimum(O,C)-L>.6*R)&B(R>.8*rg20); G["65_pin_trend"]=pin&B(C>S50)&B(ll(L,1)<=ll(L,5)); G["65_engulf"]=B(s(C)<s(O))&B(C>s(O))&B(O<=s(C))&B(C>S50)&B(ll(L,2)<=ll(L,5)); bb=sma(C,20)-2*C.rolling(20).std(); G["65_stoch_boll"]=B(s(L)<s(bb))&B(s(Ks)<20)&xu(Ks,20)
    G["31_outside"]=B(H>s(H))&B(L<s(L))&B(C>s(H))&B(s(ll(L,1))<=s(ll(L,10))); pre=B(s(D)<20); eng=B(s(C)<s(O))&B(C>s(O))&B(O<=s(C)); ham=B(np.minimum(O,C)-L>2*(C-O).abs())&B(H-np.maximum(O,C)<.15*R); ms=B(s(O,2)-s(C,2)>.5*s(R,2))&B((s(C)-s(O)).abs()<.3*s(rg20))&B(C>(s(O,2)+s(C,2))/2)&B(C>O); prc=B(s(O)-s(C)>.5*s(R))&B(O<s(C))&B(C>(s(O)+s(C))/2)&B(C<s(O)); har=B(s(O)-s(C)>.6*s(R))&B(C>O)&B(C<s(O))&B(O>s(C)); tws=B((C>O).astype(float).rolling(3).min()>0)&B(C>pc)&B(pc>s(C,2))&B(pos>.7)&B(s(pos)>.7)
    for n,m in(("engulf",eng),("hammer",ham),("morningstar",ms),("piercing",prc),("harami",har),("3soldiers",tws)): G[f"38_{n}_filter"]=m&pre
    g1=B(O>s(H)); G["38_sakata_3gaps_fade"]=B((B(O<s(L))).astype(float).rolling(8).sum()>=3)&B(O<s(L)); G["32_first_pullback"]=B(s(tb.astype(float)&B(C>s(hh(H,20)))).rolling(5).sum()==1)&B(s(C)<s(C,2))&B(C>s(H)) if False else B(s((tb&B(C>s(hh(H,20)))).astype(float)).rolling(6).max()>0)&B(s(L)<s(L,2))&B(C>s(H))&B(ll(L,3)>s(hh(H,20),7)-.5*A)
    # 46 Stevens, 66 Tsay, 64
    G["46_macd_div"]=xu(macd,sig)&B(ll(L,10)<s(ll(L,20),10))&B(macd>s(ll(macd,20),10)); r14=rsi(14); G["46_rsi_div"]=B(ll(L,5)<s(ll(L,20),5))&B(ll(r14,5)>s(ll(r14,20),5)+3)&B(C>s(H)); G["66_panic2.5"]=B(ch<-.025)&B(s(ch)>-.025); G["66_panic5"]=B(ch<-.05); G["64_zero_ema_valley"]=B(s(ema(ch,10))<s(ema(ch,10),2))&B(ema(ch,10)>s(ema(ch,10)))&B(ema(ch,10)<0)
    return G
# 67: new moon, mean lunation from the 6-Jan-2000 18:14 UTC new moon (within about 14 hours of the true one)
def moon(cal): d=(cal-pd.Timestamp("2000-01-06 18:14")).total_seconds()/86400; return pd.Series(d%29.530588853,cal)
