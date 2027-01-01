import sys; sys.path.insert(0,"."); import fno_book_paper as B
base=[("put1",15,"pop5"),("put05",15,"pop5"),("put1",30,"ivmad"),("put1",4,"dip5"),("jade",15,"pop5"),("jade",30,"ivmad"),("jade",4,"dip5"),("covcallitm",15,"up"),("covcallitm",4,"dip5"),("callspreadput",30,None),("callratioput",4,None),("futput",30,None),("riskrev",4,"dip5"),("put1",15,"up"),("covcallitm",30,"ivmad")]
C={}
for sh,d,f in base:
    for tp in(None,.5):
        for sl in(None,1.0,2.0):
            for tm in(None,"half"): C[f"{sh}|{d}|{f}|{tp}|{sl}|{tm}"]=(sh,d,f,tp,sl,tm,None,"bullish","x")
ks=list(C)[int(sys.argv[1])::4]; B.CELLS={k:C[k] for k in ks}; src=open("docs/research/books_17_25/wired.py").read(); sys.argv=["w","/dev/shm/b2",f"/dev/shm/b2/cand{sys.argv[1]}.json"]; exec(src)
