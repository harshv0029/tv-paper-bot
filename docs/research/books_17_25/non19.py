"""One position at a time per index (a new one only when the last is closed), averaged over 5 start days."""
import pickle,numpy as np,pandas as pd; from ev19 import pf,filt,EX,exitpl
GG={s:pickle.load(open(f"/dev/shm/b2/{s}.pkl","rb")) for s in("NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY")}; XD={e[0]:e for e in EX}
def run(st,side,tt,f,ex,syms=None,show=True):
    al=[];txt=[]
    for s,G in GG.items():
        if syms and s not in syms: continue
        R,PA=next((R,P) for n,R,P in G["out"] if n==st); i=R.i.values; base=np.maximum(np.abs(R.prem.values),.35*R.em.values); v,k=exitpl(PA*side,R.m.values,base,XD[ex]); x=v-R.cost.values; a=np.flatnonzero((R.t.values==tt)&filt(G,i,f)); a=a[np.argsort(i[a])]; ys=[]
        for ph in range(5):
            free=-1
            for z in a[a>=0]:
                if i[z]<ph: continue
                if i[z]>=free+ (ph if free<0 else 0): ys.append((s,G["days"][i[z]],x[z],k[z],v[z])); free=i[z]+k[z]
        Y=np.array([q[2] for q in ys]); al+=ys; txt.append(f"{s[:5]} {pf(Y):.2f} n{len(Y)/5:.0f}")
    A=pd.DataFrame(al,columns="s d x k v".split()); y=A.x.values; o=A.d.values>="2024"; yy=A.groupby(A.d.str[:4]).x.apply(lambda q:round(pf(q.values),2)).to_dict()
    if show: print(f"{st:12s} {'S' if side<0 else 'L'} dte{tt:2d} {f:14s} {ex:12s} PF {pf(y):.2f} n {len(y)/5:.0f} IS {pf(y[~o]):.2f} OOS {pf(y[o]):.2f} -3best {pf(np.sort(y)[:-15]):.2f} win {(y>0).mean():.2f} avg {100*y.mean():.2f}% worst {100*y.min():.1f}% hold {A.k.mean():.1f}d |",*txt,yy)
    return A
