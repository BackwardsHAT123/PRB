import sys,re,glob,json,statistics as st
import pypdfium2 as pdfium
from stagecalc import boxes
def num(t):
    t=t.replace(' ','')
    m=re.match(r'[\d.,]+',t)
    if not m: return None
    s=re.sub(r'[^\d]','',m.group(0)); return float(s) if s else None
def rate(t):
    m=re.match(r'\s*(\d{1,3})(?:[.,](\d))?',t); 
    return float(m.group(1)+('.'+m.group(2) if m.group(2) else '')) if m else None
def header(b,W,H):
    """find unit row: boxes LBS/BBLS/PSI/BPM at similar y; return list of (x1,kind)"""
    cand=[(x1,(y0+y1)/2,t) for x0,y0,x1,y1,t in b if re.fullmatch(r'(LBS|[B8]{1,2}LS|BBL|PSI|BPM|GAL|GPT)',t.strip().upper().replace('0','O') if False else t.strip().upper())]
    if len(cand)<5: return None
    ys=sorted(c[1] for c in cand); y=st.median(ys)
    row=[c for c in cand if abs(c[1]-y)<H*.015]
    row.sort(); out=[]
    for x1,_,t in row:
        t=t.upper()
        k='prop' if t=='LBS' else 'bbl' if 'LS' in t or t=='BBL' else 'psi' if t=='PSI' else 'bpm' if t=='BPM' else 'other'
        out.append((x1/W+.014,k))
    return out,y/H
def read_page(im):
    W,H=im.size; b=boxes(im); h=header(b,W,H)
    if not h: return None
    cols,hy=h
    kinds={}
    for x,k in cols: kinds.setdefault(k,[]).append(x)
    if len(kinds.get('psi',[]))<2 or len(kinds.get('bpm',[]))<2 or not kinds.get('bbl'): return None
    pa,pm=sorted(kinds['psi'])[:2]; ra,rm=sorted(kinds['bpm'])[:2]
    # anchors
    anch=[]
    for x0,y0,x1,y1,t in b:
        yc=(y0+y1)/2
        if yc/H<=hy+.01: continue
        f=x1/W
        if any(abs(f-c)<.015 for c in (pa,pm)):
            v=num(t)
            if v and 2000<=v<=15000 or v and 2000<=v/10<=15000: anch.append(yc)
    anch.sort(); rows=[]
    for y in anch:
        if rows and y-rows[-1][-1]<H*.006: rows[-1].append(y)
        else: rows.append([y])
    ys=[st.mean(r) for r in rows]
    if len(ys)<5: return None
    pitch=st.median([b-a for a,b in zip(ys,ys[1:])])
    data=[dict(y=y,box=[]) for y in ys]
    for x0,y0,x1,y1,t in b:
        yc=(y0+y1)/2
        if yc/H<=hy+.01: continue
        r=min(data,key=lambda r:abs(r['y']-yc))
        if abs(r['y']-yc)<pitch*.62: r['box'].append((x1/W,t))
    out=[]
    for r in data:
        def at(x,fn,tol=.02):
            for f,t in sorted(r['box'],key=lambda q:abs(q[0]-x)):
                if abs(f-x)<tol:
                    v=fn(t)
                    if v is not None: return v
        lab=' '.join(t for f,t in r['box'] if f<.2)
        if re.search(r'Min|Max|Aver|Total',' '.join(t for f,t in r['box'])): continue
        stg=None
        for f,t in r['box']:
            if f<min(c[0] for c in cols)-.05 and re.fullmatch(r'\d{1,3}',t.strip()): stg=int(t)
        prop=[at(x,num) for x in kinds.get('prop',[])]
        bbl=[at(x,num) for x in sorted(kinds['bbl'])]
        out.append(dict(stg=stg,press=at(pa,num),maxp=at(pm,num),rate=at(ra,rate),maxr=at(rm,rate),prop=sum(p for p in prop if p) if any(prop) else None,bbl=bbl))
    return out
def read(api,scale=3.0):
    d=pdfium.PdfDocument(glob.glob(f"wells/{api}/f3_*.pdf")[0]); res=[]
    for pi in range(len(d)):
        base=d[pi].render(scale=scale).to_pil().convert("RGB")
        for rot in (90,-90,0):
            r=read_page(base.rotate(rot,expand=True) if rot else base)
            if r and len(r)>=5: res.append((pi+1,rot,r)); break
    return res
def tidy(res):
    rows=[];prev=0
    for pg,rot,r in res:
        for x in r:
            n=x['stg'] if x['stg'] and prev<x['stg']<=prev+3 else prev+1
            prev=n
            p=x['press'];m=x['maxp']
            fix=lambda v:(v if v and 2000<=v<=15000 else (v/10 if v and 2000<=v/10<=15000 else None))
            p=fix(p);m=fix(m)
            if p and m and p>m: m=None
            bb=[v for v in x['bbl'] if v]
            rows.append(dict(n=n,rate=x['rate'] if x['rate'] and 10<x['rate']<150 else None,press=round(p) if p else None,maxpress=round(m) if m else None,fluid=round(bb[0]) if bb and 500<bb[0]<40000 else None,prop=round(x['prop']) if x['prop'] and 20000<x['prop']<2000000 else None))
    return rows
if __name__=="__main__":
    api=sys.argv[1]; res=read(api); rows=tidy(res); json.dump(rows,open(f"bj_{api}.json","w"))
    print(api,[(p,rot,len(r)) for p,rot,r in res],len(rows),sum(1 for r in rows if r['press']),sum(1 for r in rows if r['prop']))
    if len(sys.argv)>2:
        for r in rows: print(r)
