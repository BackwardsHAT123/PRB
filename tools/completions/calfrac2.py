"""calfrac2.py API -> calfrac2_<api>.json : per-stage table from a Calfrac 'PUMP SCHEDULE - FRACTURING' report (one row per pump step, ~16 steps per stage).
A stage starts at each 'Pump in' step; rate = median slurry rate of the proppant steps, press = median average pressure of those steps, maxpress = largest max pressure,
fluid = sum of clean volume (bbl), prop = last 'Proppant Stage lbs' value. Columns are found by the right edge of the numbers (fractions of the page width, from Juniper 22W15-2NH)."""
import re,sys,glob,json,statistics as st
import pypdfium2 as pdfium
from stagecalc import boxes
COL={"rate":.300,"clean":.343,"cumgal":.386,"cumprop":.717,"conc":.631,"stageprop":.674,"maxp":.747,"avgp":.772}
TOL=.011
def num(t):
    m=re.match(r"\d[\d.,]*",t)
    if not m: return None,0
    s=m.group(0); n=len(s)
    s=s.rstrip(".,")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+",s) and not re.fullmatch(r"\d{1,3}\.\d{3}",s.replace(",",".")) :
        return float(re.sub(r"[.,]","",s)),n
    try: return float(s.replace(",","")),n
    except ValueError: return None,n
def thou(v):                                   # '9.641' is 9,641 psi
    return v*1000 if v is not None and v<100 else v
def page_rows(im):
    W=im.size[0]; b=boxes(im); b.sort(key=lambda r:(r[1]+r[3])/2)
    rows=[];cur=None
    for r in b:
        y=(r[1]+r[3])/2
        if cur is None or abs(y-cur[0])>7: cur=[y,[]]; rows.append(cur)
        cur[1].append(r)
    out=[]
    for y,rs in rows:
        d={"desc":""};
        for x0,y0,x1,y1,t in sorted(rs,key=lambda r:r[0]):
            if x0<.2*W and not re.fullmatch(r"\d{1,2}",t.strip()): d["desc"]+=t; continue
            v,n=num(t)
            if v is None: continue
            xr=x0+(x1-x0)*n/max(len(t),1)
            for k,c in COL.items():
                if abs(xr/W-c)<=TOL: d[k]=v; break
        out.append(d)
    return out
def run(api):
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        try: doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json"))); break
        except Exception: continue
    else: return []
    steps=[]
    for i in range(len(doc)):
        t=txt[i].lower().replace(" ","") if i<len(txt) else ""
        if t.count("sand")+t.count("flush")<5: continue
        for d in page_rows(doc[i].render(scale=3.2).to_pil().convert("RGB")):
            ds=d["desc"].lower().replace(" ","")
            if ds.startswith("pump"): steps.append(("start",d))
            elif "flush" in ds or "sand" in ds or "pad" in ds or "sweep" in ds or "swep" in ds or "acid" in ds or "break" in ds or "brak" in ds: steps.append(("step",d))
    stages=[];cur=None
    for k,d in steps:
        if k=="start": cur=[]; stages.append(cur)
        if cur is None: continue
        cur.append(d)
    res=[];cumg=[];cump=[]
    for n,s in enumerate(stages,1):
        sand=[d for d in s if (d.get("conc") or 0)>0 and "sand" in d["desc"].lower()]
        rates=[d["rate"] for d in sand if 30<=d.get("rate",0)<=140]
        avgp=[thou(d["avgp"]) for d in sand if d.get("avgp") is not None]
        maxp=[thou(d["maxp"]) for d in s if d.get("maxp") is not None]
        avgp=[v for v in avgp if 3000<=v<=13500]; maxp=[v for v in maxp if 3000<=v<=14000]
        prop=[d["stageprop"] for d in s if d.get("stageprop") and d["stageprop"]>=100]
        cp=[d["cumprop"] for d in s if d.get("cumprop")]
        cump.append(max(cp) if cp else None)
        cg=[d["cumgal"] for d in s if d.get("cumgal")]
        cumg.append(max(cg) if cg else None)
        res.append({"n":n,"rate":round(st.median(rates),1) if rates else None,"press":round(st.median(avgp)) if avgp else None,
                    "maxpress":round(max(maxp)) if maxp else None,"fluid":round(sum(d.get("clean") or 0 for d in s)) or None,
                    "prop":None,"cumgal":cumg[-1],"cumprop":cump[-1]})
    pp=0
    for r in res:                                  # stage sand = change in the cumulative proppant column
        c=r.pop("cumprop")
        if c and c>pp and 20000<=c-pp<=1500000: r["prop"]=round(c-pp); pp=c
    prev=0
    for r in res:                                  # fluid = change in cumulative clean gallons / 42 when plausible
        c=r.pop("cumgal")
        if c and c>prev and 3000<=(c-prev)/42<=40000: r["fluid"]=round((c-prev)/42); prev=c
        elif r["fluid"] and not 3000<=r["fluid"]<=40000: r["fluid"]=None
    return res
if __name__=="__main__":
    r=run(sys.argv[1]); json.dump(r,open(f"calfrac2_{sys.argv[1]}.json","w"))
    print(sys.argv[1],len(r),"stages",r[:3],sum(x["prop"] or 0 for x in r))
