"""oxysum.py API -> oxysum_<api>.json : operator-written 'Frac Summary, by Stage' attachment (Stage, Stim type, Total fluid, Avg pressure, Avg rate, Total proppant), page usually scanned sideways.
Columns are found from the header words, rows by y, stage numbers from the Stage column."""
import sys,json,glob,re,pypdfium2 as pdfium
from stagecalc import boxes,val
H=(("fluid",lambda k:k.startswith("totalfluid")),("press",lambda k:k.startswith("avgpress") or k.startswith("avepress")),("rate",lambda k:k.startswith("avgrate") or k.startswith("averate")),
   ("prop",lambda k:k.startswith("totalpropp") or k.startswith("proppant(")),("stage",lambda k:k in("stage","stag","stage:")))
TOK=(("isip","finalisip"),("press","avgpress"),("press","avepress"),("rate","avgrate"),("rate","averate"),("fluid","totalfluid"),("prop","totalpropp"),("prop","proppant("),("stage","stage"))
def heads(b):
    """(x,y,key) for every header token; a box holding several headers (OCR merged two columns) is split by character position"""
    out=[]
    for x0,y0,x1,y1,t in b:
        k=t.lower().replace(" ",""); L=max(len(k),1)
        if k.startswith("stage") and len(k)>8: k=k[5:]; x0=x0+(x1-x0)*5/L; L=len(k)
        found=[(k.find(tok),key,tok) for key,tok in TOK if tok in k and tok!="stage"] or ([(0,"stage","stage")] if k in("stage","stag") else [])
        for pos,key,tok in found:
            out.append((x0+(x1-x0)*(pos+len(tok)/2)/L if len(found)>1 else (x0+x1)/2,(y0+y1)/2,key))
    return out
def page(im):
    b=boxes(im); W=im.size[0]; hl=heads(b); hd={}
    for x,y,key in hl:
        if key not in hd: hd[key]=(x,y)
    if "press" not in hd or "stage" not in hd or len(hd)<4: return None
    hy=max(y for _,y in hd.values()); comp=[]
    for r in b:
        if abs((r[1]+r[3])/2-hy)<45 and val(r[4]) is None and not r[4].strip().startswith("(") and r[4].strip().lower()!="total":
            comp.append(((r[0]+r[2])/2,None))
    comp=[c for c in comp if not any(abs(c[0]-x)<25 for x,_,_ in hl)]+[(x,key) for x,_,key in hl]
    sx=hd["stage"][0]
    nums=[((r[0]+r[2])/2,(r[1]+r[3])/2,val(r[4])) for r in b if val(r[4]) is not None and (r[1]+r[3])/2>hy+18]
    pts=[]
    for x,y,v in nums:
        if abs(x-sx)<30 and v==int(v) and 0<=v<=90: pts.append((y,"n",v)); continue
        cx,ck=min(comp,key=lambda c:abs(c[0]-x))
        if ck in ("fluid","press","rate","prop","isip") and abs(cx-x)<55: pts.append((y,ck,v))
    pts.sort(key=lambda p:p[0]); rows={}; cur=None; gid=0
    for y,k,v in pts:
        if cur is None or y-cur>10: gid+=1
        cur=y; rows.setdefault(gid,{}).setdefault(k,[]).append(v)
    ys={g:sum(y for y,k,v in pts if False) for g in rows}
    gy={}
    cur=None;gid=0
    for y,k,v in pts:
        if cur is None or y-cur>10: gid+=1
        cur=y; gy.setdefault(gid,[]).append(y)
    gy={g:sum(l)/len(l) for g,l in gy.items()}
    kn=[(gy[g],int(r["n"][0])) for g,r in rows.items() if "n" in r]
    if len(kn)<3: return None
    ds=sorted((y2-y1)/(n2-n1) for (y1,n1),(y2,n2) in zip(kn,kn[1:]) if n2>n1)
    pitch=ds[len(ds)//2]
    out=[]
    for g in sorted(rows):
        r=rows[g]
        if sum(1 for k in ("fluid","press","rate","prop","isip") if k in r)<2: continue
        n=int(r["n"][0]) if "n" in r else None
        if n is None:
            y0,n0=kn[0]; n=n0+round((gy[g]-y0)/pitch)
        if n<1: continue
        out.append({"n":n,**{k:(r[k][0] if k in r else None) for k in ("fluid","press","rate","prop","isip")}})
    return out
def clean(r):
    for k,(lo,hi) in {"isip":(1000,9500),"press":(2000,13500),"rate":(30,140),"fluid":(3000,40000),"prop":(100000,1500000)}.items():
        v=r.get(k)
        if v is not None and k=="press" and v<100: v*=1000
        r[k]=v if v is not None and lo<=v<=hi else None
    return r
def run(api):
    best=[]
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        try: doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json")))
        except Exception: continue
        for i in range(min(len(doc),len(txt))):
            t=txt[i].lower().replace(" ","")
            if not ("bystage" in t or "avgpressure" in t): continue
            im=doc[i].render(scale=2.4).to_pil().convert("RGB")
            for rot in (0,90,270):
                r=page(im.rotate(rot,expand=True) if rot else im)
                if r and len(r)>=8:
                    r=[clean(x) for x in r]
                    if sum(1 for x in r if x["press"])>=.6*len(r): best.append((i+1,rot,r)); break
    return best
if __name__=="__main__":
    b=run(sys.argv[1]); json.dump(b,open(f"oxysum_{sys.argv[1]}.json","w"))
    for p,rot,rows in b: print(sys.argv[1],"page",p,"rot",rot,"rows",len(rows),[x["n"] for x in rows][:40],rows[:2],"sand",sum(x["prop"] or 0 for x in rows))
