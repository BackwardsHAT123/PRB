"""Log relay (run by .github/workflows/fetch-log.yml on GitHub's servers, which can reach the state when an office
firewall cannot).  Fetches a well log TIFF from the state by its download id, keeps the original TIFF and a PNG copy
in logs/ (served by GitHub Pages next to the map), and deletes logs older than KEEP_DAYS.

    python3 tools/fetch_log.py 63294 [63296 ...]      fetch (and prune)
    python3 tools/fetch_log.py --prune                 only delete old logs

logs/index.json: {id: {"d": "YYYY-MM-DD fetched", "f": state file name, "p": PNG page count}}"""
import datetime, json, os, re, subprocess, sys

KEEP_DAYS = 7
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
D = os.path.join(R, "logs")
IDX = os.path.join(D, "index.json")
URL = "https://pipeline.wyo.gov/whatups/whatup.cfm?nautonum=%d"


def load():
    return json.load(open(IDX)) if os.path.exists(IDX) else {}


def files(i, rec):
    return ["%s.tif" % i] + ["%s.png" % i if k == 0 else "%s_%d.png" % (i, k + 1) for k in range(rec.get("p", 1))]


def prune(idx, today):
    for i, rec in list(idx.items()):
        if (today - datetime.date.fromisoformat(rec["d"])).days >= KEEP_DAYS:
            for f in files(i, rec):
                p = os.path.join(D, f)
                if os.path.exists(p):
                    os.remove(p)
            del idx[i]
            print("deleted", i)


def fetch(i):
    tif = os.path.join(D, "%d.tif" % i)
    hdr = subprocess.run(["curl", "-sS", "-L", "-m", "300", "--retry", "3", "-A", "Mozilla/5.0", "-D", "-", "-o", tif, URL % i],
                         capture_output=True, text=True).stdout
    head = open(tif, "rb").read(4) if os.path.exists(tif) else b""
    if head[:2] not in (b"II", b"MM"):
        if os.path.exists(tif):
            os.remove(tif)
        raise RuntimeError("state did not return a TIFF for %d (%s)" % (i, (hdr.strip().splitlines() or ["no answer"])[0]))
    m = re.search(r'filename="?([^";\r\n]+)', hdr, re.I)
    from PIL import Image, ImageSequence
    Image.MAX_IMAGE_PIXELS = None            # logs are tall images
    im = Image.open(tif)
    n = 0
    for k, fr in enumerate(ImageSequence.Iterator(im)):
        fr = fr.copy()
        if fr.mode not in ("1", "L", "RGB", "RGBA", "P"):
            fr = fr.convert("RGB")
        fr.save(os.path.join(D, "%d.png" % i if k == 0 else "%d_%d.png" % (i, k + 1)), optimize=True)
        n += 1
    return {"f": m.group(1).strip() if m else "%d.tif" % i, "p": n, "w": im.size[0], "h": im.size[1]}


def main(args):
    os.makedirs(D, exist_ok=True)
    idx, today, bad = load(), datetime.date.today(), []
    if args != ["--prune"]:
        ids = [int(x) for x in re.findall(r"\d+", " ".join(args))][:10]
        if not ids:
            sys.exit("no log ids given")
        for i in ids:
            try:
                rec = fetch(i)
                rec["d"] = today.isoformat()
                idx[str(i)] = rec
                print("fetched", i, rec)
            except Exception as e:
                bad.append(str(e)); print("FAILED", e)
    prune(idx, today)
    json.dump(idx, open(IDX, "w"), indent=0, sort_keys=True)
    if bad:
        open(os.path.join(R, "fetch_log_errors.txt"), "w").write("\n".join(bad))
        sys.exit(1 if len(bad) == len(args) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
