"""eogtot.py api -> eogtot_<api>.json: the TOTALS row of EOG's printed per-stage completion table (2016+ layout), for scans too blurry to read stage by stage.
Row is cut along the ruled lines and each cell is read several ways; a value is kept only when its readings agree, and the proppant total must match the Form 3 proppant (from tret.html) within 3%."""
import sys,json,glob,re,collections,numpy as np,pypdfium2 as pdfium
from PIL import Image,ImageOps
from stagecalc import ocr,boxes
import eogcell as E
RNG={"prop":(1e6,9e7),"water":(20000,1.5e6),"slurry":(20000,1.5e6),"press":(3000,13500),"maxpress":(3000,14500),"rate":(30,140),"maxrate":(30,150)}
COLS=["prop","conc","water","slurry","press","maxpress","rate","maxrate"]
def variants(c):
    for k,pad in ((1,0),(1,10),(0.7,10),(1.5,10)):
        I=ImageOps.autocontrast(Image.fromarray(c.astype("uint8")),cutoff=1)
        if pad: I=ImageOps.expand(I,pad,fill=255)
        I=I.convert("RGB")
        if k!=1: I=I.resize((int(I.size[0]*k),int(I.size[1]*k)))
        r,_=ocr(np.array(I),use_det=False,use_cls=False,use_rec=True,text_score=0.0)
        if r: yield re.sub(r"[^\d.,]","",r[0][1]),float(r[0][2])
def num(t):
    t=t.strip(".,")
    if not t: return None
    if re.match(r"^\d{1,3}([.,]\d{3})+$",t): return float(re.sub(r"[.,]","",t))      # thousands comma read as a period
    try: return float(t.replace(",",""))
    except ValueError: return None
def readcell(c,key):
    lo,hi=RNG[key]; votes=collections.Counter()
    for t,conf in variants(c):
        v=num(t)
        if v is not None and lo<=v<=hi: votes[v]+=conf
    if not votes: return None
    v,w=votes.most_common(1)[0]
    if sum(votes.values())-w>=w: return None                              # a rival reading is as strong
    return v if w>=1.0 or (len(votes)==1 and w>=0.55) else None           # two agreeing readings, or one clear reading with no rival (the Form 3 match below vouches for the row)
def page_totals(doc,i):
    g=np.array(doc[i].render(scale=5).to_pil().convert("L")).astype(float); H,W=g.shape; dark=g<200
    hy=E._group([y for y in range(H) if E._longest(dark[y])>W*0.04])
    if len(hy)<20: return None
    sp=np.diff(hy); med=np.median(sp)
    # the table's rule lines: the longest run from the end of hy whose spacing is regular (the totals row is the last gap)
    k=len(hy)-1
    while k>0 and abs(hy[k]-hy[k-1]-med)<0.35*med: k-=1
    top,bot=hy[k],hy[-1]
    if bot-top<15*med: return None
    t0,t1=hy[-2],hy[-1]
    bx=[b for b in boxes(Image.fromarray(g.astype("uint8")).convert("RGB")) if b[4].upper().replace(" ","") in("PROPPANT","PROPPANT.")]
    vx=E._group([x for x in range(W) if E._longest(dark[top:t0,x])>(t0-top)*0.3],gap=4)
    if not bx or len(vx)<9: return None
    px=(bx[0][0]+bx[0][2])/2; li=max((j for j,x in enumerate(vx) if x<px),default=None)
    if li is None or li+8>=len(vx): return None
    xs=vx[li:li+9]; out={}
    for key,(a,b) in zip(COLS,zip(xs,xs[1:])):
        if key=="conc": continue
        if key in ("press","maxpress","rate","maxrate"): continue
        out[key]=readcell(g[t0+3:t1-2,a+3:b-2],key)
    # the four columns after the slurry volume are pressure then rate on some templates and rate then pressure on others: read them freely and sort by size
    q=[]
    for a,b in list(zip(xs,xs[1:]))[4:8]:
        v=None; votes=collections.Counter()
        for tx,conf in variants(g[t0+3:t1-2,a+3:b-2]):
            x=num(tx)
            if x is not None and (30<=x<=150 or 1500<=x<=14500): votes[x]+=conf
        if votes:
            val,w=votes.most_common(1)[0]
            if sum(votes.values())-w<w and (w>=1.0 or (len(votes)==1 and w>=0.55)): v=val
        q.append(v)
    rate=[x for x in q if x is not None and x<=150]; pr=[x for x in q if x is not None and x>=1500]
    first_rate=q[0] is not None and q[0]<=150 or (q[0] is None and q[2] is not None and q[2]>=1500)
    rates=(q[0],q[1]) if first_rate else (q[2],q[3]); prs=(q[2],q[3]) if first_rate else (q[0],q[1])
    out["rate"],out["maxrate"]=rates; out["press"],out["maxpress"]=prs
    for k,lo,hi in (("rate",30,140),("maxrate",30,150),("press",1500,13500),("maxpress",1500,14500)):
        if out[k] is not None and not lo<=out[k]<=hi: out[k]=None
    return out
def tret_vals(api):
    """Largest proppant and fluid cells of the Treatments table (fluid is sometimes typed in gallons)."""
    s=open(f"wells/{api}/tret.html",errors="replace").read(); best=0; fl=0
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>",s,flags=re.S|re.I):
        c=[re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",x)).strip() for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",r,flags=re.S|re.I)]
        if len(c)>=5 and re.match(r"^\d",c[0]) and re.sub(r"\D","",c[4]): best=max(best,int(re.sub(r"\D","",c[4])))
        if len(c)>=5 and re.match(r"^\d",c[0]) and re.sub(r"\D","",c[3]): fl=max(fl,int(re.sub(r"\D","",c[3])))
    return best,fl
def run(api):
    f3,fl=tret_vals(api); res=[]
    for f in sorted(glob.glob(f"wells/{api}/f3_*.pdf")):
        try: doc=pdfium.PdfDocument(f); txt=json.load(open(f.replace(".pdf",".json")))
        except Exception: continue
        for i in range(2,len(doc)):
            t=txt[i].lower().replace(" ","") if i<len(txt) else ""
            if "proppant" not in t or len(t)>6000: continue
            r=page_totals(doc,i)
            if r and (r.get("press") or r.get("rate")): res.append((i+1,r))
    for p,r in res:
        # keep the page whose proppant matches Form 3 (a well can list one filing twice; the sum of all fracs in tret is the check)
        pm=bool(f3 and r.get("prop") and abs(r["prop"]/f3-1)<0.03)
        fm=bool(fl and any(r.get(k) and min(abs(r[k]/fl-1),abs(r[k]*42/fl-1))<0.03 for k in ("water","slurry")))
        if (pm or fm) and (r.get("press") or r.get("rate")): return dict(r,prop=r["prop"] if pm else None,page=p,f3_prop=f3,f3_fluid=fl,match="proppant" if pm else "fluid")
    return None
if __name__=="__main__":
    r=run(sys.argv[1]); print(sys.argv[1],r)
    if r: json.dump(r,open(f"eogtot_{sys.argv[1]}.json","w"))
