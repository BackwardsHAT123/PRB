"""stagepg.py API -> stagepg_<api>.json : Schlumberger job report with ONE PAGE PER STAGE ('STAGE n', an 'As Measured Totals' table (slurry bbl, pump time, clean fluid gal, proppant lb)
and a block of labelled lines: Average / Maximum Treating Pressure, Average / Maximum Injection Rate, Total Clean Fluid (bbl), ISIP, FG)."""
import sys,json,glob,re,pypdfium2 as pdfium
from stagecalc import boxes
def num(t):
    m=re.match(r"\s*(\d[\d,.]*)",t)
    if not m: return None
    s=m.group(1).rstrip(".,")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+",s) and "." not in s.replace(",",""): s=s.replace(",","")
    try: return float(s.replace(",",""))
    except ValueError: return None
def lab(k):
    if "treatingpress" in k or "treatingpres" in k:
        return "press" if k.startswith(("av","ave")) else "maxpress" if k.startswith("max") else None
    if "ection" in k and "rat" in k: return "rate" if k.startswith(("av","ave")) else "maxrate" if k.startswith("max") else None
    if "cleanf" in k and "total" in k: return "fluid"
    if k.startswith("isip") or k.startswith("sip") or k.startswith("lsip"): return "isip"
    if k.startswith("fg"): return "fg"
def page(im):
    b=boxes(im); W,H=im.size; out={}; n=None
    for x0,y0,x1,y1,t in b:
        m=re.fullmatch(r"\s*STAGE\s*(\d{1,3})\s*",t,re.I)
        if m and y0<.35*H: n=int(m.group(1))
    for x0,y0,x1,y1,t in b:
        k=t.lower().replace(" ","").replace("-","")
        key=lab(k)
        if not key or key in out or x0>.4*W: continue
        cand=[r for r in b if abs((r[1]+r[3])/2-(y0+y1)/2)<12 and r[0]>x1-5 and r[0]<.7*W]
        cand.sort(key=lambda r:r[0])
        for r in cand:
            v=num(r[4])
            if v is not None: out[key]=v; break
    # value column by units (labels are often misread): first two 'psi' lines are average and maximum treating pressure, first 'bbl/min' line the average rate
    col=sorted([r for r in b if .3*W<r[0]<.5*W and r[1]>.25*H and num(r[4]) is not None],key=lambda r:r[1])
    psi=[num(r[4]) for r in col if re.search(r"p\s*s\s*i",r[4],re.I)]
    rt=[num(r[4]) for r in col if re.search(r"b+l?/?\s*min|bpm",r[4],re.I)]
    if len(psi)>=2 and 3000<=psi[0]<=13500 and psi[0]<=psi[1]: out["press"]=psi[0]; out["maxpress"]=psi[1]
    elif psi and 3000<=psi[0]<=13500: out.setdefault("press",psi[0])
    if rt and 20<=rt[0]<=140: out["rate"]=rt[0]
    # table row: four numbers just under the 'As Measured Totals' header
    tab=[r for r in b if num(r[4]) is not None and .1*H<(r[1]+r[3])/2<.42*H]
    ys=sorted({round((r[1]+r[3])/2/12) for r in tab})
    for yy in ys:
        row=sorted([r for r in tab if round((r[1]+r[3])/2/12)==yy],key=lambda r:r[0])
        if len(row)==4: out["tab"]=[num(r[4]) for r in row]; break
    if n is None:
        for x0,y0,x1,y1,t in b:
            m=re.search(r"Section\s*\d+:.*Stage\s*0*(\d{1,3})",t,re.I)
            if m: n=int(m.group(1)); break
    if n is None or len(out)<3: return None
    out["n"]=n; return out
def run(api):
    res={}; pg={}
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        try: doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json")))
        except Exception: continue
        for i in range(min(len(doc),len(txt))):
            t=txt[i].lower().replace(" ","")
            if not ("treatingpress" in t or "asmeasured" in t or "treatingpres" in t or "materialbalance" in t): continue
            im=doc[i].render(scale=2.4).to_pil().convert("RGB"); r=page(im)
            if r: res[r["n"]]=r; pg[i]=r["n"]
        if len(pg)>=3:       # pages between the first and last stage page that the stored OCR text did not flag: one page per stage, so try them too
            for i in range(min(pg),max(pg)+1):
                if i in pg: continue
                r=page(doc[i].render(scale=2.4).to_pil().convert("RGB"))
                if r and r["n"] not in res: res[r["n"]]=r
    rows=[]
    for n in sorted(res):
        r=res[n]; tab=r.get("tab") or [None]*4
        rows.append({"n":n,"press":r.get("press"),"maxpress":r.get("maxpress"),"rate":r.get("rate"),"isip":r.get("isip"),"fg":r.get("fg"),
                     "fluid":(round(tab[2]/42,1) if tab[2] and (not r.get("fluid") or abs(r["fluid"]*42/tab[2]-1)>.05) else r.get("fluid")),"prop":tab[3]})
    for x in rows:
        if x["press"] and x["maxpress"] and x["press"]>=x["maxpress"]: x["press"]=None      # average equal to or above maximum = a misread line
    return rows
if __name__=="__main__":
    r=run(sys.argv[1]); json.dump(r,open(f"stagepg_{sys.argv[1]}.json","w"))
    print(sys.argv[1],len(r),"stages",r[:2],"...",r[-1:] if r else "","sand",sum(x["prop"] or 0 for x in r))
