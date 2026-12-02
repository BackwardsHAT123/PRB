"""build_prod.py -> production.html: monthly production comparison charts (cumulative oil/ft, water cut vs cumulative liquid, cumulative water/ft, WOR) for chosen operators' Niobrara wells."""
import json,re,sys
import os
HERE=os.path.dirname(os.path.abspath(__file__))
R=(sys.argv[1].rstrip("/")+"/") if len(sys.argv)>1 else os.path.normpath(os.path.join(HERE,"..",".."))+"/"   # repo root (default: two levels up)
OPS=["Ballard Petroleum","WRC Energy"]
W=json.load(open(R+"dashboard/data/wells.json")); P=json.load(open(R+"data/production.json"))
wells=[]
for w in sorted((w for w in W if w["fm"]=="Niobrara" and w["op"] in OPS and w.get("len")),key=lambda x:(OPS.index(x["op"]),x["yr"],x["name"])):
    p=P.get(w["api"])
    if not p or p.get("none"): continue
    k=next((i for i,v in enumerate(p["o"]) if v>0),None)
    if k is None: continue
    o=p["o"][k:]; wa=p["w"][k:]; ga=p["g"][k:]
    while o and o[-1]==0 and wa[-1]==0: o.pop(); wa.pop(); ga.pop()      # trailing months with nothing reported
    y0,m0=int(p["s"][:4]),int(p["s"][5:])-1+k; s0=f"{y0+m0//12}-{m0%12+1:02d}"                 # calendar month of first oil
    wells.append({"api":w["api"],"name":w["name"].strip(),"op":w["op"],"yr":w["yr"],"len":w["len"],"s0":s0,"o":o,"w":wa,"g":ga})
cur=open(R+"completions.html").read()
styles="".join(re.findall(r"<style>.*?</style>",cur,re.S)[:2])
tpl=open(os.path.join(HERE,"template.html")).read()
html=tpl.replace("/*STYLES*/",styles).replace("/*DATA*/",json.dumps({"ops":OPS,"wells":wells},separators=(",",":")))
# the live page has a hand-made header the template lacks: only swap its data line (const D=...)
new = [l for l in html.split("\n") if l.startswith("const D=")]
live = open(R + "production.html").read().split("\n")
ix = [i for i, l in enumerate(live) if l.startswith("const D=")]
assert len(new) == 1 and len(ix) == 1, "expected one const D= line in both pages"
live[ix[0]] = new[0]
open(R + "production.html", "w").write("\n".join(live))
print(len(wells),"wells,",len(html)//1024,"KB")
