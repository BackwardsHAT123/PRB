"""slb.py API -> slb_<api>.json : Schlumberger per-stage summary in columns (one column per stage, rows: Open Wellhead, Proppant Total, Average Rate, Average Pressure,
ISIP, Fracture Gradient, Total Including VL). Pages are found by their stored OCR text ('Proppant Total' and 'ISIP'); rows by their label, stages by the numbered 'Stage' header row."""
import re,sys,glob,json
import pypdfium2 as pdfium
from stagecalc import boxes
KEY=(("stage",lambda k:k.startswith("stage")),("press",lambda k:"pressure" in k and k[:2] in ("av","au","ave")),("rate",lambda k:"rate" in k and k[:2] in ("av","au")),
     ("isip",lambda k:"sip(" in k and k.endswith("psi)")),("fg",lambda k:"gradient" in k),("prop",lambda k:k.startswith("proppant")),("fluid",lambda k:"includ" in k))
def val(t):
    s=t.strip().replace(" ","").strip(".,")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+",s): s=re.sub(r"[.,]","",s)       # '2.075.' / '8,030.' = thousands
    try: return float(s.replace(",",""))
    except ValueError: return None
def page(im):
    b=boxes(im); W=im.size[0]; lab={}
    for x0,y0,x1,y1,t in b:
        k=t.lower().replace(" ","")
        if x0<.3*W:
            for key,f in KEY:
                if f(k) and (key not in lab or key=="isip" and (y0+y1)/2>lab[key]): lab[key]=(y0+y1)/2
    def row(y): return sorted([r for r in b if abs((r[1]+r[3])/2-y)<11 and r[0]>.2*W],key=lambda r:r[0])
    base=[(k,row(lab[k])) for k in ("press","rate","isip","fg","prop","fluid") if k in lab]
    if not base: return {}
    cols=[(r[0]+r[2])/2 for r in max((rw for _,rw in base),key=len)]
    if len(cols)<3: return {}
    gap=min(b2-a for a,b2 in zip(cols,cols[1:]))
    nearest=lambda xc:min(range(len(cols)),key=lambda i:abs(cols[i]-xc))
    known={}
    if "stage" in lab:
        for r in row(lab["stage"]):
            m=re.fullmatch(r"\s*(\d{1,3})\.?\s*",r[4]); xc=(r[0]+r[2])/2; i=nearest(xc)
            if m and abs(cols[i]-xc)<.6*gap: known[i]=int(m.group(1))
    if known: off=sorted(n-i for i,n in known.items()); o=off[len(off)//2]
    else: o=None                                    # no readable Stage row: the caller numbers the columns after the previous page
    stage_txt={nearest((r[0]+r[2])/2):r[4] for r in row(lab["stage"])} if "stage" in lab else {}
    skip={i for i,t in stage_txt.items() if known and re.search(r"[A-Za-z]{3,}",t)}      # Average / Total columns
    res={i:{} for i in range(len(cols)) if i not in skip}
    for key,rw in base:
        for r in rw:
            xc=(r[0]+r[2])/2; i=nearest(xc)
            if abs(cols[i]-xc)>.6*gap: continue
            v=val(r[4])
            if v is not None and i in res: res[i][key]=v
    if o is None: return {"cols":[res[i] for i in sorted(res)]}
    return {i+o:v for i,v in res.items() if i+o>=1}
def run(api):
    f=sorted(glob.glob(f"wells/{api}/f3_*.pdf"))
    out={}
    for ff in f:
        try: doc=pdfium.PdfDocument(ff); txt=json.load(open(ff.replace(".pdf",".json")))
        except Exception: continue                  # damaged or never-OCR'd download
        for i in range(len(doc)):
            t=txt[i].lower().replace(" ","") if i<len(txt) else ""
            readable=len(re.findall(r"[a-z]{4,}",txt[i].lower()))>=15 if i<len(txt) else False
            if i<2 or i>=14: continue                       # the stage table sits in the first pages after the Form 3; sideways scans read as gibberish, so every page there is tried
            if readable and len(re.findall(r"[a-z]{4,}",txt[i].lower()))>=120 and not ("proppanttotal" in t and "isip" in t): continue
            im=doc[i].render(scale=3.0).to_pil().convert("RGB"); r={}
            for rot in (0,90,270,180):
                r=page(im.rotate(rot,expand=True) if rot else im)
                if r: break
            if "cols" in r:
                base=max(out)+1 if out else 1
                r={base+j:v for j,v in enumerate(r["cols"])}
            for n,v in r.items(): out.setdefault(n,{}).update(v)
    rows=[]
    for n in sorted(out):
        v=out[n]
        rows.append({"n":n,"isip":v.get("isip"),"press":v.get("press"),"rate":v.get("rate"),"fg":v.get("fg"),"fluid":v.get("fluid"),"prop":v.get("prop")})
    return rows
if __name__=="__main__":
    r=run(sys.argv[1]); json.dump(r,open(f"slb_{sys.argv[1]}.json","w"))
    print(sys.argv[1],len(r),"stages",r[:2],"sand",sum(x["prop"] or 0 for x in r),"fluid",sum(x["fluid"] or 0 for x in r))
