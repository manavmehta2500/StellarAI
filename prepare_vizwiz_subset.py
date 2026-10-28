"""Fetch a reproducible, license-attributed subset of VizWiz using HTTP byte ranges.

Does not download the 11.3 GB archive: reads only selected ZIP members plus the
central directory. The source is CC BY 4.0; retain the attribution in DATA_LICENSES.md.
"""
from __future__ import annotations
import argparse, json, os, random, struct, time, urllib.request, zlib, zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "vision_data" / "vizwiz"
URL = "https://vizwiz.cs.colorado.edu/VizWiz_final/images/train.zip"
ANNOT_URL = "https://vizwiz.cs.colorado.edu/VizWiz_final/caption/annotations.zip"
UA = "Stellar-Local-Scratch-Vision-Training/1.0 (CC-BY-4.0 dataset preparation)"

class RemoteRangeFile:
    """Small seekable file facade; the ZIP central directory is fetched by range."""
    def __init__(self, url: str):
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            self.size = int(r.headers["Content-Length"])
        self.url, self.pos = url, 0
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos
    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        if not n: return b""
        start, end = self.pos, self.pos + n - 1
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{end}", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            if r.status != 206: raise RuntimeError(f"Server ignored HTTP range request (status {r.status}); refusing full archive download")
            data = r.read()
        if len(data) != n: raise IOError(f"Short range read: wanted {n}, got {len(data)}")
        self.pos += n
        return data


def fetch_member(info: zipfile.ZipInfo, out: Path):
    # Read the local header and compressed payload directly, rather than downloading
    # ZIP blocks around the selected file. This keeps bandwidth close to image size.
    req = urllib.request.Request(URL, headers={"Range": f"bytes={info.header_offset}-{info.header_offset + 29}", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        if r.status != 206: raise RuntimeError(f"Range unsupported while fetching {info.filename}")
        hdr = r.read(30)
    if len(hdr) != 30 or hdr[:4] != b"PK\x03\x04": raise ValueError(f"Invalid ZIP local header: {info.filename}")
    name_len, extra_len = struct.unpack_from("<HH", hdr, 26)
    data_at = info.header_offset + 30 + name_len + extra_len
    end = data_at + info.compress_size - 1
    req = urllib.request.Request(URL, headers={"Range": f"bytes={data_at}-{end}", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        if r.status != 206: raise RuntimeError(f"Range unsupported while fetching payload {info.filename}")
        payload = r.read()
    if len(payload) != info.compress_size: raise IOError(f"Short image payload: {info.filename}")
    if info.compress_type == zipfile.ZIP_STORED: raw = payload
    elif info.compress_type == zipfile.ZIP_DEFLATED: raw = zlib.decompress(payload, -15)
    else: raise ValueError(f"Unsupported compression {info.compress_type} for {info.filename}")
    if len(raw) != info.file_size: raise IOError(f"Bad decompressed size for {info.filename}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".part")
    tmp.write_bytes(raw); tmp.replace(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261028)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    ann_path = DATA / "annotations.zip"
    if not ann_path.exists():
        req = urllib.request.Request(ANNOT_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, ann_path.open("wb") as f:
            while True:
                b = r.read(1024 * 1024)
                if not b: break
                f.write(b)
    with zipfile.ZipFile(ann_path) as z:
        name = next(n for n in z.namelist() if n.endswith("train.json"))
        ann = json.loads(z.read(name))
    by_id = {}
    for a in ann["annotations"]:
        if a.get("is_rejected") or a.get("is_precanned"): continue
        caption = " ".join(str(a.get("caption", "")).split())[:500]
        if caption: by_id.setdefault(int(a["image_id"]), []).append(caption)
    image_records = [im for im in ann["images"] if int(im["id"]) in by_id]
    random.Random(args.seed).shuffle(image_records)
    image_records = image_records[:args.count]
    print(f"Fetching {len(image_records)} images with valid captions from VizWiz train split; {args.workers} workers.", flush=True)
    zf = zipfile.ZipFile(RemoteRangeFile(URL))
    names = {zi.filename.rsplit("/", 1)[-1]: zi for zi in zf.infolist() if not zi.is_dir()}
    jobs = []
    for im in image_records:
        fn = im["file_name"]
        zi = names.get(fn)
        if not zi: continue
        out = DATA / "images" / fn
        if not out.exists(): jobs.append((zi, out))
    print(f"Already present: {len(image_records)-len(jobs)}; downloading {len(jobs)} image files.", flush=True)
    done = 0; failed = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 8))) as ex:
        futs = {ex.submit(fetch_member, zi, out): (zi, out) for zi, out in jobs}
        for fut in as_completed(futs):
            zi, out = futs[fut]
            try: fut.result()
            except Exception as e: failed.append((zi.filename, str(e)))
            done += 1
            if done % 50 == 0 or done == len(jobs):
                print(f"Progress {done}/{len(jobs)}; failed {len(failed)}", flush=True)
    failed_names = {Path(n).name for n, _ in failed}
    # Split by image, before creating caption rows, to prevent caption leakage.
    records = []
    for im in image_records:
        fn = im["file_name"]
        p = DATA / "images" / fn
        if fn in failed_names or not p.exists(): continue
        records.append({"file_name": fn, "image_id": im["id"], "captions": by_id[int(im["id"])], "text_detected": im.get("text_detected", False)})
    random.Random(args.seed + 1).shuffle(records)
    split = int(len(records) * 0.85)
    train, val = records[:split], records[split:]
    (DATA / "train.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in train), encoding="utf-8")
    (DATA / "val.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in val), encoding="utf-8")
    report = {"source": "VizWiz-Captions 1.0 train split", "source_url": "https://vizwiz.org/tasks-and-datasets/image-captioning/", "license": "CC BY 4.0", "attribution": "VizWiz-Captions Consortium, https://vizwiz.org", "seed": args.seed, "requested_images": args.count, "downloaded_images": len(records), "train_images": len(train), "validation_images": len(val), "captions": sum(len(x["captions"]) for x in records), "failed": failed[:100], "image_bytes": sum((DATA / "images" / x["file_name"]).stat().st_size for x in records)}
    (DATA / "subset_manifest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)

if __name__ == "__main__": main()
