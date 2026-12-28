"""B-1722: does the "not overpriced" rule (IV <= 1.25x the index's median contract IV) pick better options? Minute tape, every contract."""
import json,gzip,glob,collections,statistics as st
D=collections.defaultdict(dict); 
for f in sorted(glob.glob('docs/fno_tape/*.gz')):
    d=json.load(gzip.open(f,'rt'))
    for m in d['tape']:
        h,mi=map(int,m['minute'].split(':')); D[d['day']][h*60+mi]=m
print({k:len(v) for k,v in D.items()})
G=collections.defaultdict(lambda:collections.defaultdict(list))
for day,M in D.items():
    px={}
    for t,m in M.items():
        ci=m['cols']; 
        for u,rr in m['rows'].items():
            for r in rr: px[(r[0],t)]=r[1]
    last={}
    for t in sorted(M):
        if t%5: continue
        m=M[t]; ix={c:i for i,c in enumerate(m['cols'])}
        if 'iv_pct' not in ix: continue
        for u,rr in m['rows'].items():
            iv=[r[ix['iv_pct']] for r in rr if r[ix['iv_pct']]]
            if len(iv)<6: continue
            med=st.median(iv)
            for r in rr:
                v,de,p,dte=r[ix['iv_pct']],r[ix['delta']],r[1],r[ix['days_to_expiry']]
                if not v or not de or not p or p<20 or dte is None or dte<2: continue
                b=px.get((r[0],t-5)); e=next((px[(r[0],t+k)] for k in (15,16,14,17) if (r[0],t+k) in px),None)
                if not e: continue
                q=v/med; g='<=0.9' if q<=.9 else '0.9-1.0' if q<=1 else '1.0-1.1' if q<=1.1 else '1.1-1.25' if q<=1.25 else '>1.25'
                n=100*(e/p-1)-0.8; x=(day,n)
                G['all contracts'][g].append(x)
                if .35<=abs(de)<=.65: G['delta 0.35-0.65'][g].append(x)
                if b and p/b-1>=.03:
                    G['rising 3% in 5 min'][g].append(x)
                    if .35<=abs(de)<=.65: G['rising 3% and delta 0.35-0.65'][g].append(x)
def s(x):
    v=[n for _,n in x]; w=sum(a for a in v if a>0); l=-sum(a for a in v if a<0); days=collections.defaultdict(list)
    for d,n in x: days[d].append(n)
    return dict(n=len(v),days=len(days),pfnet=round(w/l,3) if l else None,avg=round(sum(v)/len(v),2),win=round(100*sum(a>0 for a in v)/len(v),1),days_up=sum(sum(z)>0 for z in days.values()))
out={k:{g:s(x) for g,x in sorted(v.items())} for k,v in G.items()}
for k,v in out.items():
    print(k); [print('  ',g,z) for g,z in v.items()]
json.dump(out,open('%s/bl/b1722.json'%__import__('os').environ['SS'],'w'),indent=1)
