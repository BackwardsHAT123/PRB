"""ocrpdf.py in.pdf out.json -> JSON list with one OCR text string per page (reading order)."""
import json,sys
import numpy as np, pypdfium2 as pdfium
from rapidocr_onnxruntime import RapidOCR
import os
ROT={int(a):int(b) for a,b in (x.split(":") for x in os.environ.get("ROT","").split(",") if x)}   # ROT="3:270" turns page 3 270 degrees clockwise before OCR
ocr=RapidOCR(); pages=[]
pdf=pdfium.PdfDocument(sys.argv[1])
for i,pg in enumerate(pdf):
    if i>=30: break          # Form 3 totals sit in the first pages; whole completion packages can run to hundreds
    img=np.array(pg.render(scale=2.5,rotation=ROT.get(i+1,0)).to_pil().convert("RGB"))
    res,_=ocr(img); res=res or []
    rows=sorted(res,key=lambda r:(round(r[0][0][1]/18),r[0][0][0]))
    pages.append("\n".join(r[1] for r in rows))
json.dump(pages,open(sys.argv[2],"w"))
