"""Daily production run (GitHub Action .github/workflows/daily-production.yml, 01:22 Mountain).
Refreshes production for the N stalest wells every night (default 300; no data first, then oldest fetch),
drops production records for wells no longer on the map, applies the spudded->producing rule, rewrites data/wells.js, rebuilds the dashboard tables and the production page's data.
    python3 tools/production/daily_prod.py [N]
Production pages are keyed by the short API (prod.short_api), never the state PKey."""
import datetime, json, os, shutil, subprocess, sys, tempfile
R = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, R); sys.path.insert(0, os.path.join(R, "tools"))
os.chdir(R)
sys_argv, sys.argv = sys.argv, [sys.argv[0]]
import prod, update, wellsio
N = int(sys_argv[1]) if len(sys_argv) > 1 else 300


def log(m):
    print(datetime.datetime.now().strftime("%H:%M:%S"), m, flush=True)


s = wellsio.read_index(update.INDEX); i = s.index("const D=") + 8; j = s.index(";\nconst GRID", i)
wells = json.loads(s[i:j])
pk = {v["API Number"]: k for k, v in json.load(open(update.HEADERS)).items()}
items = [(w["a"], prod.short_api(w["a"])) for w in wells if w["a"] in pk and not w.get("pr")]
log(f"{len(items)} wells eligible; refreshing up to {N}")
status = {}
prod.refresh(update.PRODUCTION, items, log, max_per_run=N, stale_days=1, status=status)   # always the N oldest, so refreshes stay spread out


def drop_orphans(path, on_map, log):
    """Remove production records for wells no longer on the map (the refresh above never updates them).
    Skips if the map looks wrong (under 1,000 wells) or the cut would be large (over 5% of records)."""
    res = json.load(open(path))
    gone = sorted(a for a in res if a not in on_map)
    if not gone:
        return 0
    if len(on_map) < 1000 or len(gone) > 0.05 * len(res):
        log(f"orphan cleanup SKIPPED: {len(gone)} of {len(res)} records not on a {len(on_map)}-well map; check by hand")
        return 0
    for a in gone:
        del res[a]
    json.dump(res, open(path, "w"), separators=(",", ":"))
    log(f"dropped {len(gone)} production records for wells no longer on the map: {', '.join(gone)}")
    return len(gone)


drop_orphans(update.PRODUCTION, {w["a"] for w in wells}, log)

before = {w["a"]: w["s"] for w in wells}
k = update.reclass_spudded(wells)
for w in wells:
    if w["s"] != before[w["a"]]:
        log(f"status: {w['a']} {w.get('n', '')}: {before[w['a']]} -> {w['s']}")
wellsio.write_index(update.INDEX, s[:i] + json.dumps(wells, separators=(",", ":")) + s[j:])
log(f"spudded wells shown as producing: {k}")

# dashboard tables (same recipe as the prb-production-updates skill)
T = tempfile.mkdtemp()
os.makedirs(os.path.join(T, "data"))
for f in ("index.html", "tools/dashboard/build_all.py", "tools/wellsio.py", "data/production.json", "data/lateral_state.json", "data/lateral_override.json"):
    if os.path.exists(f):
        shutil.copy(f, T)
for f in ("data/wells.js", "data/sections.json", "data/production.json"):
    shutil.copy(f, os.path.join(T, "data"))
subprocess.run([sys.executable, "build_all.py"], cwd=T, check=True, env=dict(os.environ, PYTHONPATH=T))
for f in ("wells", "bench", "curves", "grid", "sections", "wellcurves"):
    shutil.copy(os.path.join(T, f + ".json"), os.path.join("dashboard", "data", f + ".json"))
shutil.rmtree(T)
subprocess.run([sys.executable, "tools/production/build_prod.py"], check=True)   # swaps only the live page's data line
log("dashboard tables and production page rebuilt")
if status.get("blocked"):   # the workflow commits whatever was read, then marks the run failed so the backup schedule retries
    log("BLOCKED: the state site stopped answering; this run is incomplete")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("blocked=true\n")
