"""merge.py operator -> stage_<op>.json {stages:{api:[rows]},src:{api:str},wells:{api:summary}} from reader outputs + Form 3 extract."""
import json,os,sys,re,statistics as st
import os
op=sys.argv[1]; slug=op.replace(" ","_")+os.environ.get("TAG","")
ex={x['api']:x for x in json.load(open(f'extract_{slug}.json'))}
def norm(r):
    o={}
    def put(k,v,lo,hi,scale=None):
        if v is None: return
        for s in ((1,1000,0.1,0.01,10,100) if scale else (1,)):
            x=v*s
            if lo<=x<=hi: o[k]=round(x,3) if hi<10 else round(x,1) if hi<200 else round(x); return
    put('isip',r.get('isip'),1000,9500,1); put('press',r.get('press'),3000,13500,1); put('maxpress',r.get('maxpress'),3000,14000,1)
    put('rate',r.get('rate'),30,140,1); put('fg',r.get('fg'),0.5,1.3,1)
    put('fluid',r.get('fluid'),3000,40000); put('prop',r.get('prop'),100000,1500000)
    return o
out={}; src={}
for a,e in ex.items():
    n=e.get('stages')
    for fn,label,lo in ((f'slb_{a}.json',"Schlumberger stage summary",.3),(f'calfrac2_{a}.json',"Calfrac pump schedule",.8),(f'calfrac3_{a}.json',"Calfrac pump schedule (by zone)",.7),(f'bj_{a}.json',"BJ Services stage summary",.8)):      # columnar Schlumberger table / Calfrac step-by-step pump schedule
        if os.path.exists(fn) and os.path.getsize(fn)>5:
            rows=[r for r in json.load(open(fn)) if r['n']>0 and (not n or r['n']<=n)]
            if rows and (not n or len(rows)>=lo*n) and sum(1 for r in rows if r.get('press') or r.get('prop') or r.get('isip'))>=.5*len(rows): out[a]=[dict(n=r['n'],**norm(r)) for r in rows]; src[a]=label; break      # an empty read must fall through to the other readers
    if a in out: continue
    f=f'lib_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        b=json.load(open(f)); p,rot,rows=max(b,key=lambda t:len(t[2]))
        A=any(r.get('fg') is not None for r in rows)
        rows=[r for r in rows if r.get('n',0)>0]
        if n: rows=rows[:n]
        out[a]=[dict(n=r['n'],**norm(r)) for r in rows]; src[a]="Liberty "+("pressure summary" if A else "stage summary"); continue
    f=f'lib3_{a}.json'      # Liberty upright pressure summary read by its header words (AveRate, AvePSI, F_ISIP, F.FG)
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[r for p,rot,rs in json.load(open(f)) for r in rs if r.get('n',0)>0]
        if n: rows=[r for r in rows if r['n']<=n]
        if rows and (not n or len(rows)>=.8*n):
            out[a]=[dict(n=r['n'],**norm(r)) for r in rows]; src[a]="Liberty pressure summary"; continue
    f=f'stagepg_{a}.json'     # Schlumberger job report with one page per stage (As Measured Totals table + labelled lines)
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[r for r in json.load(open(f)) if r.get('n',0)>0]
        if n: rows=[r for r in rows if r['n']<=n]
        if rows and (not n or len(rows)>=.8*n):
            out[a]=[dict(n=r['n'],**norm(r)) for r in rows]; src[a]="Schlumberger stage reports (one page per stage)"; continue
    fp=f'stagepg_{a}.json'      # well run by two vendors: Halliburton stage summary for the early stages, Schlumberger one-page-per-stage reports for the later ones
    hf=[x for x in (f'hal3_{a}.json',f'halw_{a}.json',f'hal2_{a}.json') if os.path.exists(x) and os.path.getsize(x)>5]
    if os.path.exists(fp) and os.path.getsize(fp)>5 and hf:
        sl={r['n']:r for r in json.load(open(fp)) if r.get('n',0)>0}
        hal={int(k2):v for k2,v in json.load(open(hf[0])).items() if int(k2)>0}
        if n and sl and len(sl)<len(hal)+len(sl):
            comb={k2:dict(n=k2,**norm(v)) for k2,v in hal.items() if k2 not in sl}
            comb.update({k2:dict(n=k2,**norm(v)) for k2,v in sl.items()})
            rows=[comb[k2] for k2 in sorted(comb) if k2<=n]; sp=sum(r.get('prop',0) for r in rows); pl=e.get('proppant_lb')
            if rows and (len(rows)==n or (pl and sp and abs(sp/pl-1)<=0.10)) and min(sl)>min(hal,default=0):
                out[a]=rows; src[a]="Halliburton stage summary (early stages) and Schlumberger stage reports (later stages)"; continue
    f=f'stagevals_{a}.json'   # Schlumberger job report 'Section 5: Stage Values' (rate, pressure, clean fluid, proppant per stage)
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[r for p,rot,rs in json.load(open(f)) for r in rs if r.get('n',0)>0]
        if n: rows=[r for r in rows if r['n']<=n]
        if rows and (not n or len(rows)>=.8*n):
            out[a]=[dict(n=r['n'],**norm(r)) for r in rows]; src[a]="Schlumberger stage values"; continue
    f=f'oxysum_{a}.json'    # operator-written 'Frac Summary, by Stage' attachment (fluid, pressure, rate, sand per stage; no ISIP)
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[r for p,rot,rs in json.load(open(f)) for r in rs if r.get('n',0)>0]
        if n: rows=[r for r in rows if r['n']<=n]
        if rows and (not n or len(rows)>=.8*n):
            out[a]=[dict(n=r['n'],**norm(r)) for r in rows]; src[a]="Operator frac summary by stage"; continue
    f=f'lib2_{a}.json'      # Liberty 2025 report: scanned pressure table (rate, ISIP and gradient are charts, so only pressure is read)
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[r for r in json.load(open(f))]
        if n: rows=rows[:n]
        out[a]=[dict(n=r['n'],**norm(dict(press=r.get('press'),maxpress=r.get('maxp')))) for r in rows]; src[a]="Liberty completion report (pressure table; the rate, ISIP and gradient pages are charts)"; continue
    f=f'eog_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        pgs=sorted(json.load(open(f)),key=lambda t:t[0])
        good=[g for g in pgs if g[2] and sum(1 for r in g[2] if r.get('prop'))>=0.5*len(g[2])]      # a pressure-only or chart page is not part of the stage table
        rows=[r for p,rot,rs in (good or pgs) for r in rs]
        rows=[dict(n=i+1,**norm(r)) for i,r in enumerate(rows)]
        for k,tol in (("press",0.35),("maxpress",0.35),("rate",0.3),("maxrate",0.3),("fluid",0.4),("prop",0.25)):      # blank single cells the OCR misread
            vals=[r[k] for r in rows if r.get(k) is not None]
            if len(vals)>=5:
                m=sorted(vals)[len(vals)//2]
                for r in rows:
                    if r.get(k) is not None and abs(r[k]-m)>tol*m: r.pop(k)
        sp=sum(r.get('prop',0) for r in rows); pl=e.get('proppant_lb')
        full=sum(1 for r in rows if r.get('prop'))>=0.7*len(rows) if rows else False      # press and rate may have gaps: blank cells stay blank
        # blurry 2016+ scans come back mostly blank: keep the table only when most rows have proppant and its stage count matches Form 3 or its proppant adds up to the Form 3 total (within 8%)
        if full and ((n and len(rows)==n) or (pl and sp and abs(sp/pl-1)<=0.08)):
            out[a]=rows; src[a]="EOG completion report (operator spreadsheet)"; continue
    f=f'camino_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[r for p,rot,rs in sorted(json.load(open(f)),key=lambda t:t[0]) for r in rs]
        out[a]=[dict(n=i+1,**norm(r)) for i,r in enumerate(rows)]; src[a]="Halliburton stimulation job report"; continue
    f=f'hal2_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        h=json.load(open(f)); out[a]=[dict(n=int(k),**norm(v)) for k,v in sorted(h.items(),key=lambda t:int(t[0])) if int(k)>0]; src[a]="Halliburton stage summary"; continue
    f=f'halw_{a}.json'      # Halliburton 'Well Summary' page (halwell.py): one row per interval, gated like hal3
    if os.path.exists(f) and os.path.getsize(f)>5:
        h=json.load(open(f)); rows=[dict(n=int(k),**norm(v)) for k,v in sorted(h.items(),key=lambda t:int(t[0]))]
        sp=sum(r.get('prop',0) for r in rows); pl=e.get('proppant_lb')
        if (n and len(rows)==n) or (pl and sp and abs(sp/pl-1)<=0.08):
            out[a]=rows; src[a]="Halliburton well summary (per interval)"; continue
    f=f'hal3_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        h=json.load(open(f)); rows=[dict(n=int(k),**norm(v)) for k,v in sorted(h.items(),key=lambda t:int(t[0]))]
        sp=sum(r.get('prop',0) for r in rows); pl=e.get('proppant_lb')
        # OCR of these scans is patchy: keep the table only when its stage count matches Form 3, or its proppant adds up to the Form 3 total (within 8%)
        if (n and len(rows)==n) or (pl and sp and abs(sp/pl-1)<=0.08):
            out[a]=rows; src[a]="Halliburton stage summary spreadsheet"; continue
    f=f'el_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        z=json.load(open(f)); rows=[dict(n=int(k),**norm(dict(press=v.get('press'),maxpress=v.get('maxpress'),fluid=v.get('tclean'),prop=v.get('prop')))) for k,v in sorted(z.items(),key=lambda t:int(t[0]))]
        out[a]=rows; src[a]="Element zone report"; continue
    f=f'ftsi_{a}.json'
    if os.path.exists(f) and os.path.getsize(f)>5:
        rows=[dict(n=i+1,**norm(dict(isip=r['isip'],press=r['avg_stp'],maxpress=r['max_stp'],rate=r['avg_rate'],fg=r['fg']))) for i,r in enumerate(json.load(open(f)))]
        out[a]=rows; src[a]="FTS International treatment report"
for a,r in out.items(): print(a,src[a],len(r),'of',ex[a].get('stages'),{k:sum(1 for x in r if k in x) for k in ('isip','press','rate','fg','fluid','prop')})
json.dump(dict(stages=out,src=src),open(f'stage_{slug}.json','w'))
