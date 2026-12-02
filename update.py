#!/usr/bin/env python3
"""Daily refresh for the Campbell, Converse and Johnson County horizontal wells map.

Pulls wells, tracks and statuses from the WOGCC Data Explorer (GeoServer WFS),
fetches full headers only for new or changed wells, pulls drilling-rig call-ins
from the WOGCC drilling activity report, and rewrites the data blocks in index.html.

    python3 update.py            rebuild index.html
    python3 update.py --push     also commit and push when the data changed
"""
import collections, concurrent.futures as cf, datetime, html, json, math, os, re, subprocess, sys, time
import urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prod
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import wellsio   # wells array lives in data/wells.js; wellsio presents index.html with it inlined

ROOT = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(ROOT, "index.html")
HEADERS = os.path.join(ROOT, "data", "headers.json")
OVERRIDES = os.path.join(ROOT, "data", "overrides.json")
PROPOSED = os.path.join(ROOT, "data", "proposed.json")
PRODUCTION = os.path.join(ROOT, "data", "production.json")
NEWWELLS = os.path.join(ROOT, "data", "new_wells.json")
REVIEW = os.path.join(ROOT, "data", "review_queue.json")
HELD = []                       # state wells that did not make the map this run, with the reason (see write_review_queue)
WFS = "https://dataexplorer.wogcc.wyo.gov/geoserver/wfs"
ED = "https://dataexplorer.wogcc.wyo.gov/ED.aspx?KeyName=PKey&KeyValue={}&KeyType=Integer&DetailXML=WellDetails.xml"
DRILL = "https://pipeline.wyo.gov/drillactivityByCallIn.cfm"
UA = {"User-Agent": "Mozilla/5.0 (campbell-wells-map daily update)"}
MIN_API = "49-005-35840"        # API 49005358400000 and up
# counties on the map: (WellId prefix, first API included, name). Converse: API 49-009-28220 and up is roughly spud 2010 onward.
COUNTIES = [("49-005-", MIN_API, "Campbell"), ("49-009-", "49-009-28220", "Converse"),    # Converse: API 49-009-28220 and up is roughly spud 2010 onward
            ("49-019-", "49-019-29600", "Johnson")]                                       # Johnson: API 49-019-29600 and up is spud 2010 onward
# generous (south, north, west, east) box per county; a surface location outside it is bad coordinates, so the well is held back
COUNTY_BOX = {"Campbell": (43.15, 45.05, -106.45, -104.85), "Converse": (42.65, 43.65, -106.15, -104.8), "Johnson": (43.25, 44.75, -107.1, -105.85)}    # Johnson: API 49-019-29600 and up is spud 2010 onward
RIG_DAYS = 14                   # a rig is "active" if it reported casing work this recently
PERMIT_SUFFIX = {"MH": "Mowry", "NH": "Niobrara", "TH": "Turner", "SH": "Sussex", "PH": "Parkman"}
DROP_FORMATIONS = {"Big George", "Anderson", "Minnelusa", "Teckla"}
FORMATION_MERGE = {"Frontier-Turner": "Turner", "Niobrara-Turner": "Niobrara"}
OUTLIER_M = 1500                # drop track vertices farther than this from the SHL-BHL line

OPERATORS = {
    "ANSCHUTZ EXPLORATION CORPORATION": "Anschutz", "ANSCHUTZ OIL COMPANY LLC": "Anschutz",
    "BALLARD PETROLEUM HOLDINGS LLC": "Ballard Petroleum", "BAYTEX ENERGY USA LLC": "Baytex",
    "BURNETT OIL CO INC": "Burnett Oil", "CAMCO OPERATING LLC": "Camco", "CENERGY RESOURCES LLC": "Cenergy",
    "CENTURY OIL AND GAS LLC": "Century", "CHIPCORE LLC": "Chipcore", "CITATION OIL & GAS CORPORATION": "Citation",
    "CONTANGO RESOURCES LLC": "Contango", "ANADARKO E&P ONSHORE LLC": "Oxy", "KERR-MCGEE OIL & GAS ONSHORE LP": "Oxy",    # Occidental bought both in 2019
    "CONTINENTAL RESOURCES INC": "Continental", "DENBURY ONSHORE LLC": "Denbury",
    "DEVON ENERGY PRODUCTION COMPANY LP": "Devon", "EMEP II OPERATING LLC": "EMEP II", "EOG RESOURCES INC": "EOG",
    "FDL OPERATING LLC": "FDL", "LOIL OIL LLC": "LOIL", "MDS ENERGY DEVELOPMENT LLC": "MDS Energy",
    "NAVIGATION POWDER RIVER LLC": "Navigation Powder River", "PEAK POWDER RIVER RESOURCES LLC": "Peak Powder River",
    "PETRO-HUNT LLC": "Petro-Hunt", "ROCKIES RESOURCES HOLDINGS LLC": "Rockies Resources",
    "SAGE BUTTE PRB OPERATING, LLC": "Sage Butte", "THE TERMO COMPANY": "Termo", "THREE CROWN PETROLEUM LLC": "Three Crown",
    "TITAN EXPLORATION LLC": "Titan", "TRUE OIL LLC": "True Oil", "VALKYRIE OPERATING LLC": "Valkyrie",
    "WAVE PETROLEUM OPERATING LLC": "Wave Petroleum", "WELLSTAR CORPORATION": "Wellstar", "WRC ENERGY LLC": "WRC Energy",
}
RIG_NAMES = {"PRECISION 719": "Precision 719", "PRECISION 720": "Precision 720", "PATTERSON 901": "Patterson 901",
             "NABORS B16": "Nabors B16", "CYCLONE 36": "Cyclone 36 (Anschutz)"}
HEADER_FIELDS = ["API Number", "Well Name and Number", "Operator", "Well Status", "Well Status Date", "Confidential?",
                 "Spud Date", "Completion Date", "Well Class", "Deviation", "County", "Completed Reservoir",
                 "Producing Reservoir", "Field", "Mineral and Surface Ownership", "Depth", "Elevation", "SHL QTR1",
                 "SHL QTR2", "SHL Footage N/S", "SHL Footage E/W", "SHL SEC", "SHL TWP", "SHL RGE",
                 "SHL Latitude (NAD83)", "SHL Longitude (NAD83)", "BHL QTR1", "BHL QTR2", "BHL Footage N/S",
                 "BHL Footage E/W", "BHL SEC", "BHL TWP", "BHL RGE", "BHL Latitude (NAD83)", "BHL Longitude (NAD83)"]


def get(url, data=None, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=UA)
            return urllib.request.urlopen(req, timeout=120).read().decode("utf-8", "replace")
        except Exception as e:
            err = e
            time.sleep(3 * (i + 1))
    if True:   # urllib sometimes gets a truncated read on large downloads; curl does not
        cmd = ["curl", "-sL", "-m", "180", "-A", UA["User-Agent"]] + (["--data-binary", data.decode()] if data else []) + [url]
        out = subprocess.run(cmd, capture_output=True)
        if out.returncode == 0 and out.stdout:
            return out.stdout.decode("utf-8", "replace")
    raise RuntimeError(f"GET failed: {url[:90]} ({err})")


def wfs(layer, cql):
    q = urllib.parse.urlencode({"service": "WFS", "version": "1.1.0", "request": "GetFeature", "typeName": "WY_SHPS:" + layer,
                                "outputFormat": "application/json", "CQL_FILTER": cql})
    return json.loads(get(WFS + "?" + q))["features"]


def operator_short(name):
    if not name:
        return "Unknown"
    if name in OPERATORS:
        return OPERATORS[name]
    base = re.sub(r"[,.]", "", name.upper())
    base = re.sub(r"^THE ", "", base)
    base = re.sub(r"\b(LLC|INC|LP|LTD|CORP|CORPORATION|COMPANY|CO|HOLDINGS|OPERATING|PRODUCTION)\b", "", base)
    return " ".join(w.capitalize() for w in base.split()) or name.title()


def parse_header(text):
    text = re.sub(r"<script.*?</script>", "", text, flags=re.S)
    items = [x.strip() for x in html.unescape(re.sub(r"<[^>]+>", "|", text)).split("|") if x.strip()]
    d = {}
    for label in HEADER_FIELDS:
        if label in items:
            v = items[items.index(label) + 1] if items.index(label) + 1 < len(items) else ""
            d[label] = None if v in HEADER_FIELDS or v.endswith(("Lot / Tract #", "Measured From")) else v
    return d


JUNK_VALUES = {"Well File", "Owner"}   # next row's label, read as the value when a header field is blank


def _val(v):
    return None if v in JUNK_VALUES else v


def fetch_header(pkey):
    return pkey, parse_header(get(ED.format(pkey)))


def meters(a, b):
    return math.hypot((a[0] - b[0]) * 111195 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 111195)


def off_axis(p, a, b):
    k = math.cos(math.radians(a[1])) * 111195
    bx, by = (b[0] - a[0]) * k, (b[1] - a[1]) * 111195
    px, py = (p[0] - a[0]) * k, (p[1] - a[1]) * 111195
    L = bx * bx + by * by or 1e-9
    t = max(0, min(1, (px * bx + py * by) / L))
    return math.hypot(px - t * bx, py - t * by)


def _dp(p, e):
    if len(p) < 3:
        return p
    (x1, y1), (x2, y2) = p[0], p[-1]
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy) or 1e-12
    m, k = 0, 0
    for n in range(1, len(p) - 1):
        d = abs(dy * (p[n][0] - x1) - dx * (p[n][1] - y1)) / L
        if d > m:
            m, k = d, n
    return _dp(p[:k + 1], e)[:-1] + _dp(p[k:], e) if m > e else [p[0], p[-1]]


def rescale_track(line, shl, bhl):
    """Some state tracks have the right shape but are 3.28x too short (feet/meters) measured from the surface
    location. Detect that against the header bottom hole, scale the shape back up and pin both ends."""
    a, b = meters(shl, bhl), meters(shl, line[-1])
    if b < 5 or not 3.2 <= a / b <= 3.4:
        return None
    pts = [line[0]]
    for p in line[1:]:
        if p != pts[-1]:
            pts.append(p)
    pts = _dp(pts, 0.00006)
    S = 1 / 0.3048
    pts = [[shl[0] + (x - shl[0]) * S, shl[1] + (y - shl[1]) * S] for x, y in pts]
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    s0 = [shl[0] - pts[0][0], shl[1] - pts[0][1]]
    s1 = [bhl[0] - pts[-1][0], bhl[1] - pts[-1][1]]
    return [[x + s0[0] * (1 - c / cum[-1]) + s1[0] * c / cum[-1], y + s0[1] * (1 - c / cum[-1]) + s1[1] * c / cum[-1]]
            for (x, y), c in zip(pts, cum)]



def build_wells(log):
    wells, tracks, county = [], {}, {}
    for prefix, first, cname in COUNTIES:
        cql = f"WellId LIKE '{prefix}%' AND WellId >= '{first}' AND Slant='H'"
        cw = wfs("WELL", cql)
        tracks.update({f["properties"]["PKey"]: f for f in wfs("WELLTRACK", cql)})
        county.update({w["properties"]["PKey"]: cname for w in cw})
        wells += cw
        log(f"state layer, {cname}: {len(cw)} horizontal wells")
    log(f"state layer total: {len(wells)} horizontal wells, {len(tracks)} tracks")
    cache = json.load(open(HEADERS)) if os.path.exists(HEADERS) else {}
    # Permit/spud wells whose status has not changed are rechecked every other day (half each day, by PKey parity),
    # so the run fits in the 30-minute limit (Tom, Nov 28 2026). New and status-changed wells are fetched every day.
    day = datetime.date.today().toordinal() % 2
    stale, skipped = [], 0
    for w in wells:
        k, st = w["properties"]["PKey"], w["properties"]["WellStatus"]
        c = cache.get(k)
        if c is None or c.get("Well Status") != st:
            stale.append(k)
        elif c.get("Well Status") in ("Active Permit", "Well Spudded"):
            if int(re.sub(r"\D", "", k) or 0) % 2 == day:
                stale.append(k)
            else:
                skipped += 1
    log(f"headers to fetch: {len(stale)} (new, status changed, or permit/spud due today; {skipped} permit/spud left for tomorrow)")
    with cf.ThreadPoolExecutor(4) as ex:
        for k, d in ex.map(fetch_header, stale):
            if d.get("API Number"):
                cache[k] = d
    json.dump(cache, open(HEADERS, "w"), separators=(",", ":"))
    overrides = json.load(open(OVERRIDES)) if os.path.exists(OVERRIDES) else {}
    out, dropped, fixed = [], 0, []
    for w in wells:
        k = w["properties"]["PKey"]
        d = cache.get(k)
        if not d:
            HELD.append({"a": w["properties"].get("WellId"), "n": w["properties"].get("WellName"), "why": "no header page", "cty": county[k]})
            continue
        form = (d.get("Producing Reservoir") or d.get("Completed Reservoir") or "Unknown").title()
        form = FORMATION_MERGE.get(form, form)
        if form == "Unknown" and (d.get("Well Status") or w["properties"].get("WellStatus")) == "Active Permit":   # permit with no reported formation: well-name suffix (Tom, Nov 5 2026)
            form = PERMIT_SUFFIX.get((d.get("Well Name and Number") or "").strip()[-2:].upper(), form)
        if form in DROP_FORMATIONS:
            dropped += 1
            continue
        try:
            shl = [float(d["SHL Longitude (NAD83)"]), float(d["SHL Latitude (NAD83)"])]
        except (TypeError, ValueError, KeyError):
            shl = w["geometry"]["coordinates"]
        s0, n0, w0, e0 = COUNTY_BOX[county[k]]
        if not (s0 < shl[1] < n0 and w0 < shl[0] < e0):   # outside its county: bad coordinates, hold the well back
            fixed.append(d["API Number"] + " (skipped: surface hole outside " + county[k] + ")")
            HELD.append({"a": d["API Number"], "n": d.get("Well Name and Number"), "o": d.get("Operator"), "why": "surface hole outside " + county[k], "cty": county[k]})
            continue
        try:
            bhl = [float(d["BHL Longitude (NAD83)"]), float(d["BHL Latitude (NAD83)"])]
        except (TypeError, ValueError, KeyError):
            bhl = None
        t = tracks.get(k)
        line = [[x, y] for part in t["geometry"]["coordinates"] for x, y in part] if t else None
        fx = 0
        if line and bhl and len(line) > 2:
            scaled = rescale_track(line, shl, bhl)
            if scaled:
                line, fx = scaled, 4
                fixed.append(d["API Number"] + " (rescaled)")
        if line and bhl and len(line) > 2 and not fx:
            keep = [p for p in line if off_axis(p, shl, bhl) < OUTLIER_M]
            if len(keep) != len(line):
                line, fx = keep, 1
                fixed.append(d["API Number"])
        if line and not bhl:   # no bottom hole to check the state track against: drop vertices no lateral could reach
            keep = [p for p in line if meters(p, shl) < 9000]
            if len(keep) != len(line):
                keep = [p for n, p in enumerate(keep) if n == 0 or p != keep[n - 1]]
                line, fx = (keep, 1) if len(keep) > 2 else (None, 0)
                fixed.append(d["API Number"] + " (no BHL)")
        if not line:
            line = [shl, bhl] if bhl else None
        multi = bool(line and len(line) > 2)
        api = d["API Number"]
        if api in overrides:
            line, fx = overrides[api]["ln"], overrides[api].get("fx", 2)
            multi = len(line) > 2 or fx in (8, 9)      # a surveyed path stays marked as surveyed even when it is straight
            shl = overrides[api].get("shl") or shl        # corrected surface / bottom hole points
            bhl = overrides[api].get("bhl") or bhl
        rec = {"a": api, "n": d.get("Well Name and Number"), "o": d.get("Operator"), "s": d.get("Well Status") or w["properties"].get("WellStatus"),
               "sd": d.get("Spud Date"), "cd": _val(d.get("Completion Date")), "f": d.get("Field"), "r": form,
               "td": d.get("Depth"), "el": _val(d.get("Elevation")),
               "sec": f'{d.get("SHL SEC")}-{d.get("SHL TWP")}-{d.get("SHL RGE")}' if d.get("SHL SEC") else "-",
               "shl": [round(shl[0], 5), round(shl[1], 5)], "bhl": [round(bhl[0], 5), round(bhl[1], 5)] if bhl else None,
               "ln": [[round(x, 5), round(y, 5)] for x, y in line] if line else None, "surv": multi,
               "oc": operator_short(d.get("Operator")), "cty": county[k]}
        if fx:
            rec["fx"] = fx
        if api in overrides and overrides[api].get("note"):
            rec["note"] = overrides[api]["note"]
        out.append(rec)
    if os.path.exists(PROPOSED):   # proposed wells (from operator surveys) that the state has not recorded as wells yet
        have = {r["a"] for r in out}
        added = [p for p in json.load(open(PROPOSED)) if p["a"] not in have]
        out += added
        log(f"{len(added)} proposed wells added from data/proposed.json")
    out.sort(key=lambda r: r["a"])
    log(f"{len(out)} wells on map ({dropped} dropped by formation); tracks auto-cleaned: {fixed or 'none'}")
    return out


def write_review_queue(log):
    """Wells the state lists as horizontal that are NOT on the map for a reason worth a look (no header, bad coordinates).
    Wells dropped by formation are expected and not listed. `first_seen` is kept so you can see how long each has waited."""
    old = {r["a"]: r for r in (json.load(open(REVIEW))["wells"] if os.path.exists(REVIEW) else [])}
    today = datetime.date.today().isoformat()
    prop = {p["a"] for p in json.load(open(PROPOSED))} if os.path.exists(PROPOSED) else set()   # already placed by hand from an APD plat
    rows = [dict(h, first_seen=old.get(h["a"], {}).get("first_seen", today)) for h in HELD if h.get("a") and h["a"] not in prop]
    rows.sort(key=lambda r: r["a"])
    json.dump({"updated": today, "wells": rows}, open(REVIEW, "w"), indent=0)
    new = [r["a"] for r in rows if r["first_seen"] == today]
    log(f"review queue: {len(rows)} wells held back ({len(new)} new today){': ' + ', '.join(new[:8]) if new else ''}")


def rig_records(log, days=100):
    """Drilling-rig call-in records for the last `days` days: [(county, record)], record[0] is the API, [1] the call-in date, [2] the rig."""
    today = datetime.date.today()
    start = today - datetime.timedelta(days=days)
    body = urllib.parse.urlencode({"bmon": start.month, "bday": start.day, "byear": start.year,
                                   "emon": today.month, "eday": today.day, "eyear": today.year,
                                   "SubmitClassDate": "GoFind"}).encode()
    page = re.sub(r"<script.*?</script>|<style.*?</style>", "", get(DRILL, data=body), flags=re.S)
    rows = [[html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, flags=re.S)]
            for r in re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.S)]
    recs = []        # (county, call-in record); a county's records sit in the row after the row that holds its name
    for cname in (c[2] for c in COUNTIES):
        pos = [n for n, r in enumerate(rows) if f"{cname} County" in r]
        if not pos:
            log(f"rig report: no {cname} County section")
            continue
        cells = rows[pos[0] + 1]
        rec = cells[cells.index("Well Class") + 1:] if "Well Class" in cells else cells
        idx = [n for n, x in enumerate(rec) if re.fullmatch(r"49-\d{3}-\d{5}", x)]
        recs += [(cname, rec[a:b][:13]) for a, b in zip(idx, idx[1:] + [len(rec)]) if len(rec[a:b]) >= 13]
    return recs


def build_rigs(wells, log, recs=None):
    today = datetime.date.today()
    recs = rig_records(log, 100) if recs is None else recs

    def norm(r):
        r = r.upper().replace("ANSCHUTZ / ", "").replace("ANSCHUTZ/", "").replace("OXY / ", "")
        r = re.sub(r"^PD ?(\d+).*", r"PRECISION \1", r)
        return re.sub(r"^PRECISION (\d+)ST$", r"PRECISION \1", r)

    byrig = collections.defaultdict(list)
    for cname, r in recs:
        byrig[norm(r[2])].append((datetime.datetime.strptime(r[1], "%m/%d/%Y").date(), r, cname))
    byapi = {w["a"]: w for w in wells}
    rigs = []
    for rig, l in byrig.items():
        l.sort(key=lambda x: x[0])
        d, r, cname = l[-1]
        age = (today - d).days
        if age > RIG_DAYS:
            continue
        loc = byapi[r[0]]["shl"] if r[0] in byapi else None
        if not loc:  # well isn't one of the horizontals on the map: look it up in the state well layer
            f = wfs("WELL", f"WellId='{r[0]}'")
            loc = [round(f[0]["geometry"]["coordinates"][0], 5), round(f[0]["geometry"]["coordinates"][1], 5)] if f else None
        if not loc:
            log(f"rig {rig}: no location for {r[0]}")
            continue
        pad = sorted({x[1][5] for x in l if x[2] == cname and x[1][8:11] == r[8:11] and (today - x[0]).days <= 30})
        rigs.append({"rig": RIG_NAMES.get(rig, rig.title()), "last": str(d), "age": age, "work": r[4], "well": r[5],
                     "api": r[0], "cty": cname, "sec": f"{r[8]}-{r[9]}N-{r[10]}W", "loc": loc, "wells": pad})
    rigs.sort(key=lambda r: r["age"])
    log(f"{len(recs)} call-in records; active rigs: {[(r['rig'], r['age']) for r in rigs]}")
    return rigs


PAD_M = 120      # wells this close to a well a rig called in on share its pad (the rig was over their surface location)
RIG_HIST_DAYS = 100


def annotate_rigs(wells, recs, log):
    """rg: date a rig last reported on the pad of each well (within RIG_HIST_DAYS); hp: 1 if oil production has been reported."""
    today = datetime.date.today()
    byapi = {w["a"]: w for w in wells}
    locs = {}                                   # api -> (location, latest call-in date)
    for cname, r in recs:
        d = datetime.datetime.strptime(r[1], "%m/%d/%Y").date()
        if (today - d).days > RIG_HIST_DAYS:
            continue
        loc = byapi[r[0]]["shl"] if r[0] in byapi and byapi[r[0]].get("shl") else None
        if r[0] not in locs or d > locs[r[0]][1]:
            locs[r[0]] = (loc, d)
    for api, (loc, d) in list(locs.items()):
        if loc is None:                          # not a horizontal on the map: look the surface location up in the state well layer
            try:
                f = wfs("WELL", f"WellId='{api}'")
                loc = [f[0]["geometry"]["coordinates"][0], f[0]["geometry"]["coordinates"][1]] if f else None
            except Exception:
                loc = None
            locs[api] = (loc, d)
    for w in wells:
        w.pop("rg", None)
    n = 0
    for api, (loc, d) in locs.items():
        if api in byapi and (byapi[api].get("rg") or "") < str(d):
            byapi[api]["rg"] = str(d)
        if not loc:
            continue
        for w in wells:
            if w.get("shl") and meters(w["shl"], loc) <= PAD_M and (w.get("rg") or "") < str(d):
                w["rg"] = str(d)
    n = sum(1 for w in wells if w.get("rg"))
    try:
        P = json.load(open(PRODUCTION))
    except Exception:
        P = {}
    for w in wells:
        p = P.get(w["a"])
        w["hp"] = 1 if p and not p.get("none") and any((v or 0) > 0 for v in p.get("o", [])) else 0
    log(f"rig history: {len(locs)} wells with call-ins in {RIG_HIST_DAYS} days; {n} wells on those pads; {sum(w['hp'] for w in wells)} wells with production reported")


def new_well_entries(old_wells, wells):
    """Wells that appeared on or dropped off the map since the last run, as log rows for the New button (data/new_wells.json)."""
    today = datetime.date.today().isoformat()
    old = {w["a"]: w for w in old_wells}
    new = {w["a"]: w for w in wells}
    row = lambda w, t: {"d": today, "t": t, "a": w["a"], "n": " ".join((w.get("n") or "").split()), "o": w.get("oc") or w.get("o"),
                        "s": w.get("s"), "f": w.get("f"), "r": w.get("r"), "cty": w.get("cty"), "sec": w.get("sec")}
    return [row(new[a], "add") for a in sorted(new) if a not in old] + [row(old[a], "rem") for a in sorted(old) if a not in new]


def record_new_wells(entries):
    """Add today's rows to the log; safe to run twice (a push retry re-applies them)."""
    log = json.load(open(NEWWELLS))["log"] if os.path.exists(NEWWELLS) else []
    have = {(r["d"], r["t"], r["a"]) for r in log}
    log += [e for e in entries if (e["d"], e["t"], e["a"]) not in have]
    cutoff = (datetime.date.today() - datetime.timedelta(days=400)).isoformat()
    json.dump({"log": [r for r in log if r["d"] >= cutoff]}, open(NEWWELLS, "w"), indent=0)


def reclass_spudded(wells, prod_path=None):
    """Tom's rule (2026-12-01): a well the state still lists as 'Well Spudded' but that has reported oil or gas is shown as producing.
    The state's own status is kept in 'sx' (the popup shows it). Runs on every write, so it follows the latest production file."""
    prod_path = prod_path or PRODUCTION
    P = json.load(open(prod_path)) if os.path.exists(prod_path) else {}
    n = 0
    for w in wells:
        if w.get("sx") and w.get("s") != w["sx"] and w["sx"] != "Well Spudded":
            w.pop("sx")                          # stale flag
        if w.get("s") == "Well Spudded" or w.get("sx") == "Well Spudded":
            p = P.get(w["a"]) or {}
            oil, gas = sum(p.get("o") or []), sum(p.get("g") or [])
            if oil > 0 or gas > 0:
                w["sx"] = "Well Spudded"
                w["s"] = "Producing Oil Well" if oil > 0 else "Producing Gas Well"
                n += 1
            elif w.get("sx"):
                w["s"] = w.pop("sx")
    return n


def write_index(wells, rigs):
    reclass_spudded(wells)
    s = wellsio.read_index(INDEX)
    i = s.index("const D=") + 8
    j = s.index(";\nconst GRID", i)
    s = s[:i] + json.dumps(wells, separators=(",", ":")) + s[j:]
    i = s.index("const RIGS=") + 11
    j = s.index(";\nconst rigLayer", i)
    s = s[:i] + json.dumps(rigs, separators=(",", ":")) + s[j:]
    stamp = datetime.date.today().strftime("%b %-d, %Y")
    s = re.sub(r'(<span id="asof">)[^<]*(</span>)', rf"\g<1>{stamp}\g<2>", s)
    s = re.sub(r"as of [A-Z][a-z]{2} \d{1,2}, \d{4}</small>", f"as of {stamp}</small>", s)
    wellsio.write_index(INDEX, s)


def _git(*a, check=True):
    return subprocess.run(["git", *a], cwd=ROOT, check=check, capture_output=True, text=True)


NEW_ENTRIES = []


def push_changes(wells, rigs, log, attempts=4):
    """Commit and push. If someone else pushed while this run was working (it takes about 5 minutes), take their version
    of everything, re-apply today's well data, header cache and production on top of it, and push again."""
    for n in range(attempts):
        _git("add", "index.html", "data/wells.js", "data/headers.json", "data/production.json", "data/new_wells.json", "data/review_queue.json")
        if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
            log("nothing to commit")
            return
        _git("commit", "-q", "-m", f"Daily data update {datetime.date.today()}")
        if _git("push", "-q", "origin", "main", check=False).returncode == 0:
            log("pushed")
            return
        log(f"push rejected (attempt {n + 1}): repo changed during the run; re-applying onto the latest version")
        ours = {f: json.load(open(f)) for f in (HEADERS, PRODUCTION)}
        _git("fetch", "-q", "origin", "main")
        _git("reset", "-q", "--hard", "origin/main")
        for f, mine in ours.items():          # merge data caches: keep anything newer that is already on GitHub
            theirs = json.load(open(f)) if os.path.exists(f) else {}
            merged = dict(theirs)
            for k, v in mine.items():
                if k not in merged or str(v.get("u", "")) >= str(merged[k].get("u", "")):
                    merged[k] = v
            json.dump(merged, open(f, "w"), separators=(",", ":"))
        if os.path.exists(OVERRIDES):          # path overrides pushed meanwhile win over this run's older copy
            ov = json.load(open(OVERRIDES))
            for w in wells:
                if w["a"] in ov:
                    w["ln"], w["fx"], w["surv"] = ov[w["a"]]["ln"], ov[w["a"]].get("fx", 2), len(ov[w["a"]]["ln"]) > 2
                    for k in ("shl", "bhl", "note"):
                        if ov[w["a"]].get(k):
                            w[k] = ov[w["a"]][k]
        write_index(wells, rigs)
        record_new_wells(NEW_ENTRIES)
    sys.exit("could not push after several attempts")


def main():
    log = lambda m: print(datetime.datetime.now().strftime("%H:%M:%S"), m, flush=True)
    if "--annotate-only" in sys.argv:    # refresh only the rig-history (rg) and production (hp) fields of the wells already in index.html
        s = wellsio.read_index(INDEX)
        i = s.index("const D=") + 8
        j = s.index(";\nconst GRID", i)
        wells = json.loads(s[i:j])
        annotate_rigs(wells, rig_records(log, RIG_HIST_DAYS), log)
        s = s[:i] + json.dumps(wells, separators=(",", ":")) + s[j:]
        wellsio.write_index(INDEX, s)
        return
    HELD.clear()
    wells = build_wells(log)
    write_review_queue(log)
    if len(wells) < 1000:
        sys.exit(f"only {len(wells)} wells came back, expected about 1,400; leaving index.html unchanged")
    recs = rig_records(log, RIG_HIST_DAYS)
    rigs = build_rigs(wells, log, recs)
    annotate_rigs(wells, recs, log)
    before = wellsio.read_index(INDEX)
    try:        # wells added to or dropped from the map since the last run, for the New button
        i = before.index("const D=") + 8
        NEW_ENTRIES.extend(new_well_entries(json.loads(before[i:before.index(";\nconst GRID", i)]), wells))
        record_new_wells(NEW_ENTRIES)
        log(f"new-well log: {sum(e['t'] == 'add' for e in NEW_ENTRIES)} added, {sum(e['t'] == 'rem' for e in NEW_ENTRIES)} dropped")
    except Exception as e:
        log(f"new-well log failed: {e}")
    try:        # sanity checks: errors stop the run before anything is written or pushed
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import validate
        try:
            old_n = len(json.loads(before[i:before.index(";\nconst GRID", i)]))
        except Exception:
            old_n = None
        errs, warns = validate.validate(wells, old_n, json.load(open(PRODUCTION)) if os.path.exists(PRODUCTION) else None)
        for m in warns:
            log("validate warning: " + m)
        if errs:
            sys.exit("validation failed, index.html left unchanged:\n  " + "\n  ".join(errs))
    except ImportError:
        log("tools/validate.py missing; skipping checks")
    write_index(wells, rigs)
    try:
        hdr = json.load(open(HEADERS))
        pk = {v['API Number']: k for k, v in hdr.items()}
        prod.refresh(PRODUCTION, [(w['a'], prod.short_api(w['a'])) for w in wells if w['a'] in pk and not w.get('pr')], log)   # production pages are keyed by the short API, not the PKey
    except Exception as e:   # production is optional; never block the daily well update
        log(f'production refresh failed: {e}')
    changed = wellsio.read_index(INDEX) != before
    if not changed:   # production or header data can change without the page itself changing
        st = subprocess.run(["git", "status", "--porcelain", "data/production.json", "data/headers.json", "data/new_wells.json", "data/review_queue.json"], cwd=ROOT, capture_output=True, text=True)
        changed = bool(st.stdout.strip())
    log("index.html " + ("updated" if changed else "unchanged"))
    if "--push" in sys.argv and changed:
        push_changes(wells, rigs, log)


if __name__ == "__main__":
    main()
