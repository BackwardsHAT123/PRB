#!/usr/bin/env python3
"""Rolling completion details (GitHub Action .github/workflows/completions-chunk.yml).

Each run takes the next few completed or producing horizontal wells that are not on completions.html, downloads their
state completion records, reads them (Form 3 and vendor reports, OCR) and adds them to the page and both CSVs.
Order: completed this year or last first (newest first), then outward from T42N R72W.

    python3 tools/completions_job.py [N]        do the next N wells (default 20)
    python3 tools/completions_job.py --list [N] show the next N wells and the queue size (no site requests)

Progress is tools/completions/completions_auto.json. A well with nothing filed ("none"), or without sand totals
or a readable Form 3 yet ("partial", shown on the page), is tried again after 90 days.
"""
import csv, datetime, glob, importlib.util, json, math, os, re, shutil, subprocess, sys, tempfile, time

R = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(R, "tools"))
import wellsio
import survey_job

TOOLS = os.path.join(R, "tools", "completions")
PAGE = os.path.join(R, "completions.html")
STATE = os.path.join(TOOLS, "completions_auto.json")
CSV_WELLS = os.path.join(R, "data", "completions", "PRB_niobrara_completions.csv")
CSV_STAGES = os.path.join(R, "data", "completions", "PRB_niobrara_stage_level.csv")
BASE = "https://pipeline.wyo.gov/"
CONTROL = "949294"          # Ariel Fed 3571-1301 3NH: its Treatments page always lists a frac
GAP = 8                     # seconds after every state request
BUDGET_S = 240 * 60         # stop starting new wells after this
PAGE_RE = re.compile(r"const D=(\{.*?\});\nconst (?:W|ALL)=", re.S)


class Blocked(Exception):
    pass


def log(m):
    print(datetime.datetime.now().strftime("%H:%M:%S"), m, flush=True)


def load_json(path, default=None):
    return json.load(open(path)) if os.path.exists(path) else default


def read_page():
    s = open(PAGE).read()
    m = PAGE_RE.search(s)
    return s, m, json.loads(m.group(1))


def write_page(s, m, D):
    data = json.dumps(D, separators=(",", ":")).replace("</", "<\\/")
    open(PAGE, "w").write(s[:m.start(1)] + data + s[m.end(1):])


def map_wells():
    s = wellsio.read_index(os.path.join(R, "index.html"))
    i = s.index("const D=") + 8
    return json.loads(s[i:s.index(";\nconst GRID", i)])


def record(w, dash):
    """The fields the readers need for one well."""
    if w["a"] in dash:
        return {k: dash[w["a"]].get(k) for k in ("api", "name", "op", "fm", "cty", "twp", "yr", "len", "o12")}
    ln = w.get("ln") or []
    feet = sum(survey_job.meters(a, b) for a, b in zip(ln, ln[1:])) / 0.3048
    cd = w.get("cd") or ""
    return {"api": w["a"], "name": w.get("n"), "op": w.get("oc") or w.get("o") or "Unknown", "fm": w.get("f"), "cty": w.get("cty"),
            "twp": (w.get("sec") or "-").split("-", 1)[-1], "yr": int(cd[-4:]) if cd[-4:].isdigit() else None,
            "len": round(feet) or None, "o12": None}


def queue():
    wells = map_wells()
    dash = {x["api"]: x for x in load_json(os.path.join(R, "dashboard", "data", "wells.json"), [])}
    on_page = {x["api"] for x in read_page()[2]["wells"]}
    state = load_json(STATE, {})
    old = (datetime.date.today() - datetime.timedelta(days=90)).isoformat()
    centre = [w["shl"] for w in wells if survey_job.township(w) == survey_job.CENTER]
    cx, cy = (sum(p[k] for p in centre) / len(centre) for k in (0, 1))
    q = []
    for w in wells:
        a = w["a"]
        if w.get("pr") or not (w.get("cd") or w.get("hp")):
            continue
        st = state.get(a)
        if st:
            if st["status"] == "added" or (st["status"] in ("none", "partial") and st["when"] >= old):
                continue
        elif a in on_page:
            continue
        rec = record(w, dash)
        try:
            done = datetime.datetime.strptime(w.get("cd") or "", "%m/%d/%Y").date()
        except ValueError:
            done = None
        year = done.year if done else rec["yr"] or 0
        t = survey_job.township(w) or (99, 99)
        ring = max(abs(t[0] - survey_job.CENTER[0]), abs(t[1] - survey_job.CENTER[1]))
        dist = math.hypot((w["shl"][0] - cx) * math.cos(math.radians(cy)), w["shl"][1] - cy)
        recent = year >= datetime.date.today().year - 1
        key = (1 if st else 0, 0, -(done.toordinal() if done else 0), dist) if recent else (1 if st else 0, 1, ring, dist)
        q.append((key, a, rec))
    q.sort(key=lambda x: x[:2])
    return [x[2] for x in q]


def get(url, out):
    for t in range(3):
        p = subprocess.run(["curl", "-sL", "-m", "180", "-A", "Mozilla/5.0", "-o", out, "-w", "%{http_code} %{size_download}", url],
                           capture_output=True, text=True)
        code, size = (p.stdout.split() + ["0", "0"])[:2]
        time.sleep(GAP)
        if code == "200" and int(float(size)) > 200:
            return True
        time.sleep(10 * (t + 1))
    if os.path.exists(out):
        os.remove(out)
    return False


def site_up(tmp):
    for attempt in range(3):
        if attempt:
            time.sleep(60)
        if get(BASE + f"wyotret.cfm?nAPI={CONTROL}", tmp) and re.search(r"frac", open(tmp, errors="replace").read(), re.I):
            return True
        log("control page did not come back with its frac table")
    return False


def fetch(rec, work):
    """Treatments page, Completion (Form 3) page and its PDFs into work/wells/<api>/. Returns the number of PDFs got."""
    a = rec["api"]
    n = str(int(a.split("-")[1])) + a.split("-")[2]
    d = os.path.join(work, "wells", a)
    os.makedirs(d, exist_ok=True)
    for page, url in (("tret", f"wyotret.cfm?nAPI={n}"), ("comp", f"wyocomp.cfm?nAPI={n}")):
        if not get(BASE + url, os.path.join(d, page + ".html")):
            raise Blocked(f"no {page} page")
    docs = sorted(set(re.findall(r"whatupcomps\.cfm\?nautonum=(\d+)", open(os.path.join(d, "comp.html"), errors="replace").read())))
    for nn in docs:
        pdf = os.path.join(d, f"f3_{nn}.pdf")
        if get(BASE + f"whatups/whatupcomps.cfm?nautonum={nn}", pdf) and open(pdf, "rb").read(4) != b"%PDF":
            os.remove(pdf)                      # the state's error page: that filing is not available
    open(os.path.join(d, "done"), "w").write("ok")
    return len(glob.glob(os.path.join(d, "f3_*.pdf")))


def run(work, script, *args, timeout=1500):
    env = dict(os.environ, LIST="nio_rest.json", TAG="auto")
    try:
        p = subprocess.run([sys.executable, script, *args], cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        log(f"  {script}: timed out")
        return False
    if p.returncode:
        log(f"  {script}: failed: {p.stderr.strip()[-200:]}")
    return p.returncode == 0


def read_well(rec, work):
    """OCR and vendor readers on the downloaded files -> (well record for the page, stage rows, source)."""
    a = rec["api"]
    d = os.path.join(work, "wells", a)
    json.dump([rec], open(os.path.join(work, "nio_rest.json"), "w"))
    for pdf in sorted(glob.glob(d + "/f3_*.pdf")):
        run(work, "ocrpdf.py", pdf, pdf[:-4] + ".json")
    txt = " ".join(" ".join(json.load(open(p))) for p in glob.glob(d + "/f3_*.json")).lower().replace(" ", "")
    has = lambda *w: any(x in txt for x in w)
    rules = [("lib", has("liberty", "pressuresummary")), ("lib2", has("avepsi")), ("lib3", has("avepsi", "f_isip")),
             ("oxysum", "bystage" in txt and "avgpressure" in txt), ("element", has("element", "zonereport")),
             ("hal2", has("halliburton", "stagesummary")), ("hal3", has("halliburton", "stagesummary")),
             ("halwell", "halliburton" in txt and "ummary" in txt and "proppant" in txt), ("ftsi", has("fts", "treatmentreport")),
             ("eog", has("additivesamounts") or (rec["op"] == "EOG" and bool(txt))), ("camino", has("stimulationjobreport")),
             ("calfrac", has("calfrac", "fracturingzone")), ("calfrac2", has("calfrac")), ("calfrac3", has("calfrac")),
             ("bj", has("bjservices")), ("slb", has("schlumberger")), ("stagepg", has("schlumberger")),
             ("stagevals", has("schlumberger")), ("eogtot", rec["op"] == "EOG" and bool(txt))]
    start = time.time()
    for name, wanted in rules:
        if wanted and time.time() - start < 3600:
            run(work, name + ".py", a)
    if not run(work, "build_rest.py", ""):
        raise RuntimeError("could not assemble the well")
    built = json.load(open(os.path.join(work, "rest_auto.json")))
    return built["wells"][0], built["stages"].get(a, []), built["src"].get(a, "")


def tidy(w):
    """Vendor name only, and the state's producing-interval lateral where it is believable (same rules as assemble.py)."""
    v = re.sub(r"\s*\(.*?\)", "", w.get("vendor") or "").strip()
    for k, n in (("liberty", "Liberty"), ("pressure summary", "Liberty"), ("per-stage final isip", "Liberty"), ("element", "Element"),
                 ("halliburton and", "Halliburton and Schlumberger"), ("halliburton", "Halliburton"), ("calfrac", "Calfrac"),
                 ("fts", "FTS International"), ("baker", "Baker Hughes"), ("schlumberger", "Schlumberger")):
        if v.lower().startswith(k):
            v = n
            break
    w["vendor"] = v
    w["fm"] = w.get("fm") or "Unknown"
    base = w.get("len")
    if base:
        w["len_path"] = base
        rows = [(x, y) for x, y in load_json(os.path.join(R, "data", "lateral_state.json"), {}).get(w["api"], []) if y > x]
        span = max(y for x, y in rows) - min(x for x, y in rows) if rows else 0
        if not (3000 <= span <= 20000 and 0.55 * base <= span <= 1.1 * base):
            span = 0
        override = load_json(os.path.join(R, "data", "lateral_override.json"), {}).get(w["api"], {}).get("len")
        w["len"] = override or round(span) or base
        if w.get("o12"):
            w["oil1k"] = round(w["o12"] / w["len"] * 1000)
    return w


def add(w, stages, src):
    s, m, D = read_page()
    D["wells"] = [x for x in D["wells"] if x["api"] != w["api"]] + [w]
    D["stages"].pop(w["api"], None)
    D["src"].pop(w["api"], None)
    if stages:
        D["stages"][w["api"]], D["src"][w["api"]] = stages, src
    write_page(s, m, D)
    rows = list(csv.reader(open(CSV_STAGES, newline="")))
    short = w["api"].replace("-", "")
    keep = [r for r in rows if r[2] != short]
    keep += [[w["op"], w["name"], short, src] + [x.get(k, "") for k in ("n", "isip", "press", "maxpress", "rate", "fg", "fluid", "prop")]
             for x in stages]
    with open(CSV_STAGES, "w", newline="") as f:
        csv.writer(f).writerows(keep)


def sync_csv(added, oiled):
    """Well-level CSV: replace only the rows of wells just read, and only the oil columns where oil changed. (Rebuilding
    the whole file would reorder it and drop values corrected in the CSV alone.)"""
    with tempfile.TemporaryDirectory() as t:
        new = os.path.join(t, "w.csv")
        subprocess.run([sys.executable, os.path.join(TOOLS, "make_csv.py"), PAGE, new, os.devnull], check=True)
        new = list(csv.reader(open(new, newline="")))
    rows = list(csv.reader(open(CSV_WELLS, newline="")))
    head = rows[0]
    key, oil = head.index("api"), [head.index("oil_first_12m_bbl"), head.index("oil_first_12m_bbl_per_1000ft")]
    fresh = {r[key]: r for r in new[1:]}
    have = {r[key]: r for r in rows[1:]}
    for a in (x.replace("-", "") for x in added):
        if a in have:
            have[a][:] = fresh[a]
        else:
            rows.append(fresh[a])
    for a in (x.replace("-", "") for x in oiled):
        if a in have and a in fresh:
            for i in oil:
                have[a][i] = fresh[a][i]
    with open(CSV_WELLS, "w", newline="") as f:
        csv.writer(f).writerows(rows)


def refresh_oil():
    """First-12-month oil on the page follows the dashboard table as production comes in (no state requests)."""
    dash = {x["api"]: x for x in load_json(os.path.join(R, "dashboard", "data", "wells.json"), [])}
    s, m, D = read_page()
    changed = []
    for w in D["wells"]:
        o12 = dash.get(w["api"], {}).get("o12")
        if o12 and o12 != w.get("o12"):
            w["o12"] = o12
            if w.get("len"):
                w["oil1k"] = round(o12 / w["len"] * 1000)
            changed.append(w["api"])
    if changed:
        write_page(s, m, D)
    log(f"first-12-month oil updated for {len(changed)} wells on the page")
    return changed


def first_30_days(p):
    """Oil in the first 30 producing days, from monthly data: months from first oil until 30 producing days, scaled to 30."""
    if not p or p.get("none"):
        return None
    o, d = p["o"], p.get("d") or []
    k = next((j for j, v in enumerate(o) if v and v > 0), None)
    if k is None:
        return None
    oil = days = 0
    for j in range(k, min(k + 4, len(o))):
        if j >= len(d) or d[j] is None:
            return None
        oil, days = oil + (o[j] or 0), days + d[j]
        if days >= 30:
            return round(oil * 30 / days)
    return None


def first_3_months_boe(p):
    """Oil + gas/6 over the first 3 months from first oil (4 when the first month had under 10 producing days, as on the dashboard)."""
    if not p or p.get("none"):
        return None
    o, g, d = p["o"], p["g"], p.get("d") or []
    k = next((j for j, v in enumerate(o) if v and v > 0), None)
    if k is None:
        return None
    n = 4 if k < len(d) and d[k] is not None and d[k] < 10 else 3
    if len(o) - k < n:
        return None
    return round(sum(v or 0 for v in o[k:k + n]) + sum(v or 0 for v in g[k:k + n]) / 6)


def refresh_chart_fields():
    """For the by-year charts: cy = year of the state completion date (the map's cd; yr on the page is the first-oil year),
    o30 = oil in the first 30 producing days,
    b3 = BOE in the first 3 months (no state requests)."""
    cd = {w["a"]: w.get("cd") or "" for w in map_wells()}
    prod = load_json(os.path.join(R, "data", "production.json"), {})
    s, m, D = read_page()
    changed = 0
    for w in D["wells"]:
        y = cd.get(w["api"], "")[-4:]
        new = {"cy": int(y) if y.isdigit() else w.get("cy"), "o30": first_30_days(prod.get(w["api"])) or w.get("o30"),
               "b3": first_3_months_boe(prod.get(w["api"])) or w.get("b3")}
        new = {k: v for k, v in new.items() if v and w.get(k) != v}
        if new:
            w.update(new)
            changed += 1
    if changed:
        write_page(s, m, D)
    log(f"chart fields updated for {changed} wells on the page")


def process(n, added):
    todo = queue()
    log(f"{len(todo)} wells in the queue; doing up to {n}")
    if not todo:
        return True
    state = load_json(STATE, {})
    root = tempfile.mkdtemp()
    if not site_up(os.path.join(root, "ctl.html")):
        log("BLOCKED: the state site did not answer for the control well; nothing read")
        return False
    start, ok = time.time(), True
    for k, rec in enumerate(todo[:n], 1):
        if time.time() - start > BUDGET_S:
            log("time budget used; the rest waits for the next run")
            break
        work = os.path.join(root, str(k))
        shutil.copytree(TOOLS, work, ignore=shutil.ignore_patterns("*.json", "__pycache__"))
        a, today = rec["api"], str(datetime.date.today())
        try:
            docs = fetch(rec, work)
            w, stages, src = read_well(rec, work)
            if w.get("sand") or w.get("fluid_bbl") or w.get("stages"):
                add(tidy(w), stages, src)
                added.append(a)
                status = "added" if docs and w.get("sand") else "partial"
            else:
                status = "none"
            state[a] = {"when": today, "status": status, "docs": docs, "stage_rows": len(stages)}
            log(f"{k}/{min(n, len(todo))} {a} {rec['name']}: {status}, {docs} documents, {len(stages)} stage rows {src}")
        except Blocked as e:
            log(f"BLOCKED at {a} ({e}); stopping this run")
            ok = False
            break
        except Exception as e:
            state[a] = {"when": today, "status": "error", "error": str(e)[:200]}
            log(f"{k}/{min(n, len(todo))} {a} {rec['name']}: error {e}")
        finally:
            json.dump(state, open(STATE, "w"), indent=0, sort_keys=True)
            shutil.rmtree(work, ignore_errors=True)
    return ok


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    n = int(args[0]) if args else 20
    if "--list" in sys.argv:
        q = queue()
        for r in q[:n]:
            print(r["api"], r["name"], r["op"], r["twp"], r["yr"])
        print(len(q), "wells in the queue")
        return
    added = []
    ok = process(n, added)
    sync_csv(added, refresh_oil())
    refresh_chart_fields()
    log(f"{len(queue())} wells left in the queue; {len(read_page()[2]['wells'])} on the page")
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
