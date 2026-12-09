"""Tiny HTTP server on 127.0.0.1 for the 3D viewer window.

Serves:
  /viewer/...           the bundled three.js preview page
  /local/<token>/...    files from a folder the app explicitly registered (nothing else on disk)
  /state                what the viewer window should show (it polls this)
"""

import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlparse

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript",
    ".json": "application/json", ".css": "text/css", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp", ".tga": "application/octet-stream",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".obj": "text/plain", ".mtl": "text/plain",
    ".gltf": "model/gltf+json", ".glb": "model/gltf-binary", ".bin": "application/octet-stream",
    ".fbx": "application/octet-stream", ".stl": "application/octet-stream", ".ply": "application/octet-stream",
}
PREVIEW_TYPES = {".obj", ".glb", ".gltf", ".fbx", ".stl", ".ply"}
CONVERT_FOR_BROWSER = {".tif", ".tiff", ".tga"}      # browsers can't decode these
MAX_TEXTURE = 8192                                   # WebGL texture size most GPUs accept
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".bmp", ".webp"}


def _inside(root, path):
    try:
        root, path = os.path.realpath(root), os.path.realpath(path)
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


class LocalServer:
    def __init__(self, viewer_dir):
        self.viewer_dir = str(viewer_dir)
        self.dirs = {}          # token -> folder
        self.dir_tokens = {}    # folder -> token
        self.state = {"seq": 0, "url": "", "title": "Sketchfab Tools - Viewer", "close": False}
        self.lock = threading.Lock()
        self.httpd = None
        self.port = None
        self.last_poll = 0.0     # when the viewer window last asked for /state
        self.on_report = None    # callback(dict) when the preview page reports loaded/error
        self._img_cache = {}

    # ---------------------------------------------------------- lifecycle
    def start(self):
        if self.httpd:
            return self
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                server._handle(self)

            def do_POST(self):
                server._handle_post(self)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd = None

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    # ---------------------------------------------------------- state for the viewer window
    def set_view(self, url, title, focus=True, uid=None):
        """Every view goes through the local loading page first, so the window shows
        'Loading <name>…' immediately, then switches to the real page."""
        if self.port and not url.startswith(self.base + "/viewer/index.html"):
            url = f"{self.base}/viewer/loading.html?" + urlencode({"to": url, "title": title})
        with self.lock:
            self.state.update(url=url, title=title, close=False, focus=focus, uid=uid)
            self.state["seq"] += 1

    def request_close(self):
        with self.lock:
            self.state["close"] = True
            self.state["seq"] += 1

    # ---------------------------------------------------------- local files
    def register_dir(self, folder):
        folder = os.path.realpath(str(folder))
        tok = self.dir_tokens.get(folder)
        if not tok:
            tok = secrets.token_urlsafe(12)
            self.dirs[tok] = folder
            self.dir_tokens[folder] = tok
        return tok

    def local_file_url(self, path):
        path = os.path.realpath(str(path))
        tok = self.register_dir(os.path.dirname(path))
        return f"{self.base}/local/{tok}/{quote(os.path.basename(path))}"

    def preview_url(self, model_path, name=None, mtl_path=None, res_dir=None):
        """URL of the three.js viewer page for a local model file. mtl_path/res_dir override the
        MTL and the folder its textures are loaded from (used for not-yet-uploaded texture swaps)."""
        p = Path(model_path)
        params = {"model": self.local_file_url(p), "type": p.suffix.lower().lstrip("."), "name": name or p.stem}
        if mtl_path:
            params["mtl"] = self.local_file_url(mtl_path)
            tok = self.register_dir(res_dir or Path(mtl_path).parent)
            params["res"] = f"{self.base}/local/{tok}/"
        elif p.suffix.lower() == ".obj":
            mtl = find_mtl(p)
            if mtl:
                tok = self.register_dir(p.parent)
                rel = os.path.relpath(mtl, p.parent).replace(os.sep, "/")
                params["mtl"] = f"{self.base}/local/{tok}/{quote(rel)}"
        return f"{self.base}/viewer/index.html?{urlencode(params)}"

    # ---------------------------------------------------------- HTTP
    def _send_file(self, h, path):
        if not os.path.isfile(path):
            return self._err(h, 404)
        size = os.path.getsize(path)
        h.send_response(200)
        h.send_header("Content-Type", MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))
        h.send_header("Content-Length", str(size))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    h.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _send_bytes(self, h, data, ctype):
        h.send_response(200)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(len(data)))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        try:
            h.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _browser_image(self, path):
        """PNG bytes for textures the browser can't show as-is (TIFF/TGA) or that are bigger than
        the GPU accepts. None = serve the file unchanged."""
        ext = os.path.splitext(path)[1].lower()
        if ext not in IMAGE_TYPES:
            return None
        key = (path, os.path.getmtime(path))
        if key in self._img_cache:
            return self._img_cache[key]
        try:
            from io import BytesIO
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = None
            with Image.open(path) as im:
                too_big = max(im.size) > MAX_TEXTURE
                if ext not in CONVERT_FOR_BROWSER and not too_big:
                    return None
                im.load()
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
                if too_big:
                    im.thumbnail((MAX_TEXTURE, MAX_TEXTURE))
                buf = BytesIO()
                im.save(buf, "PNG", compress_level=1)
        except Exception:
            return None
        data = buf.getvalue()
        self._img_cache = {key: data}          # keep only the latest one
        return data

    def _handle_post(self, h):
        path = urlparse(h.path).path
        if path == "/report":
            try:
                n = int(h.headers.get("Content-Length", 0))
                data = json.loads(h.rfile.read(n).decode("utf-8", "replace"))
                if self.on_report:
                    self.on_report(data)
            except Exception:
                pass
            return self._send_bytes(h, b"{}", "application/json")
        self._err(h, 404)

    def _err(self, h, code):
        h.send_response(code)
        h.send_header("Content-Length", "0")
        h.end_headers()

    def _handle(self, h):
        path = unquote(urlparse(h.path).path)
        if path == "/state":
            import time
            self.last_poll = time.time()
            with self.lock:
                body = json.dumps(self.state).encode()
            h.send_response(200)
            h.send_header("Content-Type", "application/json")
            h.send_header("Content-Length", str(len(body)))
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
            h.wfile.write(body)
            return
        if path.startswith("/viewer/"):
            target = os.path.join(self.viewer_dir, path[len("/viewer/"):])
            if not _inside(self.viewer_dir, target):
                return self._err(h, 403)
            return self._send_file(h, target)
        if path.startswith("/local/"):
            parts = path[len("/local/"):].split("/", 1)
            if len(parts) != 2 or parts[0] not in self.dirs:
                return self._err(h, 404)
            root = self.dirs[parts[0]]
            target = os.path.join(root, parts[1])
            if not _inside(root, target):
                return self._err(h, 403)
            if os.path.isfile(target):
                img = self._browser_image(target)
                if img is not None:
                    return self._send_bytes(h, img, "image/png")
            return self._send_file(h, target)
        self._err(h, 404)


def find_mtl(obj_path):
    obj_path = Path(obj_path)
    try:
        with open(obj_path, "r", errors="ignore") as f:
            for i, line in enumerate(f):
                if line.startswith("mtllib"):
                    p = obj_path.parent / line.split(None, 1)[1].strip()
                    if p.exists():
                        return p
                if i > 20000:
                    break
    except OSError:
        pass
    p = obj_path.with_suffix(".mtl")
    return p if p.exists() else None
