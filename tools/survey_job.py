#!/usr/bin/env python3
"""Recurring survey reconciliation (GitHub Action .github/workflows/survey-chunk.yml).

Each run takes the next few straight-line wells, nearest T42N R72W first, reads their filed surveys at 3.2x
scan resolution and applies only EXACT results. Everything else is held with a reason.

    python3 tools/survey_job.py [N]          read the next N wells (default 50), then apply
    python3 tools/survey_job.py --list [N]   show the next N wells and the queue size (no site requests)
    python3 tools/survey_job.py --apply-only re-apply recorded exact results to the current map

Progress is tools/survey_work/survey_out_auto.jsonl: a well with a result there is not read again, except that
"none" (no survey on file) is checked again after 90 days.
"""
import datetime, glob, json, math, os, re, signal, sys, tempfile, time

R = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(R, "tools"))
import wellsio

WORK = os.path.join(R, "tools", "survey_work")
OUT = os.path.join(WORK, "survey_out_auto.jsonl")
STATIONS = os.path.join(WORK, "survey_stations_auto.jsonl")
OVERRIDES = os.path.join(R, "data", "overrides.json")
INDEX = os.path.join(R, "index.html")
CENTER = (42, 72)          # township north, range west
SCALE = 3.2
BUDGET_S = 100 * 60        # stop starting new wells after this
WELL_S = 900               # give up on one well after this
FINAL = ("ok", "rejected", "none", "unreadable")


def log(m):
    print(datetime.datetime.now().strftime("%H:%M:%S"), m, flush=True)


def load_map():
    s = wellsio.read_index(INDEX)
    i = s.index("const D=") + 8
    j = s.index(";\nconst GRID", i)
    return s, i, j, json.loads(s[i:j])


def straight(w):
    return (len(w.get("ln") or []) <= 2 and not w.get("fx") and not w.get("pr") and bool(w.get("bhl"))
            and w.get("s") != "Active Permit")


def township(w):
    m = re.search(r"(\d+)N-(\d+)W", w.get("sec") or "")
    return (int(m[1]), int(m[2])) if m else None


def results(path):
    out = {}
    if os.path.exists(path):
        for line in open(path):
            r = json.loads(line)
            out[r["api"]] = r
    return out


def queue(wells):
    done = results(OUT)
    sharp = results(os.path.join(WORK, "survey_out_nine.jsonl"))     # already read at 3.2x (Nov 9 2026)
    old = (datetime.date.today() - datetime.timedelta(days=90)).isoformat()
    at_center = [w["shl"] for w in wells if township(w) == CENTER]
    cx, cy = (sum(p[k] for p in at_center) / len(at_center) for k in (0, 1))
    q = []
    for w in wells:
        t = township(w)
        if not t or not straight(w):
            continue
        r = done.get(w["a"])
        if r and r["status"] in FINAL and not (r["status"] == "none" and r["when"] < old):
            continue
        if not r and w["a"] in sharp:
            continue
        ring = max(abs(t[0] - CENTER[0]), abs(t[1] - CENTER[1]))
        dist = math.hypot((w["shl"][0] - cx) * math.cos(math.radians(cy)), w["shl"][1] - cy)
        q.append((1 if r else 0, ring, dist, w["a"], w))     # wells that errored before go to the back
    q.sort(key=lambda x: x[:4])
    return [(x[1], x[4]) for x in q]


def meters(a, b):
    return math.hypot((a[0] - b[0]) * 111195 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 111195)


def hold_reason(w, r, st):
    """None if the result is exact and safe to draw, otherwise why it is held."""
    if r.get("warp"):
        return "shifted to reach the bottom hole"
    if not st:
        return "no stations kept"
    if any(b[0] - a[0] > 1200 and max(a[1], b[1]) > 15 for a, b in zip(st, st[1:])):
        return "gap in the survey in the curve or lateral"
    p = r["path"]
    if len(p) < 3:
        return "agrees with the straight line"
    if meters(p[0], w["shl"]) > 2:
        return "does not start at the surface hole"
    if meters(p[-1], w["bhl"]) > 60:
        return "ends more than 60 m from the bottom hole"
    ratio = sum(meters(a, b) for a, b in zip(p, p[1:])) / max(meters(w["shl"], w["bhl"]), 1)
    if not 0.98 <= ratio <= 1.34:
        return f"path length {ratio:.2f} times the straight line"
    return None


def apply():
    stations = {}
    if os.path.exists(STATIONS):
        for line in open(STATIONS):
            x = json.loads(line)
            stations[x["api"]] = x.get("st")
    s, i, j, wells = load_map()
    res = results(OUT)
    ov = json.load(open(OVERRIDES))
    done, held = [], {}
    for w in wells:
        r = res.get(w["a"])
        if not r or r["status"] != "ok" or not straight(w) or w["a"] in ov:
            continue
        why = hold_reason(w, r, stations.get(w["a"]))
        if why:
            held[w["a"]] = why
            continue
        w["ln"], w["fx"], w["surv"] = r["path"], 8, True
        ov[w["a"]] = {"ln": r["path"], "fx": 8}
        done.append(w)
    if done:
        json.dump(ov, open(OVERRIDES, "w"), indent=1)
        wellsio.write_index(INDEX, s[:i] + json.dumps(wells, separators=(",", ":")) + s[j:])
    json.dump(held, open(os.path.join(WORK, "survey_held_auto.json"), "w"), indent=1, sort_keys=True)
    for w in done:
        log(f"applied {w['a']} {w['n']} ({w['sec']})")
    log(f"applied {len(done)} paths; {len(held)} read-but-held wells listed in survey_held_auto.json")
    return done


def site_up(sp, tmp):
    for attempt in range(3):          # the state sometimes answers one request with junk
        if attempt:
            time.sleep(60)
        page = sp.curl(sp.RM.format(k=sp.CONTROL), tmp, binary=False) or ""
        if "whatupDir" in page:
            return True
        log("control page answer: " + repr(" ".join(re.sub(r"<[^>]+>", " ", page).split())[:300]) + f" ({len(page)} bytes)")
    return False


def read(n):
    import survey_pipeline as sp
    scratch = tempfile.mkdtemp()
    sp.HERE, sp.STOP, sp.SCALE = scratch, os.path.join(scratch, "STOP"), SCALE
    pk = {v["API Number"]: k for k, v in json.load(open(os.path.join(R, "data", "headers.json"))).items()}
    todo = queue(load_map()[3])
    log(f"{len(todo)} wells in the queue; reading up to {n}")
    if not todo:
        return True
    if not site_up(sp, os.path.join(scratch, "ctl.tmp")):
        log("BLOCKED: the state site did not answer for the control well; nothing read")
        return False

    def too_slow(*_):
        raise TimeoutError("well took too long")
    signal.signal(signal.SIGALRM, too_slow)
    start, errors, ok = time.time(), 0, True
    for k, (ring, w) in enumerate(todo[:n], 1):
        if time.time() - start > BUDGET_S:
            log("time budget used; the rest waits for the next run")
            break
        if w["a"] not in pk:
            continue
        signal.alarm(WELL_S)
        try:
            r = sp.process(({"a": w["a"], "n": w["n"], "shl": w["shl"], "bhl": w["bhl"]}, pk[w["a"]], 1))
        except TimeoutError:
            r = {"api": w["a"], "name": w["n"], "when": str(datetime.date.today()), "status": "unreadable", "error": "timed out"}
        finally:
            signal.alarm(0)
        if r is None or r["status"] == "blocked":
            log("BLOCKED: the state site stopped answering; stopping this run")
            ok = False
            break
        with open(OUT, "a") as f:
            f.write(json.dumps(r) + "\n")
        st = os.path.join(scratch, "survey_stations.jsonl")
        if os.path.exists(st):
            with open(STATIONS, "a") as f:
                f.write(open(st).read())
            os.remove(st)
        log(f"{k}/{min(n, len(todo))} ring {ring} {w['a']} {w['n']}: {r['status']} {r.get('miss_m', '')}")
        errors = errors + 1 if r["status"] == "error" else 0
        if errors >= 3:
            log("three site errors in a row; stopping this run")
            ok = False
            break
    return ok


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    n = int(args[0]) if args else 50
    if "--list" in sys.argv:
        q = queue(load_map()[3])
        for ring, w in q[:n]:
            print(ring, w["a"], w["n"], w["sec"], w["s"])
        print(len(q), "wells in the queue")
        return
    if "--apply-only" in sys.argv:
        apply()
        return
    ok = read(n)
    apply()
    log(f"{len(queue(load_map()[3]))} wells left in the queue")
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
