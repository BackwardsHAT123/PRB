"""halwell.py api -> halw_<api>.json: per-interval rows from the Halliburton 'Well Summary' page (landscape table, one row per interval).
Columns left to right: Interval | Date Completed (Excel date serial) | Average Pressure, Rate, Visc, Temp, pH | Max Pressure, Rate |
FR-76 Water, 15% HCl, 20# Hybor G, Treated Water, Total Fluid (each gal then bbl) | 100 Mesh lbs | Premium White 40/70 lbs | Total Proppant lbs.
A reading is only kept when exactly the 20 data columns are found and Total Fluid gal / 42 agrees with its bbl column.
Interval 1 is a prime-up (no proppant) and is not a stage: rows with no proppant are dropped and the rest renumbered from 1.
Output {stage: {press, rate, maxpress, maxrate, fluid (bbl), prop (lb)}} like hal3.py."""
import sys,json,glob,re,statistics as st,pypdfium2 as pdfium
from stagecalc import boxes,val as val0
def val(t):
    """OCR reads some thousands commas as periods (92.407 for 92,407): a separator followed by exactly three digits is a thousands separator; 70.1 and 10.8 stay decimals."""
    t=t.strip().replace(" ","")
    if re.match(r"^\d{1,3}([.,]\d{3})+$",t): return float(re.sub(r"[.,]","",t))
    return val0(t)
api=sys.argv[1]; out=f"halw_{api}.json"; DEBUG=len(sys.argv)>2
def parse(bx):
    nums=[((b[0]+b[2])/2,(b[1]+b[3])/2,val(b[4])) for b in bx if val(b[4]) is not None]
    if len(nums)<120: return None
    xs=sorted(n[0] for n in nums); cl=[]
    for x in xs:
        if cl and x-cl[-1][-1]<14: cl[-1].append(x)
        else: cl.append([x])
    cols=[sum(c)/len(c) for c in cl if len(c)>=8]
    cells=[sorted((y,v) for x,y,v in nums if abs(x-cx)<12) for cx in cols]
    big=max(cells,key=len); ys=sorted(y for y,_ in big)
    gaps=[b-a for a,b in zip(ys,ys[1:])]; med=st.median(gaps)
    cut=next((i+1 for i,g in enumerate(gaps) if g>2.2*med),len(ys))     # the Planned / Recorded summary rows sit below a bigger gap
    ys=ys[:cut]; n=len(ys); ytol=med*0.45
    if n<3: return None
    colvals=[]
    for c in cells:
        d={}
        for y,v in c:
            j=min(range(n),key=lambda i:abs(ys[i]-y))
            if abs(ys[j]-y)<ytol: d[j+1]=v
        colvals.append(d)
    colvals=[d for d in colvals if len(d)>=n*0.6]
    # drop the Interval column (small whole numbers 1..n) and the date column (Excel serials) when OCR picked them up
    if colvals and all(abs(k-v)<0.5 for k,v in colvals[0].items()): colvals.pop(0)
    if colvals and 30000<=st.median(colvals[0].values())<=60000: colvals.pop(0)
    if DEBUG: print("rows",n,"data columns",len(colvals),[round(st.median(d.values())) for d in colvals])
    if len(colvals)!=20: return None
    P,R,V,T,PH,MP,MR=colvals[:7]; tfg,tfb=colvals[15],colvals[16]; prop=colvals[19]
    common=[k for k in tfg if k in tfb and tfb[k]]
    if len(common)<n*0.6 or sum(1 for k in common if abs(tfg[k]/42/tfb[k]-1)<0.03)<0.6*len(common): return None
    rows=[]
    for k in range(1,n+1):
        r={}
        if k in P: r["press"]=P[k]
        if k in R: r["rate"]=R[k]
        if k in MP: r["maxpress"]=MP[k]
        if k in MR: r["maxrate"]=MR[k]
        if k in tfb: r["fluid"]=tfb[k]
        if k in prop: r["prop"]=prop[k]
        rows.append(r)
    return rows
res={}
for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
    try: txt=json.load(open(f.replace(".pdf",".json"))); doc=pdfium.PdfDocument(f)
    except Exception: continue
    for i,t in enumerate(txt):
        tl=t.lower().replace(" ","")
        if "ummary" not in tl or "proppant" not in tl: continue      # OCR sometimes reads "Well Summary" as "Well 5ummary"
        rows=parse(boxes(doc[i].render(scale=2.6).to_pil().convert("RGB")))
        if DEBUG: print(f,"page",i+1,"->",None if rows is None else len(rows),"rows")
        if rows:
            fr=[r for r in rows if r.get("prop",1)>0 and r.get("rate",99)>=30]      # drop only rows that show 0 lb (the prime-up); a row whose proppant cell was not read stays
            for r in fr:       # OCR drops the decimal point in rates (655 for 65.5) and now and then a digit: repair the first, blank values far from the column median
                for k in ("rate","maxrate"):
                    if r.get(k,0)>150: r[k]=r[k]/10
            for k,tol in (("press",0.35),("maxpress",0.35),("rate",0.3),("maxrate",0.3),("fluid",0.35),("prop",0.2)):
                vals=[r[k] for r in fr if k in r]
                if len(vals)>=5:
                    m=st.median(vals)
                    for r in fr:
                        if k in r and abs(r[k]-m)>tol*m: r.pop(k)
            for r in fr: res[str(len(res)+1)]=r
if res: json.dump(res,open(out,"w"))
print(api,len(res),"stages")
