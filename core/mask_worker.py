"""Mask generator worker for Sketchfab Tools.

Runs in your normal Python (the one with rembg + onnxruntime-gpu installed),
so the app itself stays small. Prints one JSON object per line for the GUI.

Same workflow as the bottle masks: rembg (BiRefNet) -> hard threshold ->
slight dilation so the mask doesn't cut into the object.

Usage (also works on its own):
    python mask_worker.py --input photos --output masks --model birefnet-general
    python mask_worker.py --check
"""

import argparse
import glob
import shutil
import json
import os
import site
import sys
import time

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp")


def emit(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def add_nvidia_dlls():
    """pip-installed CUDA/cuDNN (nvidia-* packages) put their DLLs in
    site-packages/nvidia/*/bin. Add them to PATH before onnxruntime loads
    (the cuDNN fix from the bottle-mask session)."""
    roots = []
    try:
        roots += site.getsitepackages()
    except Exception:
        pass
    try:
        roots.append(site.getusersitepackages())
    except Exception:
        pass
    added = []
    for r in roots:
        for d in glob.glob(os.path.join(r, "nvidia", "*", "bin")):
            if d not in os.environ.get("PATH", ""):
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(d)
                except OSError:
                    pass
            added.append(d)
    return added


def providers(use_gpu):
    import onnxruntime as ort
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:
            pass
    avail = ort.get_available_providers()
    if use_gpu and "CUDAExecutionProvider" in avail:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"], avail
    return ["CPUExecutionProvider"], avail


def out_name(image_name, naming):
    stem, _ = os.path.splitext(image_name)
    if naming == "realityscan":      # IMG_0001.jpg.mask.png
        return image_name + ".mask.png"
    if naming == "postshot_suffix":  # IMG_0001.mask.png
        return stem + ".mask.png"
    return stem + ".png"             # postshot: masks/IMG_0001.png


def is_mask_name(name):
    """Anything with 'mask' in the file name is an existing mask, never an input photo."""
    return "mask" in name.lower()


def list_images(folder):
    return sorted(f for f in os.listdir(folder)
                  if f.lower().endswith(IMAGE_EXTS) and not is_mask_name(f)
                  and os.path.isfile(os.path.join(folder, f)))


def pack_dir(folder):
    """Batch mode output: a subfolder with the same name as the image folder (Kamen/Kamen)."""
    folder = os.path.normpath(folder)
    return os.path.join(folder, os.path.basename(folder))


def build_jobs(a):
    """[(src_folder, image_name, out_folder)]"""
    if not a.pack:
        return [(a.input, f, a.output) for f in list_images(a.input)]
    folders = [a.input]
    if a.subfolders:
        for d in sorted(os.listdir(a.input)):
            p = os.path.join(a.input, d)
            # skip our own output folders (same name as their parent) and existing mask folders
            if os.path.isdir(p) and d != os.path.basename(os.path.normpath(a.input)) and not is_mask_name(d):
                folders.append(p)
    jobs = []
    for f in folders:
        jobs += [(f, name, pack_dir(f)) for name in list_images(f)]
    return jobs


def copy_original(src, dst):
    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
        return
    shutil.copy2(src, dst)


def read_image(path):
    import numpy as np
    import cv2
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("could not read image")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def write_png(path, mask):
    import cv2
    ok, buf = cv2.imencode(".png", mask)
    if not ok:
        raise ValueError("could not encode mask")
    buf.tofile(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--output")
    ap.add_argument("--model", default="birefnet-general")
    ap.add_argument("--threshold", type=int, default=127)
    ap.add_argument("--dilate", type=int, default=5, help="dilation kernel size in px (0 = off)")
    ap.add_argument("--naming", default="postshot", choices=["postshot", "postshot_suffix", "realityscan"])
    ap.add_argument("--invert", action="store_true")
    ap.add_argument("--skip-existing", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--pack", action="store_true",
                    help="copy each photo + its RealityScan mask (IMG.jpg.mask.png) into <folder>/<folder name>/")
    ap.add_argument("--subfolders", action="store_true", help="with --pack: also every subfolder of --input")
    a = ap.parse_args()

    dll_dirs = add_nvidia_dlls()
    try:
        provs, avail = providers(not a.cpu)
    except ImportError as e:
        emit(type="error", msg=f"onnxruntime not installed in this Python ({sys.executable}): {e}")
        return 2

    if a.check:
        try:
            import rembg  # noqa: F401
            rembg_ok = True
        except Exception as e:
            rembg_ok = f"{e}"
        emit(type="check", python=sys.executable, available=avail, using=provs,
             cuda="CUDAExecutionProvider" in avail, rembg=rembg_ok, nvidia_dll_dirs=len(dll_dirs))
        return 0

    try:
        import numpy as np
        import cv2
        from PIL import Image
        from rembg import new_session, remove
    except ImportError as e:
        emit(type="error", msg=f"Missing package in {sys.executable}: {e}. "
                               f"Install with: pip install \"rembg[gpu,cli]\" opencv-python")
        return 2

    if a.pack:
        a.naming = "realityscan"
    jobs = build_jobs(a)
    total = len(jobs)
    for out in sorted({o for _, _, o in jobs} | ({a.output} if a.output and not a.pack else set())):
        os.makedirs(out, exist_ok=True)
    if a.pack:
        for out in sorted({o for _, _, o in jobs}):
            emit(type="log", msg=f"output: {out}")
    emit(type="start", total=total, using=provs, model=a.model)

    session = new_session(a.model, providers=provs)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (a.dilate, a.dilate)) if a.dilate > 0 else None
    t0 = time.time()
    done = 0
    for i, (folder, name, out) in enumerate(jobs, 1):
        dst = os.path.join(out, out_name(name, a.naming))
        try:
            if a.pack:
                copy_original(os.path.join(folder, name), os.path.join(out, name))
        except Exception as e:
            emit(type="fail", i=i, total=total, name=name, msg=f"copy failed: {e}")
            continue
        if a.skip_existing and os.path.exists(dst):
            emit(type="progress", i=i, total=total, name=name, skipped=True)
            continue
        try:
            rgb = read_image(os.path.join(folder, name))
            m = remove(Image.fromarray(rgb), session=session, only_mask=True)
            m = np.array(m.convert("L"))
            _, m = cv2.threshold(m, a.threshold, 255, cv2.THRESH_BINARY)
            if kernel is not None:
                m = cv2.dilate(m, kernel)
            if a.invert:
                m = 255 - m
            write_png(dst, m)
            done += 1
            emit(type="progress", i=i, total=total, name=name,
                 sec_per_img=round((time.time() - t0) / max(done, 1), 2))
        except Exception as e:
            emit(type="fail", i=i, total=total, name=name, msg=str(e))
    emit(type="done", done=done, total=total, seconds=round(time.time() - t0, 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
