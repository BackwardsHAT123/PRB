"""lib3.py API -> lib3_<api>.json : Liberty 'Pressure Summary' table (upright, header Stage / AveRate / AvePSI / MaxRate / MaxPSI / F_ISIP / FBHISIP / F.FG).
Columns are found from the header words (x position); each value goes to the nearest header, rows by y."""
import sys,json,glob,re,pypdfium2 as pdfium
from stagecalc import boxes,val
H=(("rate",lambda k:k in("averate","averat","avgrate")),("press",lambda k:k in("avepsi","avgpsi","avepsl","avepst")),("isip",lambda k:k in("f_isip","fisip","f.isip","f-isip")),
   ("fg",lambda k:k in("f.fg","ffg","f_fg")))
def page(im):
    b=boxes(im); W=im.size[0]; hd={}
    for x0,y0,x1,y1,t in b:
        k=t.lower().replace(" ","")
        for key,f in H:
            if f(k): hd[key]=((x0+x1)/2,(y0+y1)/2)
    if len(hd)<3 or "press" not in hd: return None
    hy=max(y for _,y in hd.values())
    comp=[]
    for r in b:
        if abs((r[1]+r[3])/2-hy)<14 and val(r[4]) is None and r[0]>.05*W:
            k=r[4].lower().replace(" ","")
            comp.append(((r[0]+r[2])/2,next((key for key,f in H if f(k)),None)))
    nums=[((r[0]+r[2])/2,(r[1]+r[3])/2,val(r[4])) for r in b if val(r[4]) is not None and (r[1]+r[3])/2>hy+12]
    # stage column: integers left of every header
    xmin=min(x for x,_ in hd.values())
    stg=sorted((y,v) for x,y,v in nums if x<xmin-120 and v==int(v) and 1<=v<=90)
    pts=[]
    for x,y,v in nums:
        cx,ck=min(comp,key=lambda c:abs(c[0]-x))
        if ck and abs(cx-x)<70: pts.append((y,ck,v))
    pts.sort(key=lambda p:p[0]); rows={}; cur=None; gid=0
    for y,ck,v in pts:
        if cur is None or y-cur>11: gid+=1
        cur=y; rows.setdefault(gid,{}).setdefault(ck,[]).append((y,v))
    out=[]
    for ry in sorted(rows):
        r=rows[ry]
        y=sum(yy for l in r.values() for yy,_ in l)/sum(len(l) for l in r.values())
        sn=[v for yy,v in stg if abs(yy-y)<10]
        d={"n":len(out)+1,"_y":y}
        for key in hd: d[key]=r[key][0][1] if key in r else None
        if d["press"] is not None or d["isip"] is not None: out.append(d)
    if len(out)>=2:
        ys=[o.pop("_y") for o in out]; df=sorted(b-a for a,b in zip(ys,ys[1:]) if b-a<70); pitch=df[len(df)//2] if df else None
        if pitch and pitch>15:
            for o,y in zip(out,ys): o["n"]=1+round((y-ys[0])/pitch)
    return out
def clean(r):
    for k,(lo,hi) in {"isip":(800,9500),"press":(2000,13500),"rate":(30,140),"fg":(0.5,1.3)}.items():
        v=r.get(k)
        if v is not None and k in("isip","press") and v<100: v=v*1000 if round(v*1000)==v*1000 else v
        r[k]=v if v is not None and lo<=v<=hi else None
    return r
def run(api):
    best=[]
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        try: doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json")))
        except Exception: continue
        for i in range(min(len(doc),len(txt))):
            t=txt[i].lower().replace(" ","")
            if not any(k in t for k in ("avepsi","averate","f_isip","f.fg")): continue
            im=doc[i].render(scale=2.4).to_pil().convert("RGB")
            for rot in (0,90,270):
                r=page(im.rotate(rot,expand=True) if rot else im)
                if r and len(r)>=8:
                    r=[clean(x) for x in r]
                    if sum(1 for x in r if x["press"]) >=8:
                        off=max((x["n"] for _,_,rr in best for x in rr),default=0)
                        for x in r: x["n"]+=off
                        best.append((i+1,rot,r)); break
    return best
if __name__=="__main__":
    b=run(sys.argv[1]); json.dump(b,open(f"lib3_{sys.argv[1]}.json","w"))
    for p,rot,rows in b: print(sys.argv[1],"page",p,"rot",rot,"rows",len(rows),[x["n"] for x in rows][:40],rows[:2])
