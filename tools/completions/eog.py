"""eog.py api -> eog_<api>.json: per-stage rows from EOG's own printed 'Completion Report.xlsx' (ave/max rate, ave/max pressure, sand lb, water and slurry bbl)."""
import sys,json,glob,re,statistics as st,pypdfium2 as pdfium
from stagecalc import boxes,val
from orient import best_rotation
from lib import cols_of,colvals
RNG={"press":(1500,13500),"maxpress":(1500,14500),"rate":(30,140),"maxrate":(30,150),"fluid":(3000,40000),"prop":(100000,1500000)}
def page_rows(bx):
    bx=[(b[0],b[1],b[2],b[3],re.sub(r'^([1-9]\d?)\.(\d{3})$',r'\1\2',b[4].strip())) if re.match(r'^[1-9]\d?\.\d{3}$',b[4].strip()) else b for b in bx]    # thousands comma read as a period
    nums,cl=cols_of(bx,tol=16,minn=8)
    D=[(cx,colvals(nums,cx,16)) for cx in cl]
    med=lambda d:st.median(v for _,v in d[1])
    D0=list(D)
    while len(D)>10 and med(D[-1])==0: D=D[:-1]
    if len(D)<9: return None
    m={"maxpress":D[-1],"press":D[-2],"maxrate":D[-3],"rate":D[-4],"fluid":D[-5],"prop":D[-8]}
    if not (30<=med(m["rate"])<=140 and 1500<=med(m["press"])<=13500 and 100000<=med(m["prop"])<=1500000):
        # 2016+ layout: ... PROPPANT lbs | (sand conc lb/bbl) | water bbl | slurry bbl | avg psi | max psi | avg bpm | max bpm | casing min | casing max.
        # Anchor on the average-rate column (first one after the proppant column with a median of 30-140 whose right neighbour is also 30-150) and count back.
        p=next((i for i,d in enumerate(D0) if 100000<=med(d)<=1500000),None)
        r=next((i for i in range((p or 0)+1,len(D0)-1) if 30<=med(D0[i])<=140 and 30<=med(D0[i+1])<=150),None) if p is not None else None
        if r is not None and r+3<len(D0) and 1500<=med(D0[r+2])<=14000 and 1500<=med(D0[r+3])<=15000 and r-1>p:      # rate-first template: slurry | avg bpm | max bpm | avg psi | max psi
            m={"prop":D0[p],"fluid":D0[r-1],"rate":D0[r],"maxrate":D0[r+1],"press":D0[r+2],"maxpress":D0[r+3]}
        elif r is not None and r-4>=p:      # pressure-first template: slurry | avg psi | max psi | avg bpm | max bpm
            m={"prop":D0[p],"fluid":D0[r-3],"press":D0[r-2],"maxpress":D0[r-1],"rate":D0[r],"maxrate":D0[r+1]}
    base=max(("press","rate","maxpress","maxrate","fluid","prop"),key=lambda k:len(m[k][1]))      # the most complete column sets the rows
    rowsy=sorted(y for y,_ in m[base][1]); yc=[]
    for y in rowsy:
        if yc and y-yc[-1][-1]<12: yc[-1].append(y)
        else: yc.append([y])
    rows=[]
    for c in yc:
        y=sum(c)/len(c); r={}
        for k,d in m.items():
            v=sorted(((abs(yy-y),x) for yy,x in d[1] if abs(yy-y)<13)); r[k]=v[0][1] if v else None
        rows.append(r)
    pm=st.median([r["prop"] for r in rows if r["prop"]] or [0])
    rows=[r for r in rows if not (r["prop"] and pm and r["prop"]>4*pm)]
    return rows
def clean(r):
    for k,(lo,hi) in RNG.items():
        v=r.get(k)
        if v is not None and not lo<=v<=hi: r[k]=None
    return r
def run(api):
    import time; t0=time.time(); best=[]      # a well with no table used to burn over an hour trying every rotation and scale on every page
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json")))
        for i in range(len(doc)):
            t=txt[i].lower().replace(" ","") if i<len(txt) else ""
            if i<2 or len(t)>6000: continue      # Form 3 pages and long text pages are not the table
            if sum(w in t for w in ("proppant","slurry","bpm","psi","stage","sand"))<2: continue      # chart or form pages carry none of the table's words
            if time.time()-t0>1200: break      # 20 minutes per well at most
            r0,_=best_rotation(doc[i]); got=False; cand=None
            for scale in (2.6,4.4):          # small-print pages need a larger render
                im=doc[i].render(scale=scale).to_pil().convert("RGB")
                for rot in dict.fromkeys((r0,0,90,270,180)):      # keep the rotation that reads the most proppant cells (an upside-down page still gives rows, with the wrong columns)
                    rows=page_rows(boxes(im.rotate(rot,expand=True) if rot else im))
                    if not rows or len(rows)<8: continue
                    rows=[clean(r) for r in rows]; sc=sum(1 for r in rows if r.get("prop"))
                    if cand is None or sc>cand[0]: cand=(sc,rot,rows)
                    if sc>=0.7*len(rows): got=True; break
                if got: break
            if cand: best.append((i+1,cand[1],cand[2]))
    return best
if __name__=="__main__":
    b=run(sys.argv[1]); json.dump(b,open(f"eog_{sys.argv[1]}.json","w"))
    for p,rot,rows in b: print(sys.argv[1],"page",p,"rot",rot,"rows",len(rows),rows[:2],rows[-1])
