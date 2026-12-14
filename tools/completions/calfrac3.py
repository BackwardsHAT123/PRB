import sys,re,glob,json,collections,statistics as st
import pypdfium2 as pdfium
from stagecalc import boxes
def num(t):
    m=re.match(r'\s*[\d.,:]+',t)
    if not m: return None
    s=re.sub(r'[^\d]','',m.group(0))
    return float(s) if s else None
def page_rows(im):
    W,H=im.size; b=boxes(im)
    anch=[(( y0+y1)/2,t) for x0,y0,x1,y1,t in b if x1/W<.29 and re.search(r'[A-Za-z]{3,}',t) and re.search(r'PPG|Pad|Flush|Sweep|Pump|Acid|Spear|Slick',t,re.I)]
    anch.sort()
    rows=[]
    for y,t in anch: rows.append(dict(y=y,d=t,c=collections.defaultdict(list),z=None))
    if not rows: return rows
    for x0,y0,x1,y1,t in b:
        yc=(y0+y1)/2; f=x1/W
        r=min(rows,key=lambda r:abs(r['y']-yc))
        if abs(r['y']-yc)>H*.02: continue
        r['c'][round(f,3)].append(t)
        if f<.1 and re.fullmatch(r'\d{1,2}',t.strip()): r['z']=int(t)
    return rows
def fnum(t):
    m=re.match(r'\s*\d+(?:[.,]\d+)?',t)
    return float(m.group(0).replace(',','.')) if m else None
def col(r,lo,hi,fn=num):
    for fx,ts in r['c'].items():
        if lo<=fx<=hi:
            for t in ts:
                v=fn(t)
                if v is not None: return v
def read(api,scale=3.0):
    pdf=glob.glob(f"wells/{api}/f3_*.pdf")[0]
    d=pdfium.PdfDocument(pdf); allrows=[]
    for pi in range(len(d)):
        base=d[pi].render(scale=scale).to_pil().convert("RGB")
        best=None
        for rot in (-90,90,0):
            im=base.rotate(rot,expand=True) if rot else base
            rows=page_rows(im)
            n=sum(1 for r in rows if re.search(r'PPG',r['d'],re.I))
            if best is None or n>best[0]: best=(n,rows)
            if n>=8: break
        if best[0]>=2: allrows+= [ (pi+1,r) for r in best[1]]
    return allrows
def stages(allrows):
    segs=[[]];nums=[1]
    for pg,r in allrows:
        d=r['d']
        if re.match(r'\s*Pump',d,re.I):
            m=re.search(r'Stage\s*(\d{1,2})',d,re.I)
            n=int(m.group(1)) if m else (nums[-1]+1 if nums[-1] else None)
            segs.append([]); nums.append(n); continue
        segs[-1].append(r)
    out={}
    for n,rows in zip(nums,segs):
        if not n or not rows: continue
        ends=sum(1 for r in rows if re.match(r'\s*Flush',r['d'],re.I)); pads=sum(1 for r in rows if re.match(r'\s*Pad',r['d'],re.I))
        if ends>1 or pads>1 or n in out: continue          # merged segment (pump row lost): skip honestly
        s=dict(rate=[],avgp=[],maxp=[],prop=0,bbl=0,n=0,miss=0)
        for r in rows:
            d=r['d']
            rate=col(r,.26,.30,fnum); bbl=col(r,.30,.345,fnum); prop=col(r,.645,.685); mx=col(r,.725,.76); av=col(r,.78,.83)
            s['n']+=1
            if bbl is not None and bbl<20000: s['bbl']+=bbl
            else: s['miss']+=1
            sand=bool(re.search(r'PPG',d,re.I))
            if prop and prop<1500000: s['prop']+=prop
            elif sand: s['miss']+=1
            if sand:
                if rate and 10<rate<150: s['rate'].append(rate)
                if av and 2000<av<15000: s['avgp'].append(av)
                if mx and 2000<mx<15000: s['maxp'].append(mx)
        out[n]=s
    return out
def rows_out(S):
    med=lambda l: round(st.median(l),1) if l else None
    o=[]
    good=[v['prop'] for v in S.values() if v['miss']==0 and v['n']>=6]; mp=st.median(good) if good else 0
    gf=[v['bbl'] for v in S.values() if v['miss']==0 and v['n']>=6]; mf=st.median(gf) if gf else 0
    for k in sorted(S):
        s=S[k]; ok=s['miss']==0 and s['n']>=6 and s['prop']>=.9*mp and s['bbl']>=.9*mf
        o.append(dict(n=k,rate=med(s['rate']),press=round(st.median(s['avgp'])) if s['avgp'] else None,maxpress=max(s['maxp']) if s['maxp'] else None,fluid=round(s['bbl']) if ok else None,prop=round(s['prop']) if ok else None))
    return o
if __name__=="__main__":
    api=sys.argv[1]; S=stages(read(api)); o=rows_out(S)
    json.dump(o,open(f"calfrac3_{api}.json","w"))
    print(api,len(o),sum(1 for r in o if r['prop']))
