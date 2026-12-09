"""Sketchfab Data API v3 client used by Sketchfab Tools.

Notes from the API docs:
- Auth header: "Authorization: Token <api token>"
- Model list/detail have no isPublished field; drafts have publishedAt = null.
- Drafts are unlimited; publishing a view-only model uses an upload credit.
"""

import os
import tempfile
import time
import zipfile
from pathlib import Path

import requests

API = "https://api.sketchfab.com/v3"
SOURCE = "sketchfab-tools"

MODEL_EXTS = {".obj", ".fbx", ".glb", ".gltf", ".blend", ".stl", ".ply", ".dae", ".3ds", ".zip", ".usdz", ".abc"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".tga", ".exr", ".webp"}


class Cancelled(Exception):
    pass


class SketchfabError(Exception):
    def __init__(self, message, status=None, body=""):
        super().__init__(message)
        self.status = status
        self.body = body


LIMIT_WORDS = ("limit", "credit", "quota", "upgrade", "exceeded")


def looks_like_limit_error(status, body):
    if status in (402, 403):
        return True
    text = (body or "").lower()
    return any(w in text for w in LIMIT_WORDS)


def is_draft(model):
    """True = draft, False = published, None = unknown."""
    if "isPublished" in model:
        return not model["isPublished"]
    if "publishedAt" in model:
        return model["publishedAt"] is None
    return None


def best_thumbnail_url(model, max_width=None):
    images = ((model.get("thumbnails") or {}).get("images")) or []
    images = [i for i in images if i.get("url")]
    if not images:
        return None
    if max_width:
        fitting = [i for i in images if (i.get("width") or 0) <= max_width]
        if fitting:
            return max(fitting, key=lambda i: i.get("width") or 0)["url"]
    return max(images, key=lambda i: i.get("width") or 0)["url"]


class SketchfabClient:
    def __init__(self, token, log=None, cancelled=None):
        self.token = token
        self.log = log or (lambda msg: None)
        self.cancelled = cancelled or (lambda: False)
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Token {token}"})

    # ---------- low level ----------
    def _check_cancel(self):
        if self.cancelled():
            raise Cancelled()

    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self._check_cancel()
            time.sleep(0.2)

    def get(self, url, params=None, retries=5):
        if not url.startswith("http"):
            url = API + url
        last = None
        for attempt in range(retries):
            self._check_cancel()
            try:
                r = self.s.get(url, params=params, timeout=(10, 60))
            except (requests.Timeout, requests.ConnectionError) as e:
                last = f"{type(e).__name__}"
                wait = 2 ** attempt * 2
                self.log(f"  no answer ({last}), retrying in {wait}s ...")
                self._sleep(wait)
                continue
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 10))
                self.log(f"  rate limited, waiting {wait}s ...")
                self._sleep(wait)
                continue
            if r.status_code >= 500:
                wait = 2 ** attempt * 2
                self.log(f"  server error {r.status_code}, retrying in {wait}s ...")
                self._sleep(wait)
                continue
            if r.status_code >= 400:
                raise SketchfabError(f"GET {url} failed ({r.status_code})", r.status_code, r.text[:500])
            return r.json()
        raise SketchfabError(f"GET {url} failed after {retries} tries ({last or 'server errors'})")

    # ---------- account ----------
    def me(self):
        return self.get("/me")

    # ---------- models ----------
    def list_models(self, progress=None):
        models = {}
        url, params = f"{API}/me/models", {"count": 24}
        seen = set()
        page = 0
        while url and url not in seen:
            seen.add(url)
            page += 1
            data = self.get(url, params)
            results = data.get("results", [])
            new = 0
            for m in results:
                if m["uid"] not in models:
                    models[m["uid"]] = m
                    new += 1
            if progress:
                progress(page, len(models))
            if not results or new == 0:
                break
            url, params = data.get("next"), None
        return list(models.values())

    def model(self, uid):
        return self.get(f"/models/{uid}")

    def patch(self, uid, fields, verify=None, retries=4):
        """PATCH model fields (JSON). verify(detail)->bool checks a timed-out request."""
        msg = ""
        for attempt in range(retries):
            self._check_cancel()
            try:
                r = self.s.patch(f"{API}/models/{uid}", json=fields, timeout=(10, 120))
            except (requests.Timeout, requests.ConnectionError) as e:
                msg = type(e).__name__
                self.log(f"  no answer ({msg}), checking if it went through ...")
                self._sleep(5)
                if verify and self._verify(uid, verify):
                    return "ok", "confirmed after timeout"
                self._sleep(10 * (attempt + 1))
                continue
            if r.status_code in (200, 204):
                return "ok", ""
            if r.status_code == 429:
                self._sleep(int(r.headers.get("Retry-After", 10)))
                continue
            if r.status_code >= 500:
                if verify and self._verify(uid, verify):
                    return "ok", "confirmed after server error"
                self.log(f"  server error {r.status_code}, retrying ...")
                self._sleep(10 * (attempt + 1))
                continue
            if looks_like_limit_error(r.status_code, r.text):
                return "limit", f"{r.status_code}: {r.text[:300]}"
            return "failed", f"{r.status_code}: {r.text[:300]}"
        return "failed", f"gave up after retries ({msg or 'server errors'})"

    def _verify(self, uid, check):
        try:
            return bool(check(self.model(uid)))
        except Exception:
            return False

    def publish(self, uid):
        return self.patch(uid, {"isPublished": True}, verify=lambda d: is_draft(d) is False)

    def rename(self, uid, new_name):
        return self.patch(uid, {"name": new_name}, verify=lambda d: d.get("name") == new_name)

    def update_fields(self, uid, fields):
        return self.patch(uid, fields)

    def delete(self, uid):
        for attempt in range(4):
            self._check_cancel()
            try:
                r = self.s.delete(f"{API}/models/{uid}", timeout=(10, 60))
            except (requests.Timeout, requests.ConnectionError):
                self._sleep(5)
                try:
                    self.s.get(f"{API}/models/{uid}", timeout=(10, 30)).raise_for_status()
                except requests.HTTPError as e:
                    if e.response is not None and e.response.status_code == 404:
                        return "ok", "confirmed after timeout"
                except Exception:
                    pass
                continue
            if r.status_code in (200, 202, 204, 404):
                return "ok", "" if r.status_code != 404 else "already gone"
            if r.status_code == 429 or r.status_code >= 500:
                self._sleep(10 * (attempt + 1))
                continue
            return "failed", f"{r.status_code}: {r.text[:300]}"
        return "failed", "gave up after retries"

    # ---------- upload ----------
    def upload(self, file_path, name, description="", tags=None, publish=False,
               private=False, inspectable=True, license_slug=None):
        """POST /v3/models (multipart). Returns the new model uid."""
        data = {
            "name": name,
            "description": description or "",
            "isPublished": "true" if publish else "false",
            "isInspectable": "true" if inspectable else "false",
            "source": SOURCE,
        }
        if private:
            data["private"] = "true"
        if license_slug:
            data["license"] = license_slug
        tag_list = [t for t in (tags or []) if t]
        if tag_list:
            data["tags"] = tag_list  # requests sends a repeated "tags" field per item
        self._check_cancel()
        with open(file_path, "rb") as f:
            r = self.s.post(f"{API}/models", data=data,
                            files={"modelFile": (os.path.basename(file_path), f)},
                            timeout=(15, 1800))
        if r.status_code not in (200, 201):
            if looks_like_limit_error(r.status_code, r.text):
                raise SketchfabError("Upload refused - limit reached?", r.status_code, r.text[:500])
            raise SketchfabError(f"Upload failed ({r.status_code})", r.status_code, r.text[:500])
        uid = None
        loc = r.headers.get("Location", "")
        if loc:
            uid = loc.rstrip("/").split("/")[-1]
        if not uid:
            try:
                uid = r.json().get("uid")
            except Exception:
                pass
        return uid

    def reupload(self, uid, file_path, keep_draft):
        """PUT /v3/models/{uid}: replace the model's file(s). URL, views, likes and 3D settings stay
        (settings per material name). The API's isPublished defaults to TRUE on reupload, so drafts
        must explicitly send false or they'd get published."""
        data = {"source": SOURCE}
        if keep_draft:
            data["isPublished"] = "false"
        self._check_cancel()
        with open(file_path, "rb") as f:
            r = self.s.put(f"{API}/models/{uid}", data=data,
                           files={"modelFile": (os.path.basename(file_path), f)}, timeout=(15, 1800))
        if r.status_code not in (200, 201, 202, 204):
            raise SketchfabError(f"Reupload failed ({r.status_code})", r.status_code, r.text[:500])
        return True

    def wait_processing(self, uid, timeout=1800):
        """Poll until processing succeeded/failed. Returns final processing state."""
        start = time.time()
        while time.time() - start < timeout:
            d = self.model(uid)
            state = ((d.get("status") or {}).get("processing") or "").upper()
            if state in ("SUCCEEDED", "FAILED"):
                return state
            self._sleep(5)
        return "TIMEOUT"

    # ---------- thumbnails ----------
    def download(self, url, dest):
        r = requests.get(url, timeout=(10, 120))
        r.raise_for_status()
        Path(dest).write_bytes(r.content)


# ---------- upload packaging ----------

def _mtl_textures(mtl_path):
    out = []
    try:
        for line in Path(mtl_path).read_text(errors="ignore").splitlines():
            parts = line.strip().split()
            if parts and parts[0].lower().startswith(("map_", "bump", "disp", "norm", "refl")) and len(parts) > 1:
                out.append(parts[-1].replace("\\", "/"))
    except OSError:
        pass
    return out


def obj_bundle_files(obj_path):
    """OBJ + its MTL(s) + textures referenced by the MTL (or matching images as fallback)."""
    obj_path = Path(obj_path)
    folder = obj_path.parent
    files = [obj_path]
    mtls = []
    try:
        with open(obj_path, "r", errors="ignore") as f:
            for i, line in enumerate(f):
                if line.startswith("mtllib"):
                    mtls.append(folder / line.split(None, 1)[1].strip())
                if i > 5000 and mtls:
                    break
    except OSError:
        pass
    if not mtls and (folder / (obj_path.stem + ".mtl")).exists():
        mtls.append(folder / (obj_path.stem + ".mtl"))
    textures = []
    for mtl in mtls:
        if mtl.exists():
            files.append(mtl)
            for t in _mtl_textures(mtl):
                p = (mtl.parent / t)
                if p.exists():
                    textures.append(p)
    if not textures:  # fallback: images starting with the obj name
        textures = [p for p in folder.iterdir()
                    if p.suffix.lower() in IMAGE_EXTS and p.stem.lower().startswith(obj_path.stem.lower())]
    files.extend(textures)
    seen, uniq = set(), []
    for p in files:
        k = str(p.resolve()).lower()
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def find_upload_items(root, mode="files"):
    """mode 'files': each model file in root is one model (OBJ bundled with MTL/textures).
    mode 'subfolders': each subfolder of root is one model (whole folder zipped).
    Returns list of dicts: {name, kind, path, files}"""
    root = Path(root)
    items = []
    if mode == "subfolders":
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            files = [p for p in d.rglob("*") if p.is_file()]
            if any(p.suffix.lower() in MODEL_EXTS for p in files):
                items.append({"name": d.name, "kind": "folder", "path": d, "files": files})
        return items
    for p in sorted(root.iterdir()):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext == ".obj":
            items.append({"name": p.stem, "kind": "obj", "path": p, "files": obj_bundle_files(p)})
        elif ext in MODEL_EXTS and ext != ".obj":
            items.append({"name": p.stem, "kind": ext[1:], "path": p, "files": [p]})
    return items


def prepare_upload_file(item, tmpdir=None):
    """Returns (path_to_upload, is_temp). Single-file formats are uploaded directly."""
    if item["kind"] not in ("obj", "folder") and len(item["files"]) == 1:
        return str(item["path"]), False
    tmpdir = tmpdir or tempfile.gettempdir()
    zpath = Path(tmpdir) / f"skfb_{abs(hash(str(item['path'])))}.zip"
    base = item["path"] if item["kind"] == "folder" else Path(item["path"]).parent
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for f in item["files"]:
            try:
                arc = Path(f).relative_to(base)
            except ValueError:
                arc = Path(f).name
            z.write(f, str(arc))
    return str(zpath), True


def total_size(item):
    return sum(os.path.getsize(f) for f in item["files"] if os.path.exists(f))


# ---------- materials (reupload keeps 3D settings only when material names match) ----------

def material_names(item):
    """Material names in an upload item, or None if the format can't be read (FBX, blend...)."""
    import json
    import struct
    names = []
    found_any = False
    for f in item["files"]:
        f = Path(f)
        ext = f.suffix.lower()
        try:
            if ext == ".mtl":
                found_any = True
                for line in f.read_text(errors="ignore").splitlines():
                    if line.strip().lower().startswith("newmtl"):
                        names.append(line.strip().split(None, 1)[1].strip() if len(line.split()) > 1 else "")
            elif ext == ".gltf":
                found_any = True
                names += [m.get("name", "") for m in json.loads(f.read_text(errors="ignore")).get("materials", [])]
            elif ext == ".glb":
                found_any = True
                with open(f, "rb") as fh:
                    head = fh.read(20)
                    if head[:4] == b"glTF" and len(head) == 20:
                        length, ctype = struct.unpack("<II", head[12:20])
                        if ctype == 0x4E4F534A:  # JSON chunk
                            js = json.loads(fh.read(length).decode("utf-8", "ignore"))
                            names += [m.get("name", "") for m in js.get("materials", [])]
        except (OSError, ValueError, IndexError, struct.error):
            pass
    return sorted(set(names)) if found_any else None


PLAN_MAX_MB = {"basic": 50, "free": 50, "pro": 200, "plus": 200, "premium": 500, "biz": 500, "business": 500,
               "enterprise": 500}


def plan_limit_mb(plan):
    plan = (plan or "").lower()
    return next((v for k, v in PLAN_MAX_MB.items() if k in plan), None)
