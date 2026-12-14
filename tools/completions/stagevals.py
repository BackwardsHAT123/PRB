"""stagevals.py API -> stagevals_<api>.json : Continental 'Section 5: Stage Values' table (Schlumberger job report): per stage Max/Avg rate, Max/Avg pressure, Clean fluid (bbl, gal), proppant mesh columns, chemicals.
Columns are found by x clustering and recognised by their values; rows by y."""
import sys,json,glob,re,statistics as st,pypdfium2 as pdfium
from stagecalc import boxes,val
def cl(xs,tol=14):
    c=[]
    for x in sorted(xs):
        if c and x-c[-1][-1]<tol: c[-1].append(x)
        else: c.append([x])
    return [(sum(g)/len(g),len(g)) for g in c]
def page(im):
    b=boxes(im); nums=[((r[0]+r[2])/2,(r[1]+r[3])/2,val(r[4]),r[2]) for r in b if val(r[4]) is not None]
    cols=[x for x,n in cl([n[0] for n in nums]) if n>=10]
    if len(cols)<7: return None
    data=[]
    for cx in cols:
        v=sorted((y,v) for x,y,v,_ in nums if abs(x-cx)<14); data.append((cx,v))
    med=lambda d:st.median(v for _,v in d[1])
    stg=next((d for d in data[:2] if len(d[1])>=8 and all(abs(v-round(v))<1e-9 for _,v in d[1]) and 1<=med(d)<=90 and max(v for _,v in d[1])<=100),None)
    if not stg: return None
    rest=[d for d in data if d is not stg and d[0]>stg[0]]
    rate=[d for d in rest if 30<=med(d)<=140 and sum(1 for _,v in d[1] if v!=int(v))>0.5*len(d[1])]
    press=[d for d in rest if 3000<=med(d)<=14000]
    if len(rate)<2 or len(press)<2: return None
    # bbl column: right after the pressure columns, decimals; gal column = 42 x bbl
    bi=rest.index(press[1])+1
    bbl=rest[bi] if bi<len(rest) and 2000<=med(rest[bi])<=40000 else None
    gal=rest[bi+1] if bbl and bi+1<len(rest) and 40<=med(rest[bi+1])/med(bbl)<=44 else None
    prop=[d for d in rest[(rest.index(gal) if gal else bi)+1:] if med(d)>=50000]
    ys=sorted(y for d in (rate[1],press[1],press[0]) for y,_ in d[1]); rows=[]
    for y in ys:
        if rows and y-rows[-1][-1]<9: rows[-1].append(y)
        else: rows.append([y])
    ry=[sum(r)/len(r) for r in rows]
    kn=[(y,int(n)) for y,n in stg[1]]
    if len(kn)<3: return None
    ds=sorted((y2-y1)/(n2-n1) for (y1,n1),(y2,n2) in zip(kn,kn[1:]) if n2>n1); pitch=ds[len(ds)//2]
    y0,n0=kn[len(kn)//2]
    out=[]
    for y in ry:
        n=n0+round((y-y0)/pitch)
        if n<1 or n>100: continue
        g=lambda d:next((v for yy,v in d[1] if abs(yy-y)<9),None) if d else None
        ps=[g(d) for d in prop]; p=sum(x for x in ps if x) if any(ps) else None
        out.append({"n":n,"maxrate":g(rate[0]),"rate":g(rate[1]),"maxpress":g(press[0]),"press":g(press[1]),"fluid":g(bbl),"prop":p})
    return out
def clean(r):
    for k,(lo,hi) in {"rate":(30,140),"maxrate":(30,140),"press":(2000,14000),"maxpress":(2000,14500),"fluid":(300,40000),"prop":(1000,1500000)}.items():
        v=r.get(k); r[k]=v if v is not None and lo<=v<=hi else None
    return r
def run(api):
    best=[]
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        try: doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json")))
        except Exception: continue
        for i in range(min(len(doc),len(txt))):
            t=txt[i].lower().replace(" ","")
            if "stagevalues" not in t: continue
            im=doc[i].render(scale=2.4).to_pil().convert("RGB")
            for rot in (0,90,270):
                r=page(im.rotate(rot,expand=True) if rot else im)
                if r and len(r)>=8: best.append((i+1,rot,[clean(x) for x in r])); break
    return best
if __name__=="__main__":
    b=run(sys.argv[1]); json.dump(b,open(f"stagevals_{sys.argv[1]}.json","w"))
    for p,rot,rows in b: print(sys.argv[1],"page",p,"rot",rot,"rows",len(rows),[x["n"] for x in rows][:3],"..",rows[0],rows[-1],"sand",sum(x["prop"] or 0 for x in rows))
