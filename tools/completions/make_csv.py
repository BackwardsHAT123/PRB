"""make_csv.py page.html out_completions.csv out_stage.csv -> rebuilds both CSVs from the data embedded in the completions page (D = wells + per-stage rows)."""
import re,json,csv,sys
page,out1,out2=sys.argv[1:4]
D=json.loads(re.search(r"const D=(\{.*?\});\nconst (W|ALL)=",open(page).read(),re.S).group(1))
H=["operator","well","api","formation","county","township_range","year_first_production","set","lateral_ft","effective_lateral_ft","stages","stage_length_ft","stage_length_basis","sand_lb","sand_lb_per_ft","sand_sizes","fluid_bbl","vendor","fluid_system","avg_rate_bpm","avg_wh_psi","max_wh_psi","frac_gradient","isip_psi","oil_first_12m_bbl","oil_first_12m_bbl_per_1000ft","values_basis"]
BASIS={"calc":"calculated (deepest minus shallowest perf, divided by stages)"}
def f(v): return "" if v is None else v
def row(w):
    sl=w.get("slen_src","")
    return [w["op"],w["name"],w["api"].replace("-",""),w.get("fm"),w.get("cty"),w.get("twp"),f(w.get("yr")),"more than top 5" if w.get("grp")=="more" else "top 5 by 12-month oil",
        f(w.get("len")),f(w.get("eff")),f(w.get("stages")),f(w.get("slen")),BASIS.get(sl,sl),f(w.get("sand")),round(w["sand"]/w["len"]) if w.get("sand") and w.get("len") else "",
        w.get("sizes") or "",f(w.get("fluid_bbl")),w.get("vendor") or "",w.get("ftype") or "",f(w.get("rate")),f(w.get("press")),f(w.get("maxpress")),f(w.get("fg")),f(w.get("isip")),
        f(w.get("o12")),f(w.get("oil1k")),w.get("basis") or ""]
if __name__=="__main__":
    ws=D["wells"]; key=lambda w:(w["op"].lower(),)
    with open(out1,"w",newline="") as fh:
        c=csv.writer(fh); c.writerow(H)
        for w in sorted(ws,key=lambda w:SORT(w)) if False else ws: c.writerow(row(w))
