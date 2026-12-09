"""Photo tools for photogrammetry sets: batch rename (with preview, undo and
matching masks/sidecars) and blur detection."""

import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".dng", ".cr2", ".cr3", ".nef", ".arw",
              ".orf", ".rw2", ".raf", ".heic", ".bmp", ".webp", ".exr"}
DECODABLE = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def list_images(folder):
    folder = Path(folder)
    return [p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS and ".mask." not in p.name.lower()
            and not p.name.startswith("__")]


def exif_datetime(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(0x8769) if hasattr(exif, "get_ifd") else {}
            raw = sub.get(36867) or sub.get(36868) or exif.get(306)
            if raw:
                return datetime.strptime(str(raw).strip()[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def sort_files(files, by="name"):
    if by == "modified":
        return sorted(files, key=lambda p: (p.stat().st_mtime, natural_key(p.name)))
    if by == "exif":
        def key(p):
            dt = exif_datetime(p)
            return (dt or datetime.fromtimestamp(p.stat().st_mtime), natural_key(p.name))
        return sorted(files, key=key)
    return sorted(files, key=lambda p: natural_key(p.name))


def build_name(pattern, n, path, digits, lower_ext=True, date=None):
    """Pattern tokens: {n} number, {name} old name without extension,
    {folder} parent folder name, {date} YYYYMMDD of the file. Extension is kept."""
    ext = path.suffix.lower() if lower_ext else path.suffix
    num = str(n).zfill(digits)
    d = (date or datetime.fromtimestamp(path.stat().st_mtime)).strftime("%Y%m%d")
    name = (pattern.replace("{n}", num).replace("{name}", path.stem)
            .replace("{folder}", path.parent.name).replace("{date}", d))
    name = re.sub(r'[<>:"/\\|?*]', "_", name).strip()
    return name + ext


def plan_rename(folder, pattern="{folder}_{n}", start=1, digits=4, sort_by="name", lower_ext=True):
    """Files sharing a name (RAW+JPG pairs like DSC_1.CR2 + DSC_1.JPG) get the same number."""
    files = sort_files(list_images(folder), sort_by)
    groups, order = {}, []
    for p in files:
        k = p.stem.lower()
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(p)
    plan = []
    for i, k in enumerate(order):
        for p in groups[k]:
            plan.append((p, p.with_name(build_name(pattern, start + i, p, digits, lower_ext))))
    return plan


def check_plan(plan):
    """Return list of problems (duplicates, clashes with files outside the plan)."""
    problems = []
    targets = {}
    sources = {str(o).lower() for o, _ in plan}
    for old, new in plan:
        k = str(new).lower()
        if k in targets:
            problems.append(f"Two files would get the same name: {new.name}")
        targets[k] = old
        if new.exists() and k not in sources:
            problems.append(f"{new.name} already exists and is not part of this rename")
    return problems


def _companions(old, dirs, exclude):
    """Files that belong to an image and must follow its new name:
    - IMG_01.jpg.mask.png / IMG_01.jpg.xmp   (full name + suffix, RealityScan style)
    - IMG_01.mask.png / IMG_01.xmp           (stem + suffix, same folder)
    - masks/IMG_01.png                       (same stem in a separate mask folder)"""
    found = []
    for d in dirs:
        if not d.is_dir():
            continue
        same_folder = d == old.parent
        for f in d.iterdir():
            if not f.is_file() or f == old or str(f).lower() in exclude:
                continue
            if f.name.startswith(old.name + "."):
                found.append((f, "full"))
            elif f.name.startswith(old.stem + "."):
                rest = f.name[len(old.stem):]          # e.g. ".mask.png", ".xmp", ".CR2"
                is_other_photo = rest.count(".") == 1 and f.suffix.lower() in IMAGE_EXTS
                if not same_folder or not is_other_photo:
                    found.append((f, "stem"))
    return found


def apply_rename(plan, sidecar_dirs=(), log=print):
    """Two-phase rename (via temporary names) so swaps never collide.
    Writes an undo file into the folder. Returns path of the undo file."""
    if not plan:
        return None
    folder = plan[0][0].parent
    sidecar_dirs = [Path(d) for d in sidecar_dirs]
    exclude = {str(o).lower() for o, _ in plan}
    moves = [(old, new) for old, new in plan if old != new]
    claimed = set()
    # pass 1: full-name companions (IMG.jpg.mask.png) belong to exactly that image
    # pass 2: stem companions (IMG.xmp, masks/IMG.png) for whatever is left
    for want in ("full", "stem"):
        for old, new in plan:
            for comp, kind in _companions(old, [folder] + sidecar_dirs, exclude):
                if kind != want or str(comp).lower() in claimed:
                    continue
                if kind == "stem" and any(comp.name.startswith(o.name + ".") for o, _ in plan):
                    continue  # belongs to another image's full name
                claimed.add(str(comp).lower())
                prefix_old = old.name if kind == "full" else old.stem
                prefix_new = new.name if kind == "full" else new.stem
                target = comp.with_name(prefix_new + comp.name[len(prefix_old):])
                if comp != target:
                    moves.append((comp, target))
    # de-duplicate (a companion may be found twice)
    seen, uniq = set(), []
    for o, n in moves:
        if str(o) not in seen:
            seen.add(str(o))
            uniq.append((o, n))
    moves = uniq

    stamp = time.strftime("%Y%m%d_%H%M%S")
    temp = []
    for i, (old, new) in enumerate(moves):
        t = old.with_name(f"__ren_{stamp}_{i}{old.suffix}")
        os.rename(old, t)
        temp.append((t, new, old))
    done = []
    for t, new, old in temp:
        os.rename(t, new)
        done.append({"from": str(old), "to": str(new)})
    undo = folder / f"_rename_undo_{stamp}.json"
    k = 1
    while undo.exists():
        k += 1
        undo = folder / f"_rename_undo_{stamp}_{k}.json"
    undo.write_text(json.dumps(done, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"Renamed {len(done)} files. Undo file: {undo.name}")
    return undo


def latest_undo_file(folder):
    files = sorted(Path(folder).glob("_rename_undo_*.json"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def undo_rename(undo_file, log=print):
    entries = json.loads(Path(undo_file).read_text(encoding="utf-8"))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    temp = []
    for i, e in enumerate(entries):
        cur, orig = Path(e["to"]), Path(e["from"])
        if not cur.exists():
            log(f"  missing, skipped: {cur.name}")
            continue
        t = cur.with_name(f"__undo_{stamp}_{i}{cur.suffix}")
        os.rename(cur, t)
        temp.append((t, orig))
    for t, orig in temp:
        os.rename(t, orig)
    Path(undo_file).rename(Path(undo_file).with_suffix(".used"))
    log(f"Restored {len(temp)} files.")
    return len(temp)


# ---------- blur check ----------

def read_gray(path, max_side=1600):
    import cv2
    import numpy as np
    data = np.fromfile(str(path), dtype=np.uint8)  # works with non-ASCII paths on Windows
    img = cv2.imdecode(data, cv2.IMREAD_REDUCED_GRAYSCALE_2)
    if img is None:
        return None
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def sharpness(path):
    """Variance of the Laplacian. Higher = sharper. Compare within one photo set."""
    import cv2
    img = read_gray(path)
    if img is None:
        return None
    return float(cv2.Laplacian(img, cv2.CV_64F).var())


def blur_scores(folder, progress=None, cancelled=lambda: False):
    files = [p for p in sort_files(list_images(folder)) if p.suffix.lower() in DECODABLE]
    out = []
    for i, p in enumerate(files, 1):
        if cancelled():
            break
        out.append((p, sharpness(p)))
        if progress:
            progress(i, len(files), p.name)
    return out


def suggest_threshold(scores, fraction=0.35):
    """Threshold = fraction of the median sharpness (photos far below the set's median are suspect)."""
    vals = sorted(s for _, s in scores if s is not None)
    if not vals:
        return 0
    return vals[len(vals) // 2] * fraction


def move_files(paths, dest_dir, log=print):
    dest = Path(dest_dir)
    dest.mkdir(exist_ok=True)
    for p in paths:
        shutil.move(str(p), str(dest / p.name))
    log(f"Moved {len(paths)} files to {dest}")
