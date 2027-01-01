import sys,re,glob,os
B='/dev/shm/b3/'
def pages(b):
    o=sorted(glob.glob(f'{B}o/{b}.*.txt'))
    t=open(f'{B}b{b}.txt',errors='ignore').read().split('\f')
    if o and sum(map(len,t))<20*len(t)+5000: return [open(f,errors='ignore').read() for f in o]
    return t
ACT=re.compile(r'\b(buy|sell|enter|entry|exit|go long|go short|short|long position|stop|target|liquidate|cover|initiat)\w*',re.I)
CND=re.compile(r'\b(when|if|once|after|above|below|cross\w*|breaks?|close[sd]?|high|low|days?|weeks?|bars?|average|percent|%|retrace\w*|oscillator|volume|gap|signal)\b',re.I)
NUM=re.compile(r'\d')
def sents(p):
    p=re.sub(r'-\n\s*','',p); p=re.sub(r'\s+',' ',p)
    return re.split(r'(?<=[.!?:;])\s+',p)
def score(s):
    a=len(ACT.findall(s)); c=len(CND.findall(s)); n=len(NUM.findall(s))
    if not a or c<2 or len(s)>600 or len(s)<30: return 0
    return min(a,3)*2+min(c,6)+min(n,3)+(3 if re.search(r'\b(rule|strategy|system|signal|setup|set-up|method)\b',s,re.I) else 0)
if __name__=='__main__':
    m=sys.argv[1]
    if m=='idx':
        for b in sys.argv[2:]:
            P=pages(b); c=[sum(score(s)>=9 for s in sents(p)) for p in P]
            print(b,'pages',len(P),'chars',sum(map(len,P)),'withtext',sum(len(p)>200 for p in P),'rulepages',sum(x>0 for x in c),'rule sents',sum(c))
    if m=='top':
        b,n=sys.argv[2],int(sys.argv[3]); th=int(sys.argv[4]) if len(sys.argv)>4 else 12
        P=pages(b);L=[(score(s),i+1,s) for i,p in enumerate(P) for s in sents(p) if not re.search(r"Copyright|^Index|Library of Congress",s)]
        L=sorted([x for x in L if x[0]>=th],key=lambda x:-x[0])[:n]; L.sort(key=lambda x:x[1]); last=0
        for sc,i,s in L: print((f'[{i}] ' if i!=last else ' ')+s.strip()[:330]); last=i
    if m=='p':
        b=sys.argv[2]; a,z=map(int,sys.argv[3].split('-'))
        for i,p in enumerate(pages(b)[a-1:z]): print(f'=={a+i}',re.sub(r'\s+',' ',p))
    if m=="toc0":
        b=sys.argv[2]
        for i,p in enumerate(pages(b)[:25]):
            if re.search(r'contents|chapter\s+\d',p,re.I): print(f'=={i+1}',re.sub(r'[ .]{3,}',' ',re.sub(r'\s+',' ',p))[:2500])
